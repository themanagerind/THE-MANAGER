"""AWS / reverse-proxy readiness (user-requested AWS deployment).

1. Health checks pass whatever Host the load balancer sends (its probes
   use the container IP), while every other path keeps the Host check.
2. The proxy trust list entrypoint.sh hands uvicorn picks the real user's
   IP out of X-Forwarded-For behind nginx + an AWS load balancer, and a
   forged left-most address can't fool it.
"""
import re
from pathlib import Path

import httpx
import pytest
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.main import _TrustedHostExceptHealth

pytestmark = pytest.mark.asyncio


async def _echo_client(scope, receive, send):
    """Tiny ASGI app: replies with the client IP it was given."""
    host = (scope.get("client") or ("none", 0))[0]
    await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/plain")]})
    await send({"type": "http.response.body", "body": host.encode()})


def _default_forwarded_allow_ips() -> str:
    text = (Path(__file__).resolve().parent.parent / "entrypoint.sh").read_text()
    match = re.search(r'FORWARDED_ALLOW_IPS="\$\{FORWARDED_ALLOW_IPS:-([^}]*)\}"', text)
    assert match, "entrypoint.sh must set a default FORWARDED_ALLOW_IPS"
    return match.group(1)


async def test_health_paths_skip_the_host_check_other_paths_keep_it():
    app = _TrustedHostExceptHealth(_echo_client, allowed_hosts=["app.example.com"])
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://10.0.3.17:8000") as client:
        assert (await client.get("/health")).status_code == 200
        assert (await client.get("/health/ready")).status_code == 200
        assert (await client.get("/api/v1/auth/me")).status_code == 400  # forged/unknown Host still refused
    async with httpx.AsyncClient(transport=transport, base_url="https://app.example.com") as client:
        assert (await client.get("/api/v1/auth/me")).status_code == 200


async def test_default_never_trusts_everyone():
    assert "*" not in _default_forwarded_allow_ips().split(",")


@pytest.mark.parametrize(
    ("peer", "x_forwarded_for", "expected"),
    [
        # nginx (Docker network) <- AWS load balancer (VPC) <- real user
        ("172.18.0.5", "49.36.10.20, 10.0.1.25", "49.36.10.20"),
        # user tries to fake an address in front: still the real one
        ("172.18.0.5", "1.1.1.1, 49.36.10.20, 10.0.1.25", "49.36.10.20"),
        # straight to the backend from the internet: header ignored
        ("49.36.10.20", "8.8.8.8", "49.36.10.20"),
    ],
)
async def test_real_client_ip_behind_load_balancer(peer, x_forwarded_for, expected):
    app = ProxyHeadersMiddleware(_echo_client, trusted_hosts=_default_forwarded_allow_ips())
    transport = httpx.ASGITransport(app=app, client=(peer, 50000))
    async with httpx.AsyncClient(transport=transport, base_url="http://backend:8000") as client:
        resp = await client.get("/", headers={"X-Forwarded-For": x_forwarded_for})
    assert resp.text == expected
