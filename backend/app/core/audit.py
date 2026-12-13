"""Audit trail writer (user-requested; see app/models/audit.py).

One ASGI middleware records, for every /api request:
  * SUCCESS — a write on one of the routes in SPECS below finished (< 400);
  * DENIED  — any request refused with 403 (no permission), or an audited
              route refused with 429 (too many attempts);
  * FAILED  — a wrong/expired OTP on login.

Why a middleware instead of a call in every endpoint: one list here covers
all the sensitive routes, a new route only needs one line, and nothing in
the business code can forget to log. The row is written after the
response has gone out, in its own session, so it never slows or breaks the
action itself; if writing the row fails, that is logged and the action
still stands.

Privacy: request fields are copied only if they're in SAFE_FIELDS (ids,
amounts, decisions, reasons, setting values) — never names, mobiles,
OTPs, tokens or files. A mobile, where one matters (failed login), is
masked to its last 4 digits.

Denied/too-many rows are de-duplicated per person (or IP), route and
status for a minute, so someone hammering a refused endpoint can't flood
the table.
"""
from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import select

from app.core.db import AsyncSessionLocal
from app.core.redis_client import get_redis
from app.models.audit import AuditLog

logger = logging.getLogger("app.audit")

API = "/api/v1"
_WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_MAX_CAPTURE = 64 * 1024
_DENIED_DEDUPE_SECONDS = 60

SAFE_FIELDS = {
    "approve", "decision", "reason", "rejection_reason", "status", "active_role", "role",
    "entry_type", "heading_id", "amount", "new_amount", "entry_date", "description", "title",
    "location_ids", "location_id", "resident_id", "user_id", "user_ids", "expense_bill_id",
    "manager_login_approval", "occupied_amount", "vacant_amount", "billing_month", "due_date",
    "penalty_enabled", "penalty_per_day", "payment_method", "name", "is_active", "scope_type",
    "location_type", "row_names", "houses_per_row", "property_id", "relationship_type",
    "maintenance_due_id", "code", "request_id", "is_vacant", "floor_number", "structure_type",
}


@dataclass(frozen=True)
class Spec:
    action: str
    summary: str
    target_type: str | None = None
    # ("path", name) | ("body", name) | ("response", name)
    target: tuple[str, str] | None = None
    log_success: bool = True
    login: bool = False  # success = a login token was issued; actor read from it
    log_failed_otp: bool = False


def _s(method: str, path: str, *args, **kwargs) -> tuple[tuple[str, str], Spec]:
    return (method, API + path), Spec(*args, **kwargs)


SPECS: dict[tuple[str, str], Spec] = dict([
    # --- Login / logout ----------------------------------------------------
    _s("POST", "/auth/otp/request", "auth.otp_request", "Asked for a login OTP", log_success=False),
    _s("POST", "/auth/otp/verify", "auth.login", "Logged in", login=True, log_failed_otp=True),
    _s("POST", "/auth/select-account", "auth.login", "Logged in", login=True),
    _s("POST", "/auth/login-requests/status", "auth.login", "Logged in after phone approval", login=True),
    _s("POST", "/auth/switch-account", "auth.switch_account", "Switched to another society account", login=True),
    _s("POST", "/auth/switch-role", "auth.switch_role", "Switched role", login=True),
    _s("POST", "/auth/logout", "auth.logout", "Logged out"),
    _s("POST", "/auth/logout-all", "auth.logout_all", "Logged out on all devices"),
    # --- Sub-admin permissions ---------------------------------------------
    _s("POST", "/subadmins/promote", "subadmin.promote", "Made a resident Sub-admin", "user", ("body", "resident_id")),
    _s("DELETE", "/subadmins/{sub_admin_id}", "subadmin.demote", "Removed a Sub-admin", "user", ("path", "sub_admin_id")),
    _s("POST", "/subadmins/{sub_admin_id}/scopes", "subadmin.scope_add", "Gave a Sub-admin more Wings/Rows", "user", ("path", "sub_admin_id")),
    _s("DELETE", "/subadmins/scopes/{scope_id}", "subadmin.scope_remove", "Took a Wing/Row away from a Sub-admin", "scope", ("path", "scope_id")),
    _s("POST", "/subadmins/resignation", "subadmin.resign_request", "Asked to resign as Sub-admin"),
    _s("POST", "/subadmins/resignations/{request_id}/decision", "subadmin.resign_decision", "Decided a Sub-admin resignation", "request", ("path", "request_id")),
    # --- Staff and Manager phones ------------------------------------------
    _s("POST", "/staff", "staff.add", "Added a staff member", "user", ("response", "id")),
    _s("DELETE", "/staff/{user_id}", "staff.remove", "Removed a staff member", "user", ("path", "user_id")),
    _s("POST", "/staff/login-requests/{request_id}/decision", "staff.phone_decision", "Allowed or denied a Manager's phone", "login_request", ("path", "request_id")),
    _s("POST", "/staff/{user_id}/sign-out-everywhere", "staff.sign_out_everywhere", "Signed a Manager out on every phone", "user", ("path", "user_id")),
    _s("PUT", "/staff/login-settings", "staff.login_settings", "Changed the Manager login approval setting"),
    # --- Accounts ------------------------------------------------------------
    _s("POST", "/account-entries", "accounts.entry_add", "Added a ledger entry", "account_entry", ("response", "id")),
    _s("PATCH", "/account-entries/{entry_id}", "accounts.entry_edit", "Edited a ledger entry", "account_entry", ("path", "entry_id")),
    _s("POST", "/account-entries/headings", "accounts.heading_add", "Added a ledger heading", "heading", ("response", "id")),
    _s("PATCH", "/account-entries/headings/{heading_id}", "accounts.heading_edit", "Edited a ledger heading", "heading", ("path", "heading_id")),
    _s("POST", "/account-entries/settle-expense-bill", "accounts.settle_bill", "Paid (settled) an expense bill", "expense_bill", ("body", "expense_bill_id")),
    # --- Expense bills -------------------------------------------------------
    _s("POST", "/expense-bills", "expense.create", "Raised an expense bill", "expense_bill", ("response", "id")),
    _s("POST", "/expense-bills/draft", "expense.draft", "Drafted an expense bill", "expense_bill", ("response", "id")),
    _s("POST", "/expense-bills/{bill_id}/finalize", "expense.finalize", "Sent an expense bill for approval", "expense_bill", ("path", "bill_id")),
    _s("POST", "/expense-bills/{bill_id}/decision", "expense.decision", "Approved or rejected an expense bill", "expense_bill", ("path", "bill_id")),
    # --- Maintenance payments (they also have their own PaymentAuditLog) ----
    _s("POST", "/payments/maintenance-dues/generate", "payments.generate_bills", "Generated monthly maintenance bills"),
    _s("POST", "/payments/{payment_id}/approve", "payments.approve", "Approved a payment", "payment", ("path", "payment_id")),
    _s("POST", "/payments/{payment_id}/reject", "payments.reject", "Rejected a payment", "payment", ("path", "payment_id")),
    _s("POST", "/payments/{payment_id}/correct", "payments.correct", "Corrected a payment amount", "payment", ("path", "payment_id")),
    _s("POST", "/payments/maintenance-dues/{due_id}/mark-paid-manually", "payments.mark_paid", "Marked a bill paid by hand", "due", ("path", "due_id")),
    _s("POST", "/payments/maintenance-dues/{due_id}/waive-penalty", "payments.waive_penalty", "Waived a late-payment penalty", "due", ("path", "due_id")),
    _s("POST", "/wallet-redemptions", "wallet.redeem_code", "Created a wallet redemption code", "redemption", ("response", "id")),
    _s("POST", "/wallet-redemptions/verify", "wallet.redeem", "Store redeemed a wallet code"),
    # --- Residents and Admins --------------------------------------------------
    _s("POST", "/residents/{resident_id}/approval", "residents.approval", "Approved or rejected a resident", "user", ("path", "resident_id")),
    _s("POST", "/residents/property-link-requests/{request_id}/decision", "residents.link_decision", "Decided a house link request", "request", ("path", "request_id")),
    _s("POST", "/residents/property-links", "residents.link_add", "Linked a resident to a house", "property", ("body", "property_id")),
    _s("DELETE", "/residents/property-links/{link_id}", "residents.link_remove", "Unlinked a resident from a house", "property_link", ("path", "link_id")),
    _s("POST", "/admins/{admin_id}/approval", "admins.approval", "Approved or rejected a society Admin", "user", ("path", "admin_id")),
    _s("POST", "/admin-change-requests", "admins.change_request", "Asked to change the society Admin", "request", ("response", "id")),
    _s("POST", "/admin-change-requests/resign", "admins.resign", "Admin asked to resign"),
    _s("POST", "/admin-change-requests/{request_id}/decision", "admins.change_decision", "Decided an Admin change request", "request", ("path", "request_id")),
    _s("DELETE", "/users/me", "users.delete_account", "Asked to delete own account"),
    # --- Society structure (Platform Owner / Admin) ----------------------------
    _s("POST", "/societies", "society.create", "Created a society", "society", ("response", "id")),
    _s("PATCH", "/societies/{society_id}", "society.profile_edit", "Edited the society profile", "society", ("path", "society_id")),
    _s("PATCH", "/societies/{society_id}/status", "society.status", "Changed the society status", "society", ("path", "society_id")),
    _s("POST", "/societies/{society_id}/approve", "society.approve", "Approved a society", "society", ("path", "society_id")),
    _s("POST", "/societies/{society_id}/structure/bungalows", "society.structure", "Generated Rows and houses", "society", ("path", "society_id")),
    _s("POST", "/societies/{society_id}/structure/flats", "society.structure", "Generated Wings and flats", "society", ("path", "society_id")),
    _s("POST", "/societies/{society_id}/locations", "society.location_add", "Added a Wing/Row", "location", ("response", "id")),
    _s("PATCH", "/societies/{society_id}/locations/{location_id}", "society.location_edit", "Edited a Wing/Row", "location", ("path", "location_id")),
    _s("DELETE", "/societies/{society_id}/locations/{location_id}", "society.location_delete", "Deleted a Wing/Row", "location", ("path", "location_id")),
    _s("POST", "/societies/{society_id}/properties", "society.house_add", "Added a house/flat", "property", ("response", "id")),
    _s("PATCH", "/societies/{society_id}/properties/{property_id}", "society.house_edit", "Edited a house/flat", "property", ("path", "property_id")),
    _s("DELETE", "/societies/{society_id}/properties/{property_id}", "society.house_delete", "Deleted a house/flat", "property", ("path", "property_id")),
    _s("POST", "/societies/{society_id}/properties/{property_id}/merge", "society.house_merge", "Merged houses", "property", ("path", "property_id")),
    _s("DELETE", "/societies/{society_id}/properties/{property_id}/merge", "society.house_unmerge", "Un-merged houses", "property", ("path", "property_id")),
    _s("PATCH", "/properties/{property_id}/status", "society.house_status", "Changed a house's status", "property", ("path", "property_id")),
    _s("POST", "/properties/delete-requests/{request_id}/decision", "society.house_delete_decision", "Decided a house delete request", "request", ("path", "request_id")),
    _s("POST", "/properties/delete-requests/{request_id}/decision/mine", "society.house_delete_decision", "Decided a house delete request", "request", ("path", "request_id")),
])


def _plain_request(method: str, path_template: str) -> str:
    """'GET /api/v1/staff/{user_id}/devices' -> 'open staff devices' —
    readable for a person scanning the log."""
    words = [part.replace("-", " ") for part in path_template.removeprefix(API).split("/") if part and not part.startswith("{")]
    verb = {"GET": "open", "POST": "do", "PUT": "change", "PATCH": "change", "DELETE": "delete"}.get(method, method.lower())
    return f"{verb} {' '.join(words) or 'this page'}"


def mask_mobile(value: object) -> str | None:
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    return f"******{digits[-4:]}" if len(digits) >= 4 else None


def _safe(value: object) -> object:
    if isinstance(value, str):
        return value[:300]
    if isinstance(value, list):
        return [_safe(v) for v in value[:50]]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return str(value)[:300]


def _json(chunks: list[bytes]) -> dict | None:
    try:
        data = json.loads(b"".join(chunks) or b"null")
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _access_token(body: dict | None) -> str | None:
    if not body:
        return None
    if isinstance(body.get("access_token"), str):
        return body["access_token"]
    tokens = body.get("tokens")
    if isinstance(tokens, dict) and isinstance(tokens.get("access_token"), str):
        return tokens["access_token"]
    return None


def _uuid(value: object) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError):
        return None


async def _first_time_in_a_minute(key: str) -> bool:
    try:
        return bool(await get_redis().set(f"audit:dedupe:{key}", "1", nx=True, ex=_DENIED_DEDUPE_SECONDS))
    except Exception:  # noqa: BLE001 — Redis down: better a duplicate row than a lost one
        return True


async def _society_for_mobile(db, mobile: str) -> uuid.UUID | None:
    from app.models.identity import User

    societies = set((await db.execute(select(User.society_id).where(User.mobile == mobile))).scalars().all())
    societies.discard(None)
    return societies.pop() if len(societies) == 1 else None


async def _write(scope: dict, status: int, request_chunks: list[bytes], response_chunks: list[bytes]) -> None:
    route = scope.get("route")
    path_template = getattr(route, "path", None) or scope["path"]
    # This FastAPI mounts included routers, so a route's own path lacks the
    # "/api/v1" it was included under.
    if not path_template.startswith("/api/"):
        path_template = API + path_template
    method = scope["method"]
    spec = SPECS.get((method, path_template))
    actor = (scope.get("state") or {}).get("audit_actor")

    if status == 403:
        outcome = "DENIED"
    elif spec is None:
        return
    elif status < 400 and spec.log_success:
        outcome = "SUCCESS"
    elif status == 401 and spec.log_failed_otp:
        outcome = "FAILED"
    elif status == 429:
        outcome = "DENIED"
    else:
        return

    client = scope.get("client")
    ip = client[0] if client else None
    request = _json(request_chunks) or {}
    response = _json(response_chunks)
    path_params = {k: str(v) for k, v in (scope.get("path_params") or {}).items()}

    actor_id = getattr(actor, "user_id", None)
    actor_role = getattr(getattr(actor, "active_role", None), "value", None)
    society_id = _uuid(path_params.get("society_id")) or getattr(actor, "society_id", None)

    if outcome == "SUCCESS" and spec.login:
        token = _access_token(response)
        if token is None:
            return  # e.g. "pick an account" or "waiting for phone approval" — not a login yet
        from app.core.security import decode_token

        claims = decode_token(token)
        actor_id, actor_role = _uuid(claims.get("sub")), claims.get("active_role")
        society_id = _uuid(claims.get("society_id"))

    if outcome == "DENIED":
        who = str(actor_id) if actor_id else (ip or "unknown")
        if not await _first_time_in_a_minute(f"{who}:{method}:{path_template}:{status}"):
            return

    details: dict = {k: v for k, v in path_params.items()}
    details.update({k: _safe(v) for k, v in request.items() if k in SAFE_FIELDS})
    if outcome != "SUCCESS" and response and isinstance(response.get("detail"), str):
        details["refused_because"] = response["detail"][:300]
    if outcome == "FAILED" and "mobile" in request:
        details["mobile"] = mask_mobile(request["mobile"])

    target_id = None
    if spec and spec.target:
        where, name = spec.target
        source = {"path": path_params, "body": request, "response": response or {}}[where]
        if source.get(name) is not None:
            target_id = str(source[name])[:64]
        if spec.action == "society.create" and target_id:
            society_id = _uuid(target_id)

    if outcome == "SUCCESS":
        summary = spec.summary
        if spec.action == "staff.phone_decision" and "approve" in request:
            summary = "Allowed a Manager's phone" if request["approve"] else "Denied a Manager's phone"
    elif outcome == "FAILED":
        summary = "Login failed: wrong or expired OTP"
    elif status == 429:
        summary = f"Blocked (too many attempts): {spec.summary}"
    elif spec:
        summary = f"Blocked (no permission): {spec.summary}"
    else:
        summary = f"Blocked (no permission): tried to {_plain_request(method, path_template)}"

    async with AsyncSessionLocal() as db:
        if society_id is None and outcome == "FAILED" and request.get("mobile"):
            society_id = await _society_for_mobile(db, str(request["mobile"]))
        db.add(
            AuditLog(
                society_id=society_id, actor_user_id=actor_id, actor_role=actor_role,
                action=spec.action if spec else "access.denied", outcome=outcome, summary=summary,
                target_type=spec.target_type if spec else None, target_id=target_id,
                details=details or None, method=method, path=path_template[:255], status_code=status, ip=ip,
            )
        )
        await db.commit()


class AuditMiddleware:
    """Pure ASGI (not BaseHTTPMiddleware) so it can copy the request body
    as the endpoint reads it, without consuming it."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers") or [])
        capture_request = scope["method"] in _WRITE_METHODS and b"json" in headers.get(b"content-type", b"")
        request_chunks: list[bytes] = []
        response_chunks: list[bytes] = []
        seen = {"status": 0, "request_bytes": 0, "response_bytes": 0}

        async def receive_and_copy():
            message = await receive()
            if capture_request and message["type"] == "http.request" and seen["request_bytes"] < _MAX_CAPTURE:
                body = message.get("body", b"")
                request_chunks.append(body)
                seen["request_bytes"] += len(body)
            return message

        async def send_and_copy(message):
            if message["type"] == "http.response.start":
                seen["status"] = message["status"]
            elif (
                message["type"] == "http.response.body"
                and (scope["method"] in _WRITE_METHODS or seen["status"] >= 400)
                and seen["response_bytes"] < _MAX_CAPTURE
            ):
                body = message.get("body", b"")
                response_chunks.append(body)
                seen["response_bytes"] += len(body)
            await send(message)

        await self.app(scope, receive_and_copy, send_and_copy)
        try:
            await _write(scope, seen["status"], request_chunks, response_chunks)
        except Exception:  # never let the audit trail break a request that already succeeded
            logger.exception("could not write audit log for %s %s", scope["method"], scope["path"])
