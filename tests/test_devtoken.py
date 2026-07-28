import datetime as dt
import sys
from pathlib import Path

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import config as config_mod  # noqa: E402
from apple.devtoken import (  # noqa: E402
    MAX_LIFETIME,
    load_or_mint,
    mint,
    seconds_remaining,
)
from config import AppleCredentials, ConfigError, load_credentials  # noqa: E402

TEAM_ID = "A1B2C3D4E5"
KEY_ID = "K1K2K3K4K5"


@pytest.fixture
def p8(tmp_path):
    """A real P-256 key in the same PKCS#8 PEM shape Apple issues."""
    key = ec.generate_private_key(ec.SECP256R1())
    path = tmp_path / f"AuthKey_{KEY_ID}.p8"
    path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    return path, key.public_key()


@pytest.fixture
def creds(p8):
    path, _ = p8
    return AppleCredentials(team_id=TEAM_ID, key_id=KEY_ID, private_key_path=path)


class TestMint:
    def test_signature_verifies_against_the_public_key(self, creds, p8):
        _, public_key = p8
        claims = jwt.decode(mint(creds), public_key, algorithms=["ES256"])
        assert claims["iss"] == TEAM_ID

    def test_algorithm_and_kid_header(self, creds):
        header = jwt.get_unverified_header(mint(creds))
        assert header["alg"] == "ES256"
        assert header["kid"] == KEY_ID

    def test_iat_and_exp_are_ordered_and_within_apple_limit(self, creds):
        claims = jwt.decode(mint(creds), options={"verify_signature": False})
        lifetime = claims["exp"] - claims["iat"]
        assert lifetime > 0
        assert lifetime <= MAX_LIFETIME.total_seconds()

    def test_rejects_lifetime_over_apple_maximum(self, creds):
        with pytest.raises(ValueError, match="maximum"):
            mint(creds, lifetime=MAX_LIFETIME + dt.timedelta(days=1))

    def test_garbage_key_raises_actionable_error(self, tmp_path):
        bad = tmp_path / "bad.p8"
        bad.write_bytes(b"-----BEGIN PRIVATE KEY-----\nnot-a-key\n")
        with pytest.raises(ConfigError, match="MusicKit"):
            mint(AppleCredentials(TEAM_ID, KEY_ID, bad))


class TestSecondsRemaining:
    def test_reports_positive_time_for_fresh_token(self, creds):
        assert seconds_remaining(mint(creds, dt.timedelta(days=10))) > 86400 * 9

    def test_reports_negative_for_expired_token(self, creds):
        assert seconds_remaining(mint(creds, dt.timedelta(seconds=-60))) < 0


class TestLoadOrMint:
    def test_writes_cache_and_reuses_it(self, creds, tmp_path):
        cache = tmp_path / "token.jwt"
        first = load_or_mint(creds, cache)
        assert cache.exists()
        assert load_or_mint(creds, cache) == first

    def test_cache_is_not_world_readable(self, creds, tmp_path):
        cache = tmp_path / "token.jwt"
        load_or_mint(creds, cache)
        assert cache.stat().st_mode & 0o077 == 0

    def test_remints_when_cache_is_corrupt(self, creds, tmp_path):
        cache = tmp_path / "token.jwt"
        cache.write_text("not-a-jwt")
        token = load_or_mint(creds, cache)
        assert jwt.get_unverified_header(token)["kid"] == KEY_ID

    def test_remints_when_cached_token_is_near_expiry(self, creds, tmp_path):
        cache = tmp_path / "token.jwt"
        stale = mint(creds, dt.timedelta(minutes=5))  # inside the refresh margin
        cache.write_text(stale)
        assert load_or_mint(creds, cache) != stale


class TestLoadCredentials:
    @pytest.fixture(autouse=True)
    def isolate_env(self, monkeypatch, tmp_path):
        # Don't let a developer's real .env leak into these assertions.
        monkeypatch.setattr(config_mod, "ENV_FILE", tmp_path / "absent.env")
        for var in ("APPLE_TEAM_ID", "APPLE_KEY_ID", "APPLE_PRIVATE_KEY_PATH"):
            monkeypatch.delenv(var, raising=False)

    def test_names_every_missing_variable(self):
        with pytest.raises(ConfigError) as e:
            load_credentials()
        for var in ("APPLE_TEAM_ID", "APPLE_KEY_ID", "APPLE_PRIVATE_KEY_PATH"):
            assert var in str(e.value)

    def test_reports_missing_key_file(self, monkeypatch, tmp_path):
        monkeypatch.setenv("APPLE_TEAM_ID", TEAM_ID)
        monkeypatch.setenv("APPLE_KEY_ID", KEY_ID)
        monkeypatch.setenv("APPLE_PRIVATE_KEY_PATH", str(tmp_path / "nope.p8"))
        with pytest.raises(ConfigError, match="not found"):
            load_credentials()

    def test_rejects_a_file_that_is_not_a_p8(self, monkeypatch, tmp_path):
        decoy = tmp_path / "notes.txt"
        decoy.write_text("my apple key is in the other file")
        monkeypatch.setenv("APPLE_TEAM_ID", TEAM_ID)
        monkeypatch.setenv("APPLE_KEY_ID", KEY_ID)
        monkeypatch.setenv("APPLE_PRIVATE_KEY_PATH", str(decoy))
        with pytest.raises(ConfigError, match="does not look like"):
            load_credentials()

    def test_accepts_valid_credentials(self, monkeypatch, p8):
        path, _ = p8
        monkeypatch.setenv("APPLE_TEAM_ID", TEAM_ID)
        monkeypatch.setenv("APPLE_KEY_ID", KEY_ID)
        monkeypatch.setenv("APPLE_PRIVATE_KEY_PATH", str(path))
        assert load_credentials().team_id == TEAM_ID

    def test_env_file_does_not_override_real_environment(self, monkeypatch, tmp_path):
        env = tmp_path / ".env"
        env.write_text("APPLE_TEAM_ID=FROMFILE01\n")
        monkeypatch.setattr(config_mod, "ENV_FILE", env)
        monkeypatch.setenv("APPLE_TEAM_ID", "FROMENV999")
        config_mod.load_env_file(env)
        import os

        assert os.environ["APPLE_TEAM_ID"] == "FROMENV999"
