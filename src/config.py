"""Apple Music credential loading.

Three values are needed, all from the Apple Developer portal. See README for
where each one lives.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = REPO_ROOT / ".env"
CACHE_DIR = REPO_ROOT / ".cache"


class ConfigError(RuntimeError):
    """Raised with actionable guidance when credentials are missing or unusable."""


def load_env_file(path: Path = ENV_FILE) -> None:
    """Minimal .env loader. Real environment variables always win."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip("\"'")
        os.environ.setdefault(key, value)


@dataclass(frozen=True)
class AppleCredentials:
    team_id: str
    key_id: str
    private_key_path: Path

    @property
    def private_key(self) -> bytes:
        return self.private_key_path.read_bytes()


_SETUP_HINT = """
Set these in {env_file} (see .env.example):

  APPLE_TEAM_ID           Apple Developer portal -> Membership details -> Team ID
                          (10 chars, e.g. A1B2C3D4E5)
  APPLE_KEY_ID            Certificates, IDs & Profiles -> Keys -> your MusicKit key
                          (10 chars, shown next to the key name)
  APPLE_PRIVATE_KEY_PATH  Path to the AuthKey_<KEY_ID>.p8 you downloaded when
                          creating that key. Apple lets you download it ONCE.

The key must have the MusicKit service enabled, and a Media ID must exist under
Identifiers -> Media IDs.
""".strip()


def load_credentials() -> AppleCredentials:
    load_env_file()

    team_id = os.environ.get("APPLE_TEAM_ID", "").strip()
    key_id = os.environ.get("APPLE_KEY_ID", "").strip()
    key_path_raw = os.environ.get("APPLE_PRIVATE_KEY_PATH", "").strip()

    missing = [
        name
        for name, value in (
            ("APPLE_TEAM_ID", team_id),
            ("APPLE_KEY_ID", key_id),
            ("APPLE_PRIVATE_KEY_PATH", key_path_raw),
        )
        if not value
    ]
    if missing:
        raise ConfigError(
            f"Missing credential(s): {', '.join(missing)}\n\n"
            + _SETUP_HINT.format(env_file=ENV_FILE)
        )

    key_path = Path(key_path_raw).expanduser()
    if not key_path.is_absolute():
        key_path = (REPO_ROOT / key_path).resolve()

    if not key_path.exists():
        raise ConfigError(
            f"Private key not found: {key_path}\n"
            "This is the AuthKey_<KEY_ID>.p8 file downloaded when you created the\n"
            "MusicKit key. Apple only allows one download — if it's lost, revoke the\n"
            "key and create a new one."
        )

    head = key_path.read_bytes()[:64]
    if b"BEGIN PRIVATE KEY" not in head:
        raise ConfigError(
            f"{key_path} does not look like a .p8 private key.\n"
            "Expected a PEM file starting with '-----BEGIN PRIVATE KEY-----'."
        )

    return AppleCredentials(team_id=team_id, key_id=key_id, private_key_path=key_path)
