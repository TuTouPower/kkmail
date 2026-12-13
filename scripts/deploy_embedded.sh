#!/usr/bin/env bash
# Deploy the sole single-host stack (API + embedded Worker in one process,
# PostgreSQL) from this checkout. This is the only deployment script
# (t0242 removed the former distributed multi-container deploy path).
#
# Order is a safety contract:
#   1. read-only schema preflight (zero writes) against the running DB
#   2. sealed encrypted backup, run as the application uid from the app
#      image, exported host-side and verified before publication
#   3. build the new app image, tag rollback/commit images
#   4. switch services, then verify /ready, /health and that the served
#      SPA index/assets byte-match the deployed image
# Any failure in steps 1-2 aborts with a non-zero exit before any build
# or service switch: running containers keep serving untouched and no
# half-published backup package is left behind. A failure after the
# backup was published keeps the package as the rollback source.
#
# Fresh install (no data yet): postgres is started first so the
# preflight can run; the sealed backup is skipped only when the database
# is verified empty (no alembic_version/accounts tables). A stopped
# container whose volume already holds data is an existing deployment:
# the backup gate applies in full. Container run-state alone never
# decides whether to back up.
#
# Usage: scripts/deploy_embedded.sh
set -Eeuo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

python_bin="$repo_root/.venv/bin/python"
if [[ ! -x "$python_bin" ]]; then
    python_bin="python3"
fi

fail() {
    printf 'deploy_embedded: %s\n' "$1" >&2
    exit 1
}

for command_name in git docker curl python3; do
    command -v "$command_name" >/dev/null 2>&1 || fail "missing required command: $command_name"
done

compose_file="docker-compose.embedded.yml"
# Secrets are never defaulted. Resolve the stack environment through Compose
# itself so exported variables and the repo-root .env (Compose's default env
# file) follow exactly one precedence rule, and a missing required value
# fails here -- before preflight, backup, build, or switch. A bespoke .env
# parser would drift from Compose's semantics and can corrupt values that
# contain shell metacharacters.
if ! compose_config="$(docker compose -f "$compose_file" config --format json)"; then
    fail "cannot resolve the stack configuration; fix the environment error above (see docs/guides/deployment.md)"
fi
if ! secret_exports="$("$python_bin" -c '
import json
import shlex
import sys

services = json.load(sys.stdin).get("services") or {}
locations = {
    "POSTGRES_PASSWORD": ("postgres", "POSTGRES_PASSWORD"),
    "MAIL_CORE_SECRET_KEY": ("app", "MAIL_CORE_SECRET_KEY"),
    "MAIL_CORE_BLOB_KEY_V1": ("app", "MAIL_CORE_BLOB_KEY_V1"),
    "MAIL_CORE_BACKUP_KEY": ("app", "MAIL_CORE_BACKUP_KEY"),
}
for name, (service, key) in locations.items():
    environment = (services.get(service) or {}).get("environment") or {}
    value = environment.get(key) or ""
    print(f"export {name}={shlex.quote(value)}")
' <<<"$compose_config")"; then
    fail "cannot read the resolved stack secrets from the compose configuration"
fi
eval "$secret_exports"
unset compose_config secret_exports
for var in POSTGRES_PASSWORD MAIL_CORE_SECRET_KEY MAIL_CORE_BLOB_KEY_V1 MAIL_CORE_BACKUP_KEY; do
    [[ -n "${!var:-}" ]] || fail "$var must be set (see docs/guides/deployment.md)"
done
# POSTGRES_PASSWORD is interpolated unescaped into DATABASE_URL, so reject
# anything outside the URL-safe charset before doing any work.
[[ "${POSTGRES_PASSWORD:-}" =~ ^[A-Za-z0-9_-]+$ ]] || fail "POSTGRES_PASSWORD must match ^[A-Za-z0-9_-]+\$ (embedded unescaped in DATABASE_URL)"

# This file is the sole stack: exactly one postgres and one app service
# by default (the maintenance-profile backup service never starts via a
# bare `up`). The JSON call above already validated the compose file.
services="$(docker compose -f "$compose_file" config --services | sort | tr '\n' ' ')"
[[ "$services" == "app postgres " ]] || fail "embedded stack must define exactly 'app' and 'postgres' services (got: $services)"

# Pinned base images are a managed local baseline (config/base_images.lock).
# Assert they exist BEFORE any backup, build, or service switch: BuildKit
# only reaches a registry when a FROM tag is not resolvable locally, and
# under the reverse-isolation setup the daemon has no registry path -- so a
# missing base image would otherwise fail the deploy only after every
# irreversible step had already run.
lock="$repo_root/config/base_images.lock"
[[ -f "$lock" ]] || fail "missing $lock"
while read -r base_tag _base_digest; do
    [[ -n "$base_tag" ]] || continue
    docker image inspect "$base_tag" >/dev/null 2>&1 \
        || fail "pinned base image '$base_tag' is missing from the local daemon; run scripts/pin_base_images.sh (the daemon must never reach a registry)"
done < <("$python_bin" - "$lock" <<'PY'
import json, sys
for tag, digest in json.load(open(sys.argv[1])).items():
    if not tag.startswith("_"):
        print(tag, digest)
PY
)

# Ensure postgres is up for preflight/probe. Whether a sealed backup is
# required is decided AFTER preflight by probing the database contents
# (see below), never by container run-state: a stopped container with a
# populated volume is still an existing deployment.
pg_started_by_script=0
pg_running=0
if docker inspect kkmail-mail-core-pg >/dev/null 2>&1 \
    && [[ "$(docker inspect --format '{{.State.Running}}' kkmail-mail-core-pg 2>/dev/null || true)" == "true" ]]; then
    pg_running=1
fi

if [[ "$pg_running" == "0" ]]; then
    pg_started_by_script=1
    docker compose -f "$compose_file" up -d postgres
    pg_ready=0
    for _ in $(seq 1 60); do
        if docker exec kkmail-mail-core-pg pg_isready -U kkmail -d kkmail_mail >/dev/null 2>&1; then
            pg_ready=1
            break
        fi
        sleep 2
    done
    [[ "$pg_ready" == "1" ]] || fail "postgres did not become ready for preflight; see 'docker compose -f $compose_file logs postgres'"
fi

# Step 1: read-only schema preflight (zero writes). Same orchestration as
# startup (python -m mail_core --check-migrations). The host reaches the
# database at 127.0.0.1:5433 (postgres:5432 inside the Compose network).
# shellcheck source=lib/preflight_schema_gate.sh
source "$repo_root/scripts/lib/preflight_schema_gate.sh"
export MAIL_CORE_DATABASE_URL="postgresql+psycopg://kkmail:${POSTGRES_PASSWORD}@127.0.0.1:5433/kkmail_mail"
# Abort before any build/switch, restoring postgres run-state when this
# script was the one that started it.
abort_before_switch() {
    if [[ "$pg_started_by_script" == "1" ]]; then
        docker compose -f "$compose_file" stop postgres >/dev/null 2>&1 || true
    fi
    fail "$1"
}

if ! mail_core_preflight_check "$repo_root" "$python_bin"; then
    abort_before_switch "preflight schema check failed; refusing to back up, build, or switch services (the check itself performs zero writes; running containers are untouched)"
fi

# Decide from database contents whether an existing deployment must be
# sealed. Any probe failure fails closed (abort before build/switch).
probe_rc=0
existing_tables="$(docker exec kkmail-mail-core-pg psql -U kkmail -d kkmail_mail -tA -c "SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_name IN ('alembic_version','accounts')" 2>/dev/null)" \
    || probe_rc=$?
if [[ "$probe_rc" != "0" ]]; then
    abort_before_switch "could not probe existing database contents; refusing to build or switch services"
fi
existing_tables="$(printf '%s' "$existing_tables" | tr -d '[:space:]')"
if ! [[ "$existing_tables" =~ ^[0-9]+$ ]]; then
    abort_before_switch "could not probe existing database contents (unexpected probe output); refusing to build or switch services"
fi
db_has_existing_data=0
if [[ "$existing_tables" != "0" ]]; then
    db_has_existing_data=1
fi

stamp="$(date +%Y%m%d_%H%M%S)"
commit="$(git rev-parse --short=8 HEAD)"
backup_dir="$repo_root/.scratch/deploy_backup_$stamp"
staging_dir="$repo_root/.scratch/.deploy_backup_staging_$stamp"
backup_container="kkmail-deploy-backup-$stamp"
created_backup_dir=0
backup_published=0
backup_dir_display="(verified-empty database: nothing to seal)"

cleanup_deploy_backup() {
    local status=$?
    trap - EXIT
    docker rm -f "$backup_container" >/dev/null 2>&1 || true
    rm -rf "$staging_dir"
    if [[ "$status" != "0" && "$created_backup_dir" == "1" && "$backup_published" == "0" ]]; then
        # Never leave a package that later rollback steps could mistake
        # for a complete backup. A package published before a later
        # deployment failure is kept on purpose as the rollback source.
        rm -rf "$backup_dir"
    fi
    exit "$status"
}

# Step 2: sealed encrypted backup BEFORE building/switching the app.
# Required whenever the database already holds tables (including a
# stopped-but-populated deployment); skipped only for a verified-empty
# fresh database, which holds nothing to seal.
if [[ "$db_has_existing_data" == "1" ]]; then
    trap cleanup_deploy_backup EXIT
    mkdir -p "$repo_root/.scratch"
    mkdir "$backup_dir"
    created_backup_dir=1
    mkdir "$staging_dir"
    # Host-side paths are private for their whole lifetime. The backup
    # process never writes here: it runs as the application uid and
    # reads 0600 blobs in the container; the host exports afterwards.
    chmod 0700 "$backup_dir" "$staging_dir"

    docker compose -f "$compose_file" --profile maintenance run --build --name "$backup_container" -T backup
    [[ -d "$staging_dir" ]] || fail "backup export staging directory disappeared"

    PYTHONPATH="$repo_root/src${PYTHONPATH:+:$PYTHONPATH}" "$python_bin" -m mail_core.backup.export \
        --container "$backup_container" \
        --staging-dir "$staging_dir" \
        --backup-dir "$backup_dir"
    [[ -s "$backup_dir/package/backup.kkbak" ]] || fail "sealed backup package is missing"
    # The export tool already verifies the sealed package
    # (verify_backup_package) before its atomic publication; reaching
    # this line means the published package is verified complete.
    backup_published=1
    backup_dir_display="$backup_dir/package"
    docker rm -f "$backup_container" >/dev/null 2>&1 || true
    rmdir "$staging_dir"
else
    printf 'deploy_embedded: verified-empty database; skipping sealed pre-upgrade backup (no existing data to seal)\n'
fi

# Tag the currently running app image for rollback (if any) before the
# build replaces it.
image_repo() {
    local image="$1"
    if [[ "$image" == *"@"* ]]; then
        printf '%s' "${image%%@*}"
    elif [[ "$image" == *:* && "${image##*/}" == *:* ]]; then
        printf '%s' "${image%:*}"
    else
        printf '%s' "$image"
    fi
}

rollback_tag=""
if docker inspect kkmail-mail-core-app >/dev/null 2>&1; then
    app_image_id="$(docker inspect --format '{{.Image}}' kkmail-mail-core-app)"
    app_image_name="$(docker inspect --format '{{.Config.Image}}' kkmail-mail-core-app)"
    rollback_tag="rollback-$stamp"
    docker image tag "$app_image_id" "$(image_repo "$app_image_name"):$rollback_tag"
fi

# Step 3: build the new app image (no --pull: the pinned local baseline
# resolves every FROM locally, so zero registry requests).
docker compose -f "$compose_file" build app
app_image="$(docker compose -f "$compose_file" config --images | grep -E -- '-app(:|$)' | head -n 1)"
[[ -n "$app_image" ]] || fail "could not resolve built image for service: app"
docker image tag "$app_image" "$(image_repo "$app_image"):$commit"

# Step 4: switch services (the single process runs migrations before
# serving), then verify readiness, health, and served SPA bytes.
docker compose -f "$compose_file" up -d

ready=0
for _ in $(seq 1 60); do
    if curl --fail --silent http://127.0.0.1:37281/ready >/dev/null; then
        ready=1
        break
    fi
    sleep 2
done
[[ "$ready" == "1" ]] || fail "app did not become ready; keep the sealed backup and rollback image"
curl --fail --silent http://127.0.0.1:37281/health >/dev/null || fail "app health check failed"

"$python_bin" "$repo_root/scripts/spa_verify.py"

docker compose -f "$compose_file" ps
printf 'deployed_commit=%s\nbackup=%s\nrollback_tag=%s\n' \
    "$commit" "$backup_dir_display" "${rollback_tag:-(none)}"
