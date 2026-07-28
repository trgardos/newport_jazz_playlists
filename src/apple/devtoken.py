"""Mint Apple Music developer tokens.

A developer token is an ES256-signed JWT proving the request comes from our
team. It authorizes all *catalog* reads (search, top-songs) with no user
involvement — the browser dance is only needed later, for writing a playlist
into someone's library.
"""

from __future__ import annotations

import datetime as dt

import jwt

from config import CACHE_DIR, AppleCredentials, ConfigError

# Apple caps developer token lifetime at 15777000s (~6 months); staying just
# under avoids an off-by-a-second rejection at the boundary.
MAX_LIFETIME = dt.timedelta(seconds=15_777_000)
DEFAULT_LIFETIME = dt.timedelta(days=150)

# Refresh early rather than discover expiry mid-run.
REFRESH_MARGIN = dt.timedelta(days=1)

TOKEN_CACHE = CACHE_DIR / "developer_token.jwt"


def mint(creds: AppleCredentials, lifetime: dt.timedelta = DEFAULT_LIFETIME) -> str:
    if lifetime > MAX_LIFETIME:
        raise ValueError(f"lifetime exceeds Apple's maximum of {MAX_LIFETIME}")

    now = dt.datetime.now(dt.timezone.utc)
    try:
        return jwt.encode(
            {
                "iss": creds.team_id,
                "iat": int(now.timestamp()),
                "exp": int((now + lifetime).timestamp()),
            },
            creds.private_key.decode("utf-8"),
            algorithm="ES256",
            headers={"kid": creds.key_id},
        )
    except Exception as e:  # noqa: BLE001 - re-raised with actionable context
        raise ConfigError(
            f"Could not sign the developer token: {e}\n"
            "Most often this means the .p8 is not the EC key Apple issued for MusicKit,\n"
            "or it was corrupted (e.g. opened and re-saved by a text editor)."
        ) from e


def seconds_remaining(token: str) -> float:
    """Time until expiry, without verifying the signature (we just signed it)."""
    claims = jwt.decode(token, options={"verify_signature": False})
    expiry = dt.datetime.fromtimestamp(claims["exp"], dt.timezone.utc)
    return (expiry - dt.datetime.now(dt.timezone.utc)).total_seconds()


def load_or_mint(creds: AppleCredentials, cache_path=TOKEN_CACHE) -> str:
    """Reuse the cached token until it nears expiry. Tokens are long-lived."""
    if cache_path.exists():
        try:
            cached = cache_path.read_text(encoding="utf-8").strip()
            if seconds_remaining(cached) > REFRESH_MARGIN.total_seconds():
                return cached
        except (jwt.PyJWTError, KeyError, ValueError, OSError):
            pass  # unreadable or malformed cache -> just mint a fresh one

    token = mint(creds)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(token, encoding="utf-8")
    cache_path.chmod(0o600)
    return token
