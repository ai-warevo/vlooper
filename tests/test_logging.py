import logging

from pytest import MonkeyPatch

from vlooper.logging import configure_logging, redact


def test_redacts_credentials() -> None:
    dsn = "postgresql://vlooper_user:s3cretpass@postgres:5432/vlooper_db"
    text = (
        f"token=ghp_{'a' * 36} "
        "bot=123456789:AAaaBBccDDeeFFggHHiiJJkkLLmmNNOOPP "
        f"key=sk-{'b' * 24} dsn={dsn}"
    )
    redacted = redact(text)
    assert "ghp_" not in redacted
    assert "123456789:" not in redacted
    assert f"sk-{'b' * 24}" not in redacted
    assert "s3cretpass" not in redacted
    assert "postgresql://vlooper_user:***@postgres" in redacted


def test_silences_aiohttp_access_logs(monkeypatch: MonkeyPatch) -> None:
    root = logging.getLogger()
    access = logging.getLogger("aiohttp.access")
    monkeypatch.setattr(root, "handlers", root.handlers[:])
    monkeypatch.setattr(root, "level", root.level)
    monkeypatch.setattr(access, "level", access.level)

    configure_logging("INFO")

    assert not access.isEnabledFor(logging.INFO)
    assert access.isEnabledFor(logging.WARNING)
