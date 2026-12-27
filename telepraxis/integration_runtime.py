"""Provider-neutral runtime primitives for the Telepraxis integration boundary.

The application stays synthetic-only until a provider contract, credentials and
the required approvals are present.  These helpers implement the generic work
that is safe to complete ahead of that hand-off.  Secrets are accepted only in
server memory and are deliberately excluded from public status and repr output.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import math
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Mapping


class IntegrationRuntimeError(Exception):
    """Base error for a provider operation that has not been completed."""


class ConfigurationError(IntegrationRuntimeError):
    pass


class WebhookVerificationError(IntegrationRuntimeError):
    pass


class ProviderResponseError(IntegrationRuntimeError):
    def __init__(self, status: int, message: str, *, retryable: bool = False, retry_after: int | None = None):
        super().__init__(message)
        self.status = status
        self.retryable = retryable
        self.retry_after = retry_after


@dataclass(frozen=True)
class RetryPolicy:
    """Bounded retry policy for idempotent or explicitly keyed operations."""

    max_attempts: int = 5
    base_seconds: int = 2
    max_seconds: int = 300

    def delay(self, attempt: int, retry_after: int | None = None) -> int:
        if retry_after is not None:
            return max(0, min(int(retry_after), self.max_seconds))
        n = max(1, int(attempt))
        return min(self.max_seconds, self.base_seconds * (2 ** (n - 1)))


@dataclass(frozen=True)
class ProviderConfig:
    """Environment-scoped provider configuration.

    ``token`` and ``webhook_secret`` never appear in ``public_status`` or the
    dataclass representation.  The values are read from environment variables
    so a repository or browser bundle cannot contain credentials.
    """

    key: str
    environment: str
    base_url: str | None
    token: str | None = None
    webhook_secret: str | None = None
    tenant: str | None = None

    @classmethod
    def from_env(cls, key: str, env: Mapping[str, str] | None = None) -> "ProviderConfig":
        values = os.environ if env is None else env
        normalized = "".join(ch if ch.isalnum() else "_" for ch in key.upper())
        prefix = f"TP_PROVIDER_{normalized}_"
        environment = values.get("TP_ENV", "synthetic").strip().lower() or "synthetic"
        # Prefer dedicated sandbox/production namespaces. Never inherit a
        # different environment's token if a namespace is partially populated.
        scoped = f"TP_{environment.upper()}_PROVIDER_{normalized}_"
        if any(name.startswith(scoped) for name in values):
            prefix = scoped
        base_url = values.get(prefix + "BASE_URL", "").strip() or None
        token = values.get(prefix + "TOKEN", "").strip() or None
        secret = values.get(prefix + "WEBHOOK_SECRET", "").strip() or None
        tenant = values.get(prefix + "TENANT", "").strip() or None
        if environment not in {"synthetic", "sandbox", "production", "live"}:
            raise ConfigurationError("TP_ENV must be synthetic, sandbox, production or live")
        if base_url:
            try:
                parsed = urllib.parse.urlparse(base_url)
                port = parsed.port
            except ValueError as exc:
                raise ConfigurationError("Invalid provider origin") from exc
            if (
                parsed.scheme not in {"https", "http"}
                or not parsed.hostname
                or parsed.params or any(ch.isspace() for ch in base_url)
                or "\\" in base_url or ".." in parsed.path.split("/")
                or parsed.query
                or parsed.fragment
                or parsed.username
                or parsed.password
            ):
                raise ConfigurationError("Provider base URL must be an absolute HTTP(S) URL")
            if (environment != "synthetic" or token or secret) and parsed.scheme != "https":
                raise ConfigurationError("Provider credentials require HTTPS")
            if key.lower() == "meetone":
                if not tenant or not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", tenant):
                    raise ConfigurationError("MeetOne requires the tenant subdomain")
                if parsed.hostname != tenant + ".meetone.io" or port not in (443,None) or parsed.path not in ("","/"):
                    raise ConfigurationError("MeetOne tenant mismatch")
            if key.lower()=="fcm" and base_url.rstrip("/")!="https://fcm.googleapis.com":
                raise ConfigurationError("Unexpected FCM origin")
        if environment in {"production", "live"} and not tenant:
            raise ConfigurationError("Production providers require an explicit tenant")
        return cls(key, environment, base_url, token, secret, tenant)

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.token)

    @property
    def webhook_configured(self) -> bool:
        return bool(self.base_url and self.webhook_secret)

    def public_status(self) -> dict[str, Any]:
        """Return browser-safe configuration metadata without secret material."""

        return {
            "environment": self.environment,
            "configured": self.configured,
            "webhookConfigured": self.webhook_configured,
            "transport": "https-json" if self.base_url else "not configured",
            "tenantConfigured": bool(self.tenant),
        }

    def __repr__(self) -> str:  # pragma: no cover - defensive logging guard
        return (
            f"ProviderConfig(key={self.key!r}, environment={self.environment!r}, "
            f"base_url={self.base_url!r}, configured={self.configured!r}, "
            f"webhook_configured={self.webhook_configured!r})"
        )


def provider_public_status(key: str, env: Mapping[str, str] | None = None) -> dict[str, Any]:
    try:
        return ProviderConfig.from_env(key, env).public_status()
    except ConfigurationError:
        return dict(environment="invalid", configured=False, webhookConfigured=False,
                    transport="unavailable", tenantConfigured=False)


def idempotency_key(provider: str, operation: str, request_id: str) -> str:
    """Create a stable opaque key for a provider operation."""

    raw = "|".join((provider.strip().lower(), operation.strip(), request_id.strip())).encode()
    return hashlib.sha256(raw).hexdigest()


def validate_json_payload(payload: Any, *, required: tuple[str, ...] = (), max_bytes: int = 256_000) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise IntegrationRuntimeError("Provider payload must be an object")
    for field in required:
        if field not in payload:
            raise IntegrationRuntimeError(f"Provider payload is missing {field}")
    try:
        encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError, RecursionError) as exc:
        raise IntegrationRuntimeError("Invalid JSON value") from exc
    if len(encoded) > max_bytes:
        raise IntegrationRuntimeError("Provider payload exceeds the configured limit")
    return payload


def verify_webhook_signature(
    raw_body: bytes,
    timestamp: str,
    signature: str,
    secret: str,
    *,
    request_id: str | None = None,
    seen_request_ids: set[str] | None = None,
    now: int | None = None,
    tolerance_seconds: int = 300,
) -> bool:
    """Verify MeetOne-compatible ``X-Webhook-Signature-256`` headers.

    The exact raw body is signed as ``<timestamp>.<raw-body>``.  A request ID
    can be rejected once it has been consumed by a durable receipt store.
    """

    if (not isinstance(timestamp,str) or not re.fullmatch(r"[0-9]{1,12}",timestamp)
            or not isinstance(signature,str) or not signature.isascii() or not secret):
        raise WebhookVerificationError("Webhook signature fields are incomplete")
    try:
        sent_at = int(timestamp)
    except (TypeError, ValueError) as exc:
        raise WebhookVerificationError("Webhook timestamp is invalid") from exc
    current = int(time.time()) if now is None else int(now)
    if abs(current - sent_at) > tolerance_seconds:
        raise WebhookVerificationError("Webhook timestamp is outside the replay window")
    if request_id and seen_request_ids is not None and request_id in seen_request_ids:
        raise WebhookVerificationError("Webhook delivery was already processed")
    signed = timestamp.encode("utf-8") + b"." + raw_body
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise WebhookVerificationError("Webhook signature does not match")
    return True


def classify_http_failure(status: int, headers: Mapping[str, str] | None = None) -> ProviderResponseError:
    headers = {k.title():v for k,v in (headers or {}).items()}
    retry_after = None
    try:
        if headers.get("Retry-After"):
            retry_after = int(headers["Retry-After"])
    except (TypeError, ValueError):
        retry_after = None
    retryable = status == 429 or status >= 500
    return ProviderResponseError(status, f"Provider returned HTTP {status}", retryable=retryable, retry_after=retry_after)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


@dataclass(frozen=True)
class SandboxApproval:
    """Server-side scope supplied by a reviewed sandbox launcher, never by the UI."""
    provider: str
    tenant: str
    origin: str
    operations: frozenset[str]
    expires_at: int
    evidence: str

    def check(self, config, operation):
        if (os.getenv("TP_MODE") != "sandbox" or config.environment != "sandbox"
                or config.key != self.provider or not self.tenant or self.tenant != config.tenant
                or self.origin != config.base_url or not self.origin.startswith("https://")
                or not self.evidence.strip() or operation not in self.operations or time.time() >= self.expires_at):
            raise ConfigurationError("Sandbox operation is not approved")


class ProviderClient:
    """Small server-side JSON client with safe auth and bounded retries.

    The transport is injectable so contract tests never need provider access.
    Writes are retryable only when an idempotency key is supplied.
    """

    def __init__(
        self,
        config: ProviderConfig,
        *,
        timeout: float = 10.0,
        policy: RetryPolicy | None = None,
        approval: SandboxApproval | None = None,
        sleep: Callable[[float], None] = time.sleep,
        token_source: Callable[[], str] | None = None,
        transport: Callable[..., tuple[int, Mapping[str, str], bytes]] | None = None,
    ):
        self.approval = approval
        self.sleep = sleep
        self.token_source = token_source
        self.network = transport is None
        self.config = config
        self.timeout = timeout
        self.policy = policy or RetryPolicy()
        self.transport = self._urllib_transport if self.network else transport
        if not math.isfinite(timeout) or not 0 < timeout <= 60 or not 1 <= self.policy.max_attempts <= 10:
            raise ConfigurationError("Invalid request limits")

    def request(self, method: str, path: str, payload: dict[str, Any] | None = None, *, idempotency: str | None = None,
                operation: str = "", include_headers: bool = False, retry_write: bool = True) -> Any:
        if not self.config.base_url or not (self.config.token or self.token_source):
            raise ConfigurationError("Provider credentials are not configured")
        parsed = urllib.parse.urlparse(path)
        method=method.upper()
        if method not in {"GET","POST","PUT","PATCH","DELETE"}:
            raise IntegrationRuntimeError("Invalid method")
        if (parsed.scheme or parsed.netloc or not path.startswith("/") or path.startswith("//")
                or parsed.fragment or "\\" in path or ".." in urllib.parse.unquote(parsed.path).split("/")
                or any(c.isspace() for c in path)):

            raise IntegrationRuntimeError("Provider path must be relative")
        if method.upper() in {"POST", "PATCH"} and not idempotency:
            raise IntegrationRuntimeError("Writes require an idempotency key")
        if payload is not None: validate_json_payload(payload)
        if idempotency and not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", idempotency):
            raise IntegrationRuntimeError("Invalid request key")
        safe_retry = method=="GET" or (retry_write and (method in {"PUT","DELETE"} or bool(idempotency)))
        attempts = 0
        while True:
            attempts += 1
            if self.network:
                if not self.approval or not operation:
                    raise ConfigurationError("Provider transport is disabled")
                self.approval.check(self.config,operation)
            try:
                status, headers, body = self.transport(method.upper(), self.config.base_url.rstrip("/") + path, payload, idempotency, self.timeout)
            except (TimeoutError, urllib.error.URLError) as exc:
                if attempts < self.policy.max_attempts and method in {"GET","PUT","DELETE"} and safe_retry:
                    self.sleep(self.policy.delay(attempts))
                    continue
                raise ProviderResponseError(599, "Provider transport failed", retryable=True) from exc
            if status < 200 or status >= 300:
                failure = classify_http_failure(status, headers)
                can_retry = failure.retryable and attempts < self.policy.max_attempts and safe_retry
                if can_retry and (failure.retry_after or 0)<=self.policy.max_seconds:
                    self.sleep(self.policy.delay(attempts, failure.retry_after))
                    continue
                raise failure
            if len(body)>1_048_576:
                raise ProviderResponseError(status,"Response too large")
            try:
                result=json.loads(body.decode("utf-8"), parse_constant=reject_constant) if body else None
                if include_headers:
                    return result,{k.lower():v for k,v in headers.items() if k.lower() in {"link","etag","last-modified"}}
                return result
            except (ValueError,RecursionError) as exc:
                raise ProviderResponseError(status, "Provider returned invalid JSON") from exc

    def _urllib_transport(self, method: str, url: str, payload: dict[str, Any] | None, key: str | None, timeout: float):
        body = None if payload is None else json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        token=self.token_source() if self.token_source else self.config.token
        if not token or not token.isascii() or not token.isprintable() or " " in token:
            raise ConfigurationError("Invalid access token")
        headers = {"Accept": "application/fhir+json" if self.config.key=="fhir" else "application/json",
                   "Authorization": "Bearer " + token}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if key and self.config.key not in {"meetone","fcm"}:
            headers["Idempotency-Key"] = key
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.build_opener(_NoRedirect()).open(req, timeout=timeout) as response:
                return response.status, dict(response.headers.items()), response.read(1_048_577)
        except urllib.error.HTTPError as exc:
            with exc: return exc.code, dict(exc.headers.items()), b""


def reject_constant(_):
    raise ValueError("Invalid JSON constant")


def meetone_room_contract(room: Mapping[str, Any]) -> dict[str, Any]:
    """Validate the documented MeetOne room response without exposing tokens."""

    validate_json_payload(room, required=("public_id", "status"))
    if not isinstance(room.get("public_id"), str) or not room["public_id"]:
        raise IntegrationRuntimeError("MeetOne room public_id is required")
    if room.get("status") not in {"active", "started", "ended", "closed"}:
        raise IntegrationRuntimeError("MeetOne room status is unsupported")
    return {"public_id": room["public_id"], "status": room["status"]}
