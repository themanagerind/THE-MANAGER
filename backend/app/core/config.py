"""
Application configuration, loaded from environment variables.
Per Master Requirements Section 36: no production secrets in .env in real
deployment (use a secret manager) — .env is for local development only.
"""
from functools import lru_cache
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # App
    app_name: str = "Housing Society Management API"
    # Literal (audit fix): was a bare `str` defaulting to "development" — a
    # typo'd or simply omitted ENVIRONMENT var silently fell back to the
    # insecure development behavior (OTP echoed in every response) instead
    # of failing loudly. Pydantic now rejects anything but these three at
    # settings-load time, which happens at import of app.main — i.e. the
    # app refuses to even start with a bad value.
    environment: Literal["development", "staging", "production"] = "development"

    # CORS
    cors_origins: list[str] | str = ["*"]

    # Database
    database_url: str  # postgresql+asyncpg://user:pass@host:5432/dbname

    @field_validator("database_url", mode="before")
    @classmethod
    def assemble_db_connection(cls, v: str) -> str:
        if isinstance(v, str):
            if v.startswith("postgres://"):
                return v.replace("postgres://", "postgresql+asyncpg://", 1)
            elif v.startswith("postgresql://") and not v.startswith("postgresql+asyncpg://"):
                return v.replace("postgresql://", "postgresql+asyncpg://", 1)
        return v

    @field_validator("cors_origins", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: list[str] | str) -> list[str]:
        if isinstance(v, str):
            return [origin.strip() for origin in v.split(",") if origin.strip()]
        return v

    # Redis (cache, OTP, background jobs — Section 1)
    redis_url: str = "redis://localhost:6379/0"

    # Auth
    jwt_secret_key: str
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 30
    jwt_refresh_token_expire_days: int = 30

    # OTP
    otp_expiry_seconds: int = 300
    otp_length: int = 6

    # SMS (Twilio). Leave the account SID / auth token unset in local dev and
    # sms_service falls back to logging the OTP. Set twilio_messaging_service_sid
    # OR twilio_from_number (twilio_phone_number is an accepted alias); one is
    # enough, and the service SID wins if both are set.
    twilio_account_sid: str | None = None
    twilio_auth_token: str | None = None
    twilio_from_number: str | None = None  # E.164, e.g. +12025550123
    twilio_phone_number: str | None = None  # Alias for twilio_from_number
    twilio_messaging_service_sid: str | None = None
    sms_default_country_code: str = "+91"  # prefixed to bare 10-digit mobiles

    # Razorpay (real online maintenance-due payments) — optional, including
    # in production: a society can launch on Manual UPI/Cash alone and add
    # this later. Leave both unset and "Online" just isn't offered
    # (GET /payments/razorpay/status) — PaymentMethod.MOCK_ONLINE stays
    # available as a dev/test-only stand-in either way, but is blocked
    # outright once ENVIRONMENT=production regardless of these two (see
    # payment_service.submission). Get them from the Razorpay Dashboard ->
    # Settings -> API Keys.
    razorpay_key_id: str | None = None
    razorpay_key_secret: str | None = None

    # TEMPORARY, until Twilio SMS is fully active: when true, POST /auth/otp/
    # request echoes the OTP in the response (shown on the Login screen) even
    # outside development. Anyone who knows a mobile number can then log in as
    # that account — keep this false in real production and turn it off as
    # soon as SMS delivery works.
    show_otp_on_screen: bool = False

    # Push notifications (Section 1 / Section 30 — push_subscriptions).
    # web_push_vapid_claims_sub is the "mailto:" contact VAPID requires
    # in every push's JWT claims (push services use it to reach us if a
    # subscription is being abused) — not a secret, has a safe fallback.
    fcm_server_key: str | None = None
    web_push_vapid_public_key: str | None = None
    web_push_vapid_private_key: str | None = None
    web_push_vapid_claims_sub: str = "mailto:admin@example.com"

    # Shared secret for the (future, separately-built) Ecom store's
    # backend to call POST /wallet-redemptions/verify — a service-to-
    # service credential, never a Resident's own JWT, since the caller is
    # the store's server, not a logged-in person. None in local dev means
    # the endpoint is unreachable until an operator sets a real value.
    ecom_store_api_key: str | None = None

    # Payment proof uploads (Section 14.2/14.3) — local disk for now,
    # served back only via the authenticated GET /payments/{id}/proofs/
    # {proof_id}/file endpoint (no public StaticFiles mount — that was
    # removed as an audit fix, see upload_service.py); swap for object
    # storage (S3/GCS) in production without changing the upload_service
    # API.
    upload_dir: str = "uploads"

    @model_validator(mode="after")
    def _refuse_insecure_production_config(self) -> "Settings":
        """Audit fix: both of these previously failed OPEN in production —
        silently, with no error, no warning, just a live account-takeover
        hole the moment someone forgot one env var. Settings() is
        constructed at import of app.main (`settings = get_settings()`
        runs before the FastAPI app object is even created), so raising
        here means a misconfigured production deploy refuses to boot at
        all, instead of serving traffic insecurely."""
        if self.environment != "production":
            return self
        if self.show_otp_on_screen:
            raise ValueError(
                "SHOW_OTP_ON_SCREEN=true is not allowed when ENVIRONMENT=production — "
                "it echoes every requested OTP back in the API response (same as "
                "development mode), a full account-takeover hole for any mobile "
                "number. Set it to false before deploying."
            )
        has_sender = bool(
            self.twilio_messaging_service_sid or self.twilio_from_number or self.twilio_phone_number
        )
        if not (self.twilio_account_sid and self.twilio_auth_token and has_sender):
            raise ValueError(
                "ENVIRONMENT=production requires Twilio to be fully configured "
                "(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, and either "
                "TWILIO_MESSAGING_SERVICE_SID or TWILIO_FROM_NUMBER) — without it, "
                "sms_service.send_otp_sms silently falls back to logging every "
                "resident's real OTP in plaintext. Configure Twilio before deploying."
            )
        # Razorpay is deliberately NOT required to boot, unlike Twilio above —
        # a society can launch on Manual UPI/Cash alone (a fully working,
        # Admin-approved payment path) and add online payment later. What
        # IS still absolute: MOCK_ONLINE (payment_service.submission) is
        # blocked outright once ENVIRONMENT=production regardless of
        # whether Razorpay is configured, and "Online" simply isn't offered
        # (GET /payments/razorpay/status) until it is — never silently
        # auto-approved with no money collected either way.
        if self.cors_origins == ["*"]:
            raise ValueError(
                "CORS_ORIGINS defaults to '*' (every origin) and is still unset — "
                "set it to your real frontend origin(s) (comma-separated) before "
                "deploying with ENVIRONMENT=production."
            )
        if len(self.jwt_secret_key) < 32 or self.jwt_secret_key in (
            "change-this-to-any-long-random-string",  # .env.example's own placeholder
            "secret", "changeme", "change-me", "password", "jwt_secret_key",
        ):
            raise ValueError(
                "JWT_SECRET_KEY is missing, too short, or still the .env.example "
                "placeholder — every access/refresh token is forgeable with a "
                "known or guessable secret. Set it to a long, random string "
                "(e.g. `openssl rand -hex 32`) before deploying with "
                "ENVIRONMENT=production."
            )
        for name, url in (("DATABASE_URL", self.database_url), ("REDIS_URL", self.redis_url)):
            if "localhost" in url or "127.0.0.1" in url:
                raise ValueError(
                    f"{name} still points at localhost/127.0.0.1 with "
                    "ENVIRONMENT=production — this is almost always a forgotten "
                    "repoint to the real production host. Set it to your real "
                    "production host (in docker-compose.prod.yml, that's the "
                    "service name, e.g. `postgres`/`redis`, not localhost)."
                )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
