"""Microsoft code/device grants through real account APIs and owned PostgreSQL."""
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from tests.mail_core.outbound_fixtures import patch_gateway
from fastapi.testclient import TestClient
from sqlalchemy import select

from mail_core.accounts import oauth_flow
from mail_core.api.app import app
from mail_core.db.session import get_session_factory
from mail_core.mail.storage.models import Account
from mail_core.providers.http import ProviderHttpError
from mail_core.security.credentials import get_credential_store, load_json_secret
from tests.mail_core.conftest import TEST_LOGIN_PASSWORD

SCOPE = 'https://graph.microsoft.com/Mail.ReadWrite https://graph.microsoft.com/User.Read'


@pytest.fixture(autouse=True)
def _seed_auth_credential(monkeypatch):
    """A13 made get_session_epoch() fail-closed, and isolated_runtime truncates
    auth_credentials before every test. Seed the authoritative row so Bearer/API-key
    clients (which never call login()) can start an OAuth flow.

    t0242: OAuth runtime is web-only; pin a trusted HTTPS origin so the
    confidential-client PKCE flow can start without the removed desktop
    sidecar mode. Individual tests may delete the origin for device-code
    or missing-origin scenarios.
    """
    monkeypatch.setenv("MAIL_CORE_PUBLIC_ORIGIN", "https://mail.example.test")
    monkeypatch.delenv("KKMAIL_SIDECAR", raising=False)
    if not os.environ.get("MAIL_CORE_DATABASE_URL"):
        return
    from mail_core.mail.storage.models import AuthCredential

    Session = get_session_factory()
    with Session() as db:
        if db.get(AuthCredential, "default") is None:
            db.add(AuthCredential(id="default", session_epoch=1))
            db.commit()


def login():
    client = TestClient(app)
    response = client.post('/api/auth/login', json={'password': TEST_LOGIN_PASSWORD})
    assert response.status_code == 200
    client.headers['X-CSRF-Token'] = response.json()['csrf_token']
    return client


def start(client, **extra):
    # Web confidential-client PKCE requires a Client Secret (device code
    # uses the public client and never carries one).
    payload = {'provider': 'microsoft', 'client_id': 'own-microsoft-client'}
    if extra.get('method') != 'device_code' and 'client_secret' not in extra:
        payload['client_secret'] = 'test-client-secret'
    payload.update(extra)
    response = client.post('/api/accounts/oauth/start', json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def authorize(started, code='ms-code'):
    state = parse_qs(urlsplit(started['auth_url']).query)['state'][0]
    return TestClient(app).get(f'/api/accounts/oauth/callback/microsoft?state={state}&code={code}')


def successful_hooks(email, user_id='ms-user-1', **token_extra):
    oauth_flow.set_oauth_http_hooks(
        token_post=lambda _url, _form: {'access_token': 'opaque-ms-access',
            'refresh_token': 'ms-refresh', 'scope': SCOPE, 'expires_in': 3600, **token_extra},
        profile_get=lambda url, _at: {'id': user_id, 'mail': email} if '/me?' in url else {'id': 'inbox-id'},
    )


def test_microsoft_metadata_reports_effective_client_id(api_client, monkeypatch):
    # The simplified frontend flow authorizes with the client id the
    # metadata reports, so the authorize step and the backend exchange
    # step (which resolves MICROSOFT_CLIENT_ID env overrides) always use
    # the same id.
    from mail_core.accounts.microsoft_oauth import DEFAULT_MICROSOFT_CLIENT_ID

    monkeypatch.delenv('MICROSOFT_CLIENT_ID', raising=False)
    metadata = api_client.get('/api/accounts/oauth/metadata?provider=microsoft')
    assert metadata.status_code == 200
    assert metadata.json()['microsoft_client_id'] == DEFAULT_MICROSOFT_CLIENT_ID

    monkeypatch.setenv('MICROSOFT_CLIENT_ID', 'env-override-client')
    metadata = api_client.get('/api/accounts/oauth/metadata?provider=microsoft')
    assert metadata.status_code == 200
    assert metadata.json()['microsoft_client_id'] == 'env-override-client'


def test_microsoft_metadata_code_request_and_device_without_callback(api_client, monkeypatch):
    # t0242 web-only runtime: trusted HTTPS origin yields the standard web
    # PKCE callback; the removed desktop dynamic-localhost mode is gone
    # (legacy KKMAIL_SIDECAR env must not change the metadata).
    monkeypatch.setenv('KKMAIL_SIDECAR', '1')
    metadata = api_client.get('/api/accounts/oauth/metadata?provider=microsoft')
    assert metadata.status_code == 200
    assert metadata.json()['runtime_mode'] == 'web'
    assert metadata.json()['default_client_type'] == 'confidential'
    assert metadata.json()['redirect_uri'] == 'https://mail.example.test/api/accounts/oauth/callback/microsoft'
    assert metadata.json()['origin_configured'] is True
    flow = start(api_client, tenant='consumers')
    params = parse_qs(urlsplit(flow['auth_url']).query)
    assert urlsplit(flow['auth_url']).hostname == 'login.microsoftonline.com'
    assert urlsplit(flow['auth_url']).path == '/consumers/oauth2/v2.0/authorize'
    assert params['response_type'] == ['code'] and params['code_challenge_method'] == ['S256']
    assert set(params['scope'][0].split()) == {'https://graph.microsoft.com/Mail.ReadWrite',
        'https://graph.microsoft.com/User.Read', 'offline_access'}
    monkeypatch.delenv('KKMAIL_SIDECAR', raising=False)
    monkeypatch.delenv('MAIL_CORE_PUBLIC_ORIGIN', raising=False)
    forms = []
    oauth_flow.set_oauth_http_hooks(token_post=lambda url, form: (forms.append((url, form)), {
        'device_code': 'private-long-device', 'user_code': 'ABCD-EFGH',
        'verification_uri': 'https://microsoft.com/devicelogin', 'expires_in': 900, 'interval': 5,
    })[1])
    device = start(api_client, method='device_code', client_type='public', tenant='organizations')
    assert device['user_code'] == 'ABCD-EFGH'
    assert device['verification_uri'] == 'https://microsoft.com/devicelogin'
    assert device['redirect_uri'] == ''
    assert 'private-long-device' not in str(device)
    assert forms[0][0].endswith('/organizations/oauth2/v2.0/devicecode')
    assert set(forms[0][1]) == {'client_id', 'scope'}
    assert not {'state', 'code_verifier', 'client_secret'} & set(forms[0][1])


@pytest.mark.skipif(not os.environ.get('MAIL_CORE_DATABASE_URL'), reason='PG required')
def test_microsoft_create_identity_duplicate_reauthorize_and_legacy_graph_pg(monkeypatch):
    client = login()
    email = f'ms-{uuid.uuid4().hex[:8]}@outlook.com'
    successful_hooks(email)
    created_flow = start(client, tenant='consumers')
    callback = authorize(created_flow)
    assert callback.status_code == 200 and 'Microsoft' in callback.text
    # Callback stages only; no account before explicit confirmation.
    with get_session_factory()() as db:
        assert db.scalar(select(Account.id).where(Account.email == email)) is None
    saved = client.post('/api/accounts', json={'provider': 'graph', 'oauth_flow_id': created_flow['flow_id']})
    assert saved.status_code == 200, saved.text
    account_id = saved.json()['id']
    with get_session_factory()() as db:
        row = db.get(Account, uuid.UUID(account_id))
        assert row.email == email and row.config['microsoft_user_id'] == 'ms-user-1'
        assert row.config['oauth_tenant'] == 'consumers'
        ref = row.credential_ref
    creds = load_json_secret(get_credential_store(), ref)
    assert creds['token_uri'].endswith('/consumers/oauth2/v2.0/token')
    assert creds['refresh_token'] == 'ms-refresh'
    assert client.post('/api/accounts', json={'provider': 'graph', 'oauth_flow_id': created_flow['flow_id']}).status_code in (400, 404)
    duplicate = start(client, tenant='consumers')
    assert authorize(duplicate, 'duplicate-ms-code').status_code == 400

    # Same email with a different Microsoft user ID cannot replace the original.
    successful_hooks(email, user_id='someone-else')
    edit = start(client, intent='reauthorize', account_id=account_id)
    assert authorize(edit, 'wrong-id-code').status_code == 400
    assert load_json_secret(get_credential_store(), ref) == creds
    for patch in ({'tenant': 'organizations'}, {'client_id': 'another-client'}):
        rejected = client.post('/api/accounts/oauth/start', json={'provider': 'microsoft',
            'intent': 'reauthorize', 'account_id': account_id, **patch})
        assert rejected.status_code == 400

    # Legacy Graph account without remote ID can reauthorize even with revoked old tokens.
    legacy_email = f'legacy-{uuid.uuid4().hex[:8]}@example.com'
    legacy = client.post('/api/accounts', json={'provider': 'graph', 'email': legacy_email,
        'credentials': {'client_id': 'own-microsoft-client', 'refresh_token': 'revoked-old-token',
            'token_uri': 'https://login.microsoftonline.com/organizations/oauth2/v2.0/token'}})
    assert legacy.status_code == 200
    legacy_id = legacy.json()['id']
    group = client.post('/api/groups', json={'name': 'preserved-ms-group'}).json()
    client.patch(f'/api/accounts/{legacy_id}', json={'group_id': group['id'], 'sync_enabled': False})
    successful_hooks(legacy_email, user_id='legacy-real-id')
    legacy_flow = start(client, intent='reauthorize', account_id=legacy_id)
    assert '/organizations/' in legacy_flow['auth_url']
    assert authorize(legacy_flow, 'legacy-code').status_code == 200
    updated = client.patch(f'/api/accounts/{legacy_id}', json={'oauth_flow_id': legacy_flow['flow_id']})
    assert updated.status_code == 200, updated.text
    assert updated.json()['group_id'] == group['id'] and updated.json()['sync_enabled'] is False
    with get_session_factory()() as db:
        assert db.get(Account, uuid.UUID(legacy_id)).config['microsoft_user_id'] == 'legacy-real-id'


@pytest.mark.parametrize('profile,token,expected', [
    ({'id': 'u', 'mail': None, 'userPrincipalName': 'unverified@example.com'}, {}, '邮箱'),
    ({'mail': 'real@outlook.com'}, {}, '身份'),
    ({'id': 'u', 'mail': 'real@outlook.com'}, {'refresh_token': ''}, 'Refresh Token'),
    ({'id': 'u', 'mail': 'real@outlook.com'}, {'scope': 'User.Read'}, 'Mail.ReadWrite'),
])
def test_microsoft_identity_and_offline_permission_fail_closed(api_client, monkeypatch, profile, token, expected):
    oauth_flow.set_oauth_http_hooks(
        token_post=lambda *_args: {'access_token': 'opaque-token', 'refresh_token': 'rt', 'scope': SCOPE, **token},
        profile_get=lambda *_args: profile,
    )
    flow = start(api_client)
    assert authorize(flow).status_code == 400
    status = api_client.get(f"/api/accounts/oauth/flows/{flow['flow_id']}").json()
    assert status['status'] == 'failed' and expected in status['error']


def test_device_poll_interval_slowdown_owner_csrf_cancel_and_expiry(monkeypatch):
    clock = [10000.0]
    monkeypatch.setattr(oauth_flow, 'time', SimpleNamespace(time=lambda: clock[0]))
    monkeypatch.delenv('KKMAIL_SIDECAR', raising=False)
    monkeypatch.delenv('MAIL_CORE_PUBLIC_ORIGIN', raising=False)
    client, other = login(), login()
    calls = []
    responses = ['authorization_pending', 'slow_down', 'authorization_pending']
    def post(url, form):
        calls.append((url, dict(form)))
        if url.endswith('/devicecode'):
            return {'device_code': 'long-secret-never-return', 'user_code': 'WXYZ-1234',
                'verification_uri': 'https://microsoft.com/devicelogin', 'expires_in': 40, 'interval': 5}
        return {'error': responses.pop(0)}
    oauth_flow.set_oauth_http_hooks(token_post=post)
    flow = start(client, method='device_code')
    endpoint = f"/api/accounts/oauth/flows/{flow['flow_id']}"
    assert flow['expires_at'] == 10040
    assert other.post(endpoint + '/poll').status_code == 403
    assert client.post(endpoint + '/poll', headers={'X-CSRF-Token': ''}).status_code == 403
    assert client.get(endpoint).status_code == 200
    assert len(calls) == 1
    early = client.post(endpoint + '/poll')
    assert early.status_code == 429
    assert early.headers['Retry-After'] == '5'
    assert len(calls) == 1
    clock[0] += 5
    assert client.post(endpoint + '/poll').json()['status'] == 'pending'
    assert len(calls) == 2 and calls[-1][1]['grant_type'] == 'urn:ietf:params:oauth:grant-type:device_code'
    clock[0] += 5
    assert client.post(endpoint + '/poll').json()['status'] == 'pending'
    assert len(calls) == 3
    clock[0] += 5
    early = client.post(endpoint + '/poll')
    assert early.status_code == 429
    assert early.headers['Retry-After'] == '5'
    assert len(calls) == 3  # slow_down extended interval to ten seconds
    clock[0] += 5
    client.post(endpoint + '/poll')
    assert len(calls) == 4
    assert 'long-secret-never-return' not in client.get(endpoint).text
    assert client.post(endpoint + '/cancel').status_code == 200
    clock[0] += 10
    assert client.post(endpoint + '/poll').status_code == 404
    assert len(calls) == 4
    # Expiry is capped locally, no late request or result may authorize.
    flow2 = start(client, method='device_code')
    clock[0] += 41
    assert client.post(f"/api/accounts/oauth/flows/{flow2['flow_id']}/poll").json()['status'] == 'expired'
    assert len(calls) == 5


@pytest.mark.skipif(not os.environ.get('MAIL_CORE_DATABASE_URL'), reason='PG required')
def test_device_concurrent_poll_and_save_use_same_identity_guards_pg(monkeypatch):
    clock = [20000.0]
    monkeypatch.setattr(oauth_flow, 'time', SimpleNamespace(time=lambda: clock[0]))
    client = login()
    exchanges = []
    email = f'device-{uuid.uuid4().hex[:8]}@outlook.com'
    def post(url, form):
        if url.endswith('/devicecode'):
            return {'device_code': 'private-device-code', 'user_code': 'GOOD-CODE',
                'verification_uri': 'https://microsoft.com/devicelogin', 'expires_in': 900, 'interval': 5}
        exchanges.append(dict(form))
        return {'access_token': 'opaque-success', 'refresh_token': 'device-refresh', 'scope': SCOPE}
    oauth_flow.set_oauth_http_hooks(token_post=post,
        profile_get=lambda url, _at: {'id': 'device-user', 'mail': email} if '/me?' in url else {'id': 'inbox'})
    flow = start(client, method='device_code', tenant='consumers')
    assert flow['expires_at'] == 20600
    clock[0] += 5
    barrier = Barrier(2)
    def poll(_index):
        sibling = TestClient(app)
        sibling.cookies.update(client.cookies)
        sibling.headers.update(client.headers)
        barrier.wait(5)
        return sibling.post(f"/api/accounts/oauth/flows/{flow['flow_id']}/poll")
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(poll, range(2)))
    # B2: the locked claim advances next_poll_at before releasing the flow
    # lock, so a poller that arrives while the exchange is in flight gets
    # 429 DevicePollTooSoon instead of duplicating the token exchange. A
    # poller that arrives after the first one persisted sees the
    # authorized flow. The invariant is one exchange and no duplicate
    # authorization work.
    assert any(r.status_code == 200 and r.json()['status'] == 'authorized' for r in results)
    for result in results:
        if result.status_code == 200:
            assert result.json()['status'] == 'authorized'
        else:
            assert result.status_code == 429
            assert result.headers.get('Retry-After')
    assert len(exchanges) == 1
    saved = client.post('/api/accounts', json={'provider': 'graph', 'oauth_flow_id': flow['flow_id']})
    assert saved.status_code == 200, saved.text
    assert saved.json()['email'] == email
    assert client.post('/api/accounts', json={'provider': 'graph', 'oauth_flow_id': flow['flow_id']}).status_code in (400, 404)


@pytest.mark.parametrize('verification_uri', ['https://evil.example/devicelogin',
    'http://microsoft.com/devicelogin', 'https://microsoft.com/devicelogin?code=hidden'])
def test_device_untrusted_verification_url_is_rejected(api_client, monkeypatch, verification_uri):
    monkeypatch.delenv('KKMAIL_SIDECAR', raising=False)
    oauth_flow.set_oauth_http_hooks(token_post=lambda *_args: {'device_code': 'secret',
        'user_code': 'ABCD', 'verification_uri': verification_uri, 'expires_in': 60, 'interval': 5})
    result = api_client.post('/api/accounts/oauth/start', json={'provider': 'microsoft',
        'method': 'device_code', 'client_id': 'own-client'})
    assert result.status_code == 400
    assert 'evil.example' not in result.text


@pytest.mark.parametrize('error,description,expected', [
    ('authorization_declined', '', '拒绝'), ('expired_token', '', '失效'),
    ('invalid_client', 'AADSTS7000218 secret missing; client_secret=do-not-echo', '公共客户端'),
    ('access_denied', 'AADSTS65001 admin consent required', '管理员'),
    ('invalid_request', 'AADSTS50011', '回调地址'),
    ('unauthorized_client', 'AADSTS700016', '租户'),
])
def test_microsoft_errors_are_actionable_and_never_echo_secrets(api_client, monkeypatch, error, description, expected):
    flow = start(api_client)
    oauth_flow.set_oauth_http_hooks(token_post=lambda *_args: {
        'error': error, 'error_description': description + ' access_token=do-not-echo',
    })
    assert authorize(flow).status_code == 400
    status = api_client.get(f"/api/accounts/oauth/flows/{flow['flow_id']}")
    assert expected in status.json()['error'] and 'do-not-echo' not in status.text
    assert status.headers['Cache-Control'] == 'no-store'


def test_device_http_429_retry_after_late_success_and_session_epoch(monkeypatch):
    clock = [30000.0]
    monkeypatch.setattr(oauth_flow, 'time', SimpleNamespace(time=lambda: clock[0]))
    client = login()
    requests = []
    mode = ['rate-limit']
    def post(url, form):
        requests.append(dict(form))
        if url.endswith('/devicecode'):
            return {'device_code': 'private-code', 'user_code': 'ABCD-EFGH',
                'verification_uri': 'https://microsoft.com/devicelogin', 'expires_in': 60, 'interval': 5}
        if mode[0] == 'rate-limit':
            raise ProviderHttpError('provider body secret', status=429, body='secret body', headers={'Retry-After': '30'})
        clock[0] += 61  # Provider responds after the local/remote deadline.
        return {'access_token': 'late-token', 'refresh_token': 'late-refresh', 'scope': SCOPE}
    oauth_flow.set_oauth_http_hooks(token_post=post,
        profile_get=lambda *_args: {'id': 'never-accepted', 'mail': 'late@outlook.com'})
    flow = start(client, method='device_code')
    endpoint = f"/api/accounts/oauth/flows/{flow['flow_id']}/poll"
    clock[0] += 5
    assert client.post(endpoint).json()['status'] == 'pending'
    clock[0] += 29
    client.post(endpoint)
    assert len(requests) == 2
    mode[0] = 'late-success'
    clock[0] += 1
    result = client.post(endpoint)
    assert result.json()['status'] == 'expired'
    assert 'late-token' not in result.text and 'private-code' not in result.text
    fresh = start(client, method='device_code')
    assert client.post('/api/auth/logout').status_code == 200
    logged_again = login()
    assert logged_again.post(f"/api/accounts/oauth/flows/{fresh['flow_id']}/poll").status_code == 403
    assert len(requests) == 4


def test_device_registration_failure_has_configuration_help(api_client, monkeypatch):
    oauth_flow.set_oauth_http_hooks(token_post=lambda *_args: (_ for _ in ()).throw(
        ProviderHttpError('raw secret', status=400, body='{"error":"unauthorized_client","error_description":"AADSTS7000218 client_secret=hidden"}')))
    result = api_client.post('/api/accounts/oauth/start', json={
        'provider': 'microsoft', 'method': 'device_code', 'client_id': 'own-id'})
    assert result.status_code == 400
    assert '公共客户端' in result.text and 'hidden' not in result.text

@pytest.mark.skipif(not os.environ.get('MAIL_CORE_DATABASE_URL'), reason='PG required')
@pytest.mark.parametrize('field', ['oauth_tenant', 'microsoft_user_id'])
def test_malformed_new_graph_config_is_rejected_before_commit(api_client, field):
    response = api_client.post('/api/accounts', json={'provider': 'graph', 'email': 'typed@outlook.com',
        'config': {field: ['not-a-string']}, 'credentials': {'client_id': 'cid', 'refresh_token': 'rt'}})
    assert response.status_code == 400
    assert api_client.get('/api/accounts').json()['accounts'] == []


def test_production_token_transport_preserves_rate_limit_headers(monkeypatch):
    import io
    import urllib.error
    import urllib.request
    from mail_core.providers.oauth import default_urllib_token_post
    def limited(req, **kwargs):
        raise urllib.error.HTTPError(req.full_url, 429, 'limited', {'Retry-After': '30'}, io.BytesIO(b'{}'))
    patch_gateway(monkeypatch, limited)
    with pytest.raises(ProviderHttpError) as caught:
        default_urllib_token_post('POST', 'https://login.microsoftonline.com/common/oauth2/v2.0/token', {})
    assert caught.value.status == 429 and caught.value.headers['retry-after'] == '30'

@pytest.mark.skipif(not os.environ.get('MAIL_CORE_DATABASE_URL'), reason='PG required')
def test_device_reauthorization_checks_identity_and_preserves_original_on_failure_pg(monkeypatch):
    clock = [40000.0]
    monkeypatch.setattr(oauth_flow, 'time', SimpleNamespace(time=lambda: clock[0]))
    client = login()
    created = client.post('/api/accounts', json={'provider': 'graph', 'email': 'device-edit@outlook.com',
        'config': {'microsoft_user_id': 'expected-user', 'oauth_tenant': 'common'},
        'credentials': {'client_id': 'own-microsoft-client', 'refresh_token': 'original-refresh'}})
    assert created.status_code == 200
    account_id = created.json()['id']
    with get_session_factory()() as db:
        ref = db.get(Account, uuid.UUID(account_id)).credential_ref
    identity = ['unexpected-user']
    def post(url, _form):
        if url.endswith('/devicecode'):
            return {'device_code': 'private', 'user_code': 'SHOW-CODE',
                'verification_uri': 'https://microsoft.com/devicelogin', 'expires_in': 600, 'interval': 5}
        return {'access_token': 'opaque-reauthorized', 'refresh_token': 'new-device-refresh', 'scope': SCOPE}
    oauth_flow.set_oauth_http_hooks(token_post=post,
        profile_get=lambda url, _at: {'id': identity[0], 'mail': 'device-edit@outlook.com'} if '/me?' in url else {'id': 'inbox'})
    wrong = start(client, method='device_code', intent='reauthorize', account_id=account_id)
    clock[0] += 5
    assert client.post(f"/api/accounts/oauth/flows/{wrong['flow_id']}/poll").json()['status'] == 'failed'
    assert load_json_secret(get_credential_store(), ref)['refresh_token'] == 'original-refresh'
    identity[0] = 'expected-user'
    good = start(client, method='device_code', intent='reauthorize', account_id=account_id)
    clock[0] += 5
    assert client.post(f"/api/accounts/oauth/flows/{good['flow_id']}/poll").json()['status'] == 'authorized'
    assert load_json_secret(get_credential_store(), ref)['refresh_token'] == 'original-refresh'
    saved = client.patch(f'/api/accounts/{account_id}', json={'oauth_flow_id': good['flow_id']})
    assert saved.status_code == 200
    assert load_json_secret(get_credential_store(), ref)['refresh_token'] == 'new-device-refresh'


def test_microsoft_callback_cross_provider_replay_and_missing_mailbox_fail_closed(api_client, monkeypatch):
    browser = TestClient(app)
    flow = start(api_client)
    state = parse_qs(urlsplit(flow['auth_url']).query)['state'][0]
    assert browser.post(f"/api/accounts/oauth/flows/{flow['flow_id']}/poll").status_code == 401
    successful_hooks('cross-provider@outlook.com')
    assert authorize(flow).status_code == 200
    assert authorize(flow).status_code == 400
    missing = start(api_client)
    oauth_flow.set_oauth_http_hooks(token_post=lambda *_args: {
        'access_token': 'opaque', 'refresh_token': 'rt', 'scope': SCOPE},
        profile_get=lambda url, _at: {'id': 'no-mailbox', 'mail': 'profile-only@example.com'} if '/me?' in url else {})
    assert authorize(missing, code='no-mailbox-code').status_code == 400
    assert '邮箱' in api_client.get(f"/api/accounts/oauth/flows/{missing['flow_id']}").json()['error']

@pytest.mark.skipif(not os.environ.get('MAIL_CORE_DATABASE_URL'), reason='PG required')
def test_verified_oauth_save_rejects_mixed_manual_credentials_without_consuming_result_pg(api_client, monkeypatch):
    successful_hooks('verified-only@outlook.com')
    flow = start(api_client)
    assert authorize(flow).status_code == 200
    mixed = api_client.post('/api/accounts', json={'provider': 'graph', 'oauth_flow_id': flow['flow_id'],
        'credentials': {'refresh_token': 'unverified-manual-token'}})
    assert mixed.status_code == 400
    saved = api_client.post('/api/accounts', json={'provider': 'graph', 'oauth_flow_id': flow['flow_id']})
    assert saved.status_code == 200
    edit = start(api_client, intent='reauthorize', account_id=saved.json()['id'])
    assert authorize(edit, code='edit-mixed-code').status_code == 200
    mixed_edit = api_client.patch('/api/accounts/' + saved.json()['id'], json={'oauth_flow_id': edit['flow_id'],
        'credentials': {'refresh_token': 'unverified-manual-token'}})
    assert mixed_edit.status_code == 400
    assert api_client.patch('/api/accounts/' + saved.json()['id'], json={'oauth_flow_id': edit['flow_id']}).status_code == 200

@pytest.mark.skipif(not os.environ.get('MAIL_CORE_DATABASE_URL'), reason='PG required')
@pytest.mark.parametrize('provider', ['graph'])
def test_legacy_oauth_ordinary_save_and_group_move_do_not_require_new_secret_pg(api_client, provider):
    created = api_client.post('/api/accounts', json={'provider': provider, 'email': f'legacy-{provider}@example.com',
        'credentials': {'client_id': 'original-client', 'refresh_token': 'original-refresh'}})
    assert created.status_code == 200
    account_id = created.json()['id']
    group = api_client.post('/api/groups', json={'name': 'legacy-move'}).json()['id']
    with get_session_factory()() as db:
        ref = db.get(Account, uuid.UUID(account_id)).credential_ref
    original = load_json_secret(get_credential_store(), ref)
    for patch in ({}, {'group_id': group}):
        saved = api_client.patch('/api/accounts/' + account_id, json=patch)
        assert saved.status_code == 200
        assert saved.json()['oauth_client_type'] is None
        assert load_json_secret(get_credential_store(), ref) == original
    assert saved.json()['group_id'] == group
    # Explicit invalid upgrades still fail; the server validation was not weakened.
    rejected = api_client.patch('/api/accounts/' + account_id, json={'config': {'oauth_client_type': 'confidential'}})
    assert rejected.status_code == 400
    assert load_json_secret(get_credential_store(), ref) == original


@pytest.mark.skipif(not os.environ.get('MAIL_CORE_DATABASE_URL'), reason='PG required')
def test_sending_consent_is_optional_and_bound_to_original_account(monkeypatch):
    client = login()
    email = f'ms-{uuid.uuid4().hex[:8]}@outlook.com'
    successful_hooks(email)
    created = start(client, tenant='consumers')
    assert authorize(created).status_code == 200
    saved = client.post('/api/accounts', json={'provider': 'graph', 'oauth_flow_id': created['flow_id']})
    assert saved.status_code == 200
    aid = saved.json()['id']

    def state():
        return next(row for row in client.get('/api/senders').json() if row['id'] == aid)

    def send_flow():
        flow = start(client, intent='reauthorize', account_id=aid, enable_sending=True)
        assert 'Mail.Send' in flow['auth_url']
        return flow

    assert not state()['enabled']
    with get_session_factory()() as db:
        ref = db.get(Account, uuid.UUID(aid)).credential_ref
    before = load_json_secret(get_credential_store(), ref)
    declined = send_flow()
    assert authorize(declined, uuid.uuid4().hex).status_code == 400
    assert client.patch('/api/accounts/' + aid, json={'oauth_flow_id': declined['flow_id']}).status_code >= 400
    assert load_json_secret(get_credential_store(), ref) == before
    assert not state()['enabled']
    successful_hooks(email, scope=SCOPE + ' Mail.Send')
    approved = send_flow()
    assert authorize(approved, uuid.uuid4().hex).status_code == 200
    result = client.patch('/api/accounts/' + aid, json={'oauth_flow_id': approved['flow_id']})
    assert result.status_code == 200, result.text
    assert state()['available']
    from email.message import EmailMessage
    from types import SimpleNamespace
    from contextlib import nullcontext
    from urllib.error import HTTPError
    from mail_core.accounts import submission

    mail = EmailMessage()
    mail['From'] = email
    mail['To'] = email
    mail.set_content('受控回环')
    calls = []

    def receive(request, **kwargs):
        # A simultaneous account edit must not replace the verified sender while
        # the Graph token is being used. Probe a separate PostgreSQL transaction.
        from sqlalchemy.exc import OperationalError

        with get_session_factory()() as competing:
            with pytest.raises(OperationalError) as locked:
                competing.scalar(select(Account.id).where(
                    Account.id == uuid.UUID(aid)
                ).with_for_update(nowait=True))
            assert locked.value.orig.sqlstate == "55P03"
        assert request.get_header('Authorization') == 'Bearer opaque-ms-access'
        calls.append(request.full_url)
        if len(calls) == 2:
            raise HTTPError(request.full_url, 401, "expired", {}, None)
        return nullcontext(SimpleNamespace(status=202))

    monkeypatch.setattr(submission, 'urlopen_outbound', receive)
    with get_session_factory()() as session:
        assert submission.submit_for_account(session, uuid.UUID(aid), mail).state == 'accepted'
        with pytest.raises(ValueError, match='重新授权'):
            submission.submit_for_account(session, uuid.UUID(aid), mail)
    assert len(calls) == 2
    assert client.post('/api/senders/' + aid + '/default').status_code == 200
    assert state()['is_default']
    assert client.post('/api/senders/' + aid + '/disable').status_code == 200
    assert not state()['enabled'] and not state()['is_default']
    with get_session_factory()() as session:
        with pytest.raises(ValueError, match='不可发信'):
            submission.submit_for_account(session, uuid.UUID(aid), mail)
    assert len(calls) == 2


@pytest.mark.skipif(not os.environ.get('MAIL_CORE_DATABASE_URL'), reason='PG required')
def test_smtp_connect_only_does_not_save_or_disclose_password(monkeypatch):
    from mail_core.api import senders
    from types import SimpleNamespace

    client = login()
    email = f'{uuid.uuid4().hex}@gmail.com'
    response = client.post('/api/accounts', json={
        'email': email, 'provider': 'imap', 'config': {'imap_host': 'imap.gmail.com'},
        'credentials': {'password': uuid.uuid4().hex},
    })
    assert response.status_code == 200
    aid = response.json()['id']
    path = '/api/senders/' + aid
    attempts = []

    def connect(account, settings, password):
        attempts.append(settings.host)
        return SimpleNamespace(close=lambda: None)

    monkeypatch.setattr(senders, 'smtp_login', connect)
    payload = {'host': 'smtp.gmail.com', 'username': email, 'password': uuid.uuid4().hex}

    def state():
        result = client.get('/api/senders')
        assert payload['password'] not in result.text
        return next(row for row in result.json() if row['id'] == aid)

    assert state()['host'] == 'smtp.gmail.com'
    invalid = client.post(path + '/smtp', json={'password': payload['password']})
    assert invalid.status_code == 422
    assert payload['password'] not in invalid.text
    assert client.post(path + '/smtp?test_only=true', json=payload).status_code == 200
    assert not state()['enabled']
    assert client.post(path + '/smtp', json=payload).status_code == 200
    assert state()['enabled']
    changed = dict(payload, host='other.example.org', password=None)
    assert client.post(path + '/smtp', json=changed).status_code == 400
    assert attempts == ['smtp.gmail.com', 'smtp.gmail.com']
    assert client.post(path + '/disable').status_code == 200
    assert not state()['enabled']
