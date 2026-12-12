"""
Prints a fresh Web Push VAPID keypair as ready-to-paste .env lines.

Both halves are printed on one line each (base64url) — the private key in
the exact form pywebpush's webpush(vapid_private_key=...) accepts as a
string (it calls Vapid.from_string on it), so no multi-line PEM file is
needed in .env.

Run ONCE per deployment and keep the result. Generating a new pair later
breaks every phone's existing push subscription (each was made against
the old public key) — everyone would have to turn notifications on again.

Usage (from backend/):
    python -m scripts.generate_vapid_keys
"""
from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid02, b64urlencode


def main() -> None:
    vapid = Vapid02()
    vapid.generate_keys()
    private_key = b64urlencode(vapid.private_key.private_numbers().private_value.to_bytes(32, "big"))
    public_key = b64urlencode(
        vapid.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    )
    print("# backend .env (or .env.prod) — keep the PRIVATE key secret:")
    print(f"WEB_PUSH_VAPID_PUBLIC_KEY={public_key}")
    print(f"WEB_PUSH_VAPID_PRIVATE_KEY={private_key}")
    print()
    print("# frontend .env (the same public key, used at build time):")
    print(f"VITE_WEB_PUSH_VAPID_PUBLIC_KEY={public_key}")


if __name__ == "__main__":
    main()
