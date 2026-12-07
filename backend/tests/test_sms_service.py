from types import SimpleNamespace

from app.services import sms_service


def _settings(**overrides):
    base = dict(
        twilio_account_sid=None,
        twilio_auth_token=None,
        twilio_from_number=None,
        twilio_phone_number=None,
        twilio_messaging_service_sid=None,
        sms_default_country_code="+91",
        otp_expiry_seconds=300,
        web_otp_domain=None,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def test_to_e164():
    assert sms_service._to_e164("9876543210", "+91") == "+919876543210"
    assert sms_service._to_e164("09876543210", "+91") == "+919876543210"
    assert sms_service._to_e164("+14155550100", "+91") == "+14155550100"


async def test_mock_fallback_when_unconfigured(monkeypatch):
    monkeypatch.setattr(sms_service, "get_settings", lambda: _settings())
    called = []
    monkeypatch.setattr(sms_service, "_send_via_twilio", lambda *a: called.append(a))

    await sms_service.send_otp_sms("9876543210", "123456")

    assert called == []


async def test_sends_via_twilio_when_configured(monkeypatch):
    monkeypatch.setattr(
        sms_service,
        "get_settings",
        lambda: _settings(
            twilio_account_sid="ACxxx", twilio_auth_token="tok", twilio_from_number="+10000000000"
        ),
    )
    called = []
    monkeypatch.setattr(sms_service, "_send_via_twilio", lambda to, body: called.append((to, body)))

    await sms_service.send_otp_sms("9876543210", "123456")

    assert len(called) == 1
    to, body = called[0]
    assert to == "+919876543210"
    assert "123456" in body


async def test_provider_failure_does_not_raise(monkeypatch):
    monkeypatch.setattr(
        sms_service,
        "get_settings",
        lambda: _settings(
            twilio_account_sid="ACxxx", twilio_auth_token="tok", twilio_messaging_service_sid="MGxxx"
        ),
    )

    def boom(to, body):
        raise RuntimeError("twilio down")

    monkeypatch.setattr(sms_service, "_send_via_twilio", boom)

    await sms_service.send_otp_sms("9876543210", "123456")


async def test_web_otp_binding_line_appended_when_domain_configured(monkeypatch):
    """User-requested: WebOTP API auto-fill/auto-submit needs the SMS body
    to end with exactly `@<domain> #<otp>` — confirm it's appended only
    when WEB_OTP_DOMAIN is actually set, and omitted otherwise (both
    already covered by the other tests in this file using the default
    web_otp_domain=None, but asserted explicitly here too)."""
    monkeypatch.setattr(
        sms_service,
        "get_settings",
        lambda: _settings(
            twilio_account_sid="ACxxx", twilio_auth_token="tok", twilio_from_number="+10000000000",
            web_otp_domain="app.example.com",
        ),
    )
    called = []
    monkeypatch.setattr(sms_service, "_send_via_twilio", lambda to, body: called.append(body))

    await sms_service.send_otp_sms("9876543210", "123456")

    body = called[0]
    assert body.splitlines()[-1] == "@app.example.com #123456"


async def test_web_otp_binding_line_omitted_when_domain_not_configured(monkeypatch):
    monkeypatch.setattr(
        sms_service,
        "get_settings",
        lambda: _settings(
            twilio_account_sid="ACxxx", twilio_auth_token="tok", twilio_from_number="+10000000000",
        ),
    )
    called = []
    monkeypatch.setattr(sms_service, "_send_via_twilio", lambda to, body: called.append(body))

    await sms_service.send_otp_sms("9876543210", "123456")

    assert "@" not in called[0]


async def test_phone_number_alias_is_accepted_as_sender(monkeypatch):
    monkeypatch.setattr(
        sms_service,
        "get_settings",
        lambda: _settings(
            twilio_account_sid="ACxxx", twilio_auth_token="tok", twilio_phone_number="+10000000000"
        ),
    )
    called = []
    monkeypatch.setattr(sms_service, "_send_via_twilio", lambda to, body: called.append(to))

    await sms_service.send_otp_sms("9876543210", "123456")

    assert called == ["+919876543210"]
