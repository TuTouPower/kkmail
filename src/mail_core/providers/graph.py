from __future__ import annotations
import inspect
import uuid
from dataclasses import dataclass, field
from typing import Any, Sequence
from mail_core.providers.base import (
    DeltaPage,
    FolderStatus,
    IdleNotSupportedError,
    MetadataPage,
    RateLimitHint,
    ReconcileAction,
    RemoteFolder,
    RemoteOperationResult,
)
from mail_core.providers.connection_slots import is_capacity_error
from mail_core.providers.http import (
    CursorInvalidError,
    ProviderHttpError,
    RateLimitedError,
)
from mail_core.providers.parsing.graph_delta import (
    parse_graph_delta,
    parse_graph_metadata_page,
)

_GRAPH_WELL_KNOWN_ROLES: dict[str, str] = {
    "inbox": "inbox",
    "sentitems": "sent",
    "deleteditems": "trash",
    "drafts": "drafts",
    "junkemail": "junk",
    "archive": "archive",
}
MAX_GRAPH_PAGES_PER_CALL = 100
MAX_GRAPH_ITEMS_PER_CALL = 50000


class GraphNotConfiguredError(NotImplementedError):
    pass


class GraphPaginationError(RuntimeError):
    pass


def _assert_single_page_within_item_limit(data: Any, context: str) -> None:
    if isinstance(data, dict):
        value = data.get("value")
        if isinstance(value, (list, tuple)) and len(value) > MAX_GRAPH_ITEMS_PER_CALL:
            raise GraphPaginationError(
                f"Graph {context} page exceeded the {MAX_GRAPH_ITEMS_PER_CALL} item limit"
            )


def graph_folder_role(
    folder: dict[str, Any],
    inbox_id: str | None = None,
    well_known_ids: dict[str, str] | None = None,
) -> str:
    fid = folder.get("id")
    if well_known_ids and fid in well_known_ids:
        return well_known_ids[fid]
    if inbox_id and fid == inbox_id:
        return "inbox"
    inbox_known = inbox_id is not None or (
        well_known_ids is not None and "inbox" in well_known_ids.values()
    )
    if not inbox_known and (folder.get("displayName") or "").strip().lower() == "inbox":
        return "inbox"
    return "other"


def _raise_mapped(exc: ProviderHttpError, path: str = "") -> None:
    status = exc.status or 0
    body = exc.body
    text = str(body).lower() if body is not None else str(exc).lower()
    if status == 429:
        raise RateLimitedError(str(exc), body=body, headers=exc.headers) from exc
    from mail_core.providers.oauth import _url_is_sync_cursor_endpoint

    if (
        status == 410
        or "syncstatenotfound" in text
        or "resyncrequired" in text
        or (status == 404 and _url_is_sync_cursor_endpoint(path))
    ):
        raise CursorInvalidError(
            str(exc), status=status, body=body, headers=exc.headers
        ) from exc
    raise exc


def _subrequest_error_message(body: Any, status: int) -> str:
    detail = None
    if isinstance(body, dict):
        err = body.get("error")
        detail = (
            err.get("message") or err.get("code")
            if isinstance(err, dict)
            else err or body.get("message")
        )
    return (
        f"HTTP {status} Graph subrequest failed: {detail}"
        if detail
        else f"HTTP {status} Graph subrequest failed"
    )


@dataclass
class GraphProvider:
    credential_ref: str
    transport: Any | None = None
    timeout: float = 30.0
    traffic_class: Any = "foreground"
    permit_factory: Any = None
    supports_inline_mime_prefetch: bool = field(default=True, init=False, repr=False)
    _calls: list[str] = field(default_factory=list, repr=False)

    def _call(
        self, method: str, path: str, params: dict[str, Any] | None = None
    ) -> Any:
        if self.transport is None:
            raise GraphNotConfiguredError("Graph HTTP transport not configured")
        from mail_core.providers.connection_slots import permit_scope

        try:
            with permit_scope(self.permit_factory, self.traffic_class):
                try:
                    parameters = inspect.signature(self.transport).parameters
                    accepts_timeout = "timeout" in parameters or any(
                        (
                            p.kind == inspect.Parameter.VAR_KEYWORD
                            for p in parameters.values()
                        )
                    )
                except (TypeError, ValueError):
                    accepts_timeout = False
                if accepts_timeout:
                    return self.transport(
                        method, path, params or {}, timeout=self.timeout
                    )
                return self.transport(method, path, params or {})
        except (RateLimitedError, CursorInvalidError):
            raise
        except ProviderHttpError as exc:
            _raise_mapped(exc, path)
            raise

    def list_folders(self) -> Sequence[RemoteFolder]:
        self._calls.append("list_folders")
        if self.transport is None:
            raise GraphNotConfiguredError("Graph HTTP transport not configured")
        well_known_ids: dict[str, str] = {}
        for wk_name, role in _GRAPH_WELL_KNOWN_ROLES.items():
            try:
                data = self._call("GET", f"/me/mailFolders/{wk_name}", {})
            except ProviderHttpError as exc:
                if exc.status != 404:
                    raise
                continue
            if isinstance(data, dict) and data.get("id"):
                well_known_ids[str(data["id"])] = role
        inbox_id = next(
            (fid for fid, r in well_known_ids.items() if r == "inbox"), None
        )
        page_count = item_count = 0

        def _fetch_all_pages(url: str) -> list[dict[str, Any]]:
            nonlocal page_count, item_count
            items: list[dict[str, Any]] = []
            current_url: str | None = url
            visited_urls: set[str] = set()
            while current_url:
                if current_url in visited_urls:
                    raise GraphPaginationError(
                        "Graph folder pagination returned a repeated nextLink"
                    )
                if page_count >= MAX_GRAPH_PAGES_PER_CALL:
                    raise GraphPaginationError(
                        "Graph folder pagination exceeded the page limit"
                    )
                visited_urls.add(current_url)
                data = self._call("GET", current_url, {})
                page_count += 1
                page_items = data.get("value") or []
                item_count += len(page_items)
                if item_count > MAX_GRAPH_ITEMS_PER_CALL:
                    raise GraphPaginationError(
                        "Graph folder pagination exceeded the item limit"
                    )
                items.extend(page_items)
                current_url = data.get("@odata.nextLink") or data.get("next_link")
            return items

        def _collect(
            url: str, parent_id: str | None, visited: set[str]
        ) -> list[RemoteFolder]:
            folders: list[RemoteFolder] = []
            for f in _fetch_all_pages(url):
                fid = str(f["id"])
                if fid in visited:
                    continue
                visited.add(fid)
                folders.append(
                    RemoteFolder(
                        remote_id=fid,
                        name=f.get("displayName") or fid,
                        role=graph_folder_role(
                            f, inbox_id=inbox_id, well_known_ids=well_known_ids
                        ),
                        parent_remote_id=parent_id,
                    )
                )
                if int(f.get("childFolderCount") or 0) > 0:
                    folders.extend(
                        _collect(
                            f"/me/mailFolders/{fid}/childFolders",
                            parent_id=fid,
                            visited=visited,
                        )
                    )
            return folders

        return _collect("/me/mailFolders", None, set())

    def full_scan(
        self, folder_remote_id: str, cursor: dict[str, Any] | None
    ) -> MetadataPage:
        return self.fetch_metadata_page(folder_remote_id, cursor)

    def fetch_metadata_page(
        self, folder_remote_id: str, cursor: dict[str, Any] | None
    ) -> MetadataPage:
        self._calls.append("fetch_metadata_page")
        if self.transport is None:
            raise GraphNotConfiguredError("Graph message list not wired yet")
        path = (cursor or {}).get(
            "next_link"
        ) or f"/me/mailFolders/{folder_remote_id}/messages"
        data = self._call("GET", path, {})
        _assert_single_page_within_item_limit(data, "metadata")
        return parse_graph_metadata_page(data)

    def fetch_mime(
        self, remote_id: str, *, folder_remote_id: str | None = None
    ) -> bytes:
        if self.transport is None:
            raise GraphNotConfiguredError("Graph $value MIME not wired yet")
        data = self._call("GET", f"/me/messages/{remote_id}/$value", {})
        if isinstance(data, (bytes, bytearray)):
            return bytes(data)
        if isinstance(data, dict):
            raw = data.get("raw_bytes")
            if isinstance(raw, (bytes, bytearray)):
                return bytes(raw)
            raw_s = data.get("raw")
            if isinstance(raw_s, (bytes, bytearray)):
                return bytes(raw_s)
            if isinstance(raw_s, str) and raw_s:
                return raw_s.encode("utf-8", errors="surrogateescape")
        raise RuntimeError("Graph $value response missing MIME bytes")

    def delta_changes(self, folder_remote_id: str, cursor: dict[str, Any]) -> DeltaPage:
        self._calls.append("delta_changes")
        if self.transport is None:
            raise GraphNotConfiguredError("Graph delta query not wired yet")
        link = (
            cursor.get("delta_link")
            or cursor.get("next_link")
            or f"/me/mailFolders/{folder_remote_id}/messages/delta"
        )
        data = self._call("GET", link, {})
        _assert_single_page_within_item_limit(data, "delta")
        return parse_graph_delta(data)

    def apply_remote_operations(
        self, operations: Sequence[Any]
    ) -> Sequence[tuple[Any, RemoteOperationResult]]:
        from mail_core.providers.remote_writeback import (
            OP_MARK_READ,
            OP_MOVE,
            OP_SET_FLAG,
            OP_TRASH,
            normalize_op_type,
            require_remote_id,
        )

        if self.transport is None:
            raise GraphNotConfiguredError("Graph patch/move not wired yet")
        if not operations:
            return []
        results: dict[Any, RemoteOperationResult] = {}
        subrequests: list[tuple[Any, dict[str, Any], str, Any]] = []
        for item in operations:
            op_id = item.op_id
            desired = dict(item.desired_state or {})
            op = normalize_op_type(item.op_type)
            try:
                remote_id = require_remote_id(desired)
            except ValueError as exc:
                results[op_id] = RemoteOperationResult(success=False, error=str(exc))
                continue
            msg_path = f"/me/messages/{remote_id}"
            if op == OP_MARK_READ:
                want = bool(desired.get("is_read", True))
                subrequests.append(
                    (
                        op_id,
                        {
                            "id": str(op_id),
                            "method": "PATCH",
                            "url": msg_path,
                            "headers": {"Content-Type": "application/json"},
                            "body": {"isRead": want},
                        },
                        op,
                        want,
                    )
                )
            elif op == OP_SET_FLAG:
                want = bool(desired.get("is_flagged", True))
                subrequests.append(
                    (
                        op_id,
                        {
                            "id": str(op_id),
                            "method": "PATCH",
                            "url": msg_path,
                            "headers": {"Content-Type": "application/json"},
                            "body": {
                                "flag": {
                                    "flagStatus": "flagged" if want else "notFlagged"
                                }
                            },
                        },
                        op,
                        want,
                    )
                )
            elif op == OP_MOVE:
                dest = str(
                    desired.get("dest_folder_remote_id")
                    or desired.get("to_folder")
                    or ""
                )
                if not dest:
                    results[op_id] = RemoteOperationResult(
                        success=False, error="missing dest_folder_remote_id"
                    )
                    continue
                subrequests.append(
                    (
                        op_id,
                        {
                            "id": str(op_id),
                            "method": "POST",
                            "url": f"{msg_path}/move",
                            "headers": {"Content-Type": "application/json"},
                            "body": {"destinationId": dest},
                        },
                        op,
                        (dest, remote_id),
                    )
                )
            elif op == OP_TRASH:
                trash = str(desired.get("trash_folder_remote_id") or "deleteditems")
                subrequests.append(
                    (
                        op_id,
                        {
                            "id": str(op_id),
                            "method": "POST",
                            "url": f"{msg_path}/move",
                            "headers": {"Content-Type": "application/json"},
                            "body": {"destinationId": trash},
                        },
                        op,
                        (trash, remote_id),
                    )
                )
            else:
                results[op_id] = RemoteOperationResult(
                    success=False, error=f"graph apply not implemented: {op}"
                )
        for i in range(0, len(subrequests), 20):
            chunk = subrequests[i : i + 20]
            try:
                batch_resp = self._call(
                    "POST", "/$batch", {"requests": [it[1] for it in chunk]}
                )
                resp_by_id: dict[Any, dict] = {}
                for r in (
                    batch_resp.get("responses", [])
                    if isinstance(batch_resp, dict)
                    else []
                ):
                    if "id" in r:
                        try:
                            resp_by_id[uuid.UUID(str(r["id"]))] = r
                        except ValueError:
                            resp_by_id[str(r["id"])] = r
                for op_id, _req, op, ctx in chunk:
                    r = resp_by_id.get(op_id) or resp_by_id.get(str(op_id))
                    if r is None:
                        results[op_id] = RemoteOperationResult(
                            success=False,
                            error="Graph subrequest response omitted by batch",
                        )
                        continue
                    status = int(r.get("status", 200))
                    body = r.get("body", {}) if isinstance(r.get("body"), dict) else {}
                    headers = (
                        r.get("headers", {})
                        if isinstance(r.get("headers"), dict)
                        else {}
                    )
                    if status in (200, 201, 204):
                        if op == OP_MARK_READ:
                            results[op_id] = RemoteOperationResult(
                                success=True,
                                remote_state={"is_read": body.get("isRead", ctx)},
                            )
                        elif op == OP_SET_FLAG:
                            results[op_id] = RemoteOperationResult(
                                success=True,
                                remote_state={
                                    "is_flagged": ctx,
                                    "flag": body.get("flag"),
                                },
                            )
                        elif op in (OP_MOVE, OP_TRASH):
                            dest_folder, rid = ctx
                            results[op_id] = RemoteOperationResult(
                                success=True,
                                remote_state={
                                    "folder_remote_id": body.get("parentFolderId")
                                    or dest_folder,
                                    "id": body.get("id") or rid,
                                },
                            )
                    elif status == 429:
                        try:
                            ra_val = float(
                                headers.get("Retry-After")
                                or headers.get("retry-after")
                                or "10"
                            )
                        except (ValueError, TypeError):
                            ra_val = 10.0
                        results[op_id] = RemoteOperationResult(
                            success=False,
                            error=f"Rate limited (status 429, retry-after={ra_val})",
                            remote_state={"retry_after": ra_val},
                        )
                    elif status == 404 and op == OP_TRASH:
                        _, rid = ctx
                        try:
                            self._call("DELETE", f"/me/messages/{rid}", {})
                        except ProviderHttpError as del_exc:
                            if del_exc.status != 404:
                                raise
                        results[op_id] = RemoteOperationResult(
                            success=True, remote_state={"deleted": True}
                        )
                    else:
                        results[op_id] = RemoteOperationResult(
                            success=False, error=_subrequest_error_message(body, status)
                        )
            except Exception as exc:
                if isinstance(
                    exc,
                    (
                        RateLimitedError,
                        ProviderHttpError,
                        TimeoutError,
                        ConnectionError,
                        OSError,
                    ),
                ) or is_capacity_error(exc):
                    raise
                from mail_core.mail.domain.failures import StructuredFailure

                failure = StructuredFailure.from_exception(exc)
                for op_id, _, _, _ in chunk:
                    results.setdefault(
                        op_id,
                        RemoteOperationResult(
                            success=False, error=failure.format(), failure=failure
                        ),
                    )
        return [
            (
                op.op_id,
                results.get(
                    op.op_id,
                    RemoteOperationResult(success=False, error="operation unhandled"),
                ),
            )
            for op in operations
        ]

    def apply_remote_operation(
        self, op_type: str, desired_state: dict[str, Any]
    ) -> RemoteOperationResult:
        from mail_core.providers.base import RemoteOperationItem

        dummy_id = uuid.uuid4()
        return dict(
            self.apply_remote_operations(
                [
                    RemoteOperationItem(
                        op_id=dummy_id, op_type=op_type, desired_state=desired_state
                    )
                ]
            )
        )[dummy_id]

    def reconcile(
        self, folder_remote_id: str, local_remote_ids: Sequence[str]
    ) -> Sequence[ReconcileAction]:
        if self.transport is None:
            raise GraphNotConfiguredError("Graph reconcile not wired yet")
        remote_ids: set[str] = set()
        next_url: str | None = f"/me/mailFolders/{folder_remote_id}/messages"
        params: dict[str, Any] | None = {"$select": "id"}
        page_count = item_count = 0
        visited_urls: set[str] = set()
        while next_url:
            if next_url in visited_urls:
                raise GraphPaginationError(
                    "Graph reconcile pagination returned a repeated nextLink"
                )
            if page_count >= MAX_GRAPH_PAGES_PER_CALL:
                raise GraphPaginationError(
                    "Graph reconcile pagination exceeded the page limit"
                )
            visited_urls.add(next_url)
            data = self._call("GET", next_url, params)
            page_count += 1
            params = None
            page_items = data.get("value") or []
            item_count += len(page_items)
            if item_count > MAX_GRAPH_ITEMS_PER_CALL:
                raise GraphPaginationError(
                    "Graph reconcile pagination exceeded the item limit"
                )
            remote_ids.update(
                (str(item["id"]) for item in page_items if item.get("id"))
            )
            next_url = data.get("@odata.nextLink") or data.get("next_link")
        return [
            ReconcileAction(kind="delete", remote_id=rid)
            for rid in sorted(set(local_remote_ids) - remote_ids)
        ]

    def probe_folder_status(self, folder_remote_id: str) -> FolderStatus | None:
        self._calls.append("probe_folder_status")
        data = self._call("GET", f"/me/mailFolders/{folder_remote_id}", {})
        if not isinstance(data, dict):
            return None

        def _count(key: str) -> int | None:
            val = data.get(key)
            return val if isinstance(val, int) and (not isinstance(val, bool)) else None

        return FolderStatus(
            messages=_count("totalItemCount"),
            uidnext=None,
            unseen=_count("unreadItemCount"),
            highestmodseq=None,
        )

    def open_idle_session(self, folder_remote_id: str) -> Any:
        raise IdleNotSupportedError("graph provider does not support IMAP IDLE")

    def rate_limit_hint(self) -> RateLimitHint:
        return RateLimitHint(max_requests_per_minute=60, reason="graph default hint")
