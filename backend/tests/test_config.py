"""Settings validation — audit fix: ENVIRONMENT=production used to fail
OPEN in two ways (OTP echoed in every response if SHOW_OTP_ON_SCREEN was
left true or Twilio wasn't configured; CORS wide open if CORS_ORIGINS was
left unset) with no error, no warning — just a live account-takeover hole
the moment someone forgot one env var. Settings() now refuses to
construct at all with an insecure production config."""
import pytest

from app.core.config import Settings

# conftest.py's os.environ.setdefault already provides DATABASE_URL and
# JWT_SECRET_KEY process-wide — Settings() picks those up automatically,
# so tests only need to override the fields relevant to each case.
_FULL_TWILIO = {
    "twilio_account_sid": "AC-test",
    "twilio_auth_token": "test-token",
    "twilio_messaging_service_sid": "MG-test",
}


def test_development_default_is_unaffected():
    Settings()  # no kwargs — must not raise


def test_production_with_show_otp_on_screen_refuses_to_construct():
    with pytest.raises(ValueError, match="SHOW_OTP_ON_SCREEN"):
        Settings(environment="production", show_otp_on_screen=True, **_FULL_TWILIO, cors_origins=["https://app.example.com"])


def test_production_without_twilio_refuses_to_construct():
    with pytest.raises(ValueError, match="Twilio"):
        Settings(environment="production", cors_origins=["https://app.example.com"])


def test_production_with_only_account_sid_set_still_refuses():
    """Partial Twilio config (e.g. a typo'd env var name) must not pass —
    all three pieces (SID, token, and a sender) are required together."""
    with pytest.raises(ValueError, match="Twilio"):
        Settings(
            environment="production", twilio_account_sid="AC-test",
            cors_origins=["https://app.example.com"],
        )


def test_production_with_default_cors_wildcard_refuses_to_construct():
    with pytest.raises(ValueError, match="CORS_ORIGINS"):
        Settings(environment="production", **_FULL_TWILIO)


def test_production_with_everything_configured_is_allowed():
    Settings(environment="production", cors_origins=["https://app.example.com"], **_FULL_TWILIO)


def test_production_with_twilio_from_number_instead_of_messaging_service_is_allowed():
    Settings(
        environment="production", cors_origins=["https://app.example.com"],
        twilio_account_sid="AC-test", twilio_auth_token="test-token", twilio_from_number="+12025550123",
    )


def test_invalid_environment_value_is_rejected():
    with pytest.raises(ValueError):
        Settings(environment="prod")  # not one of the three exact literals
