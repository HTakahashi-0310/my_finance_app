"""config の host / port 設定と loopback 判定のテスト。"""

from __future__ import annotations

import pytest

from app.config import is_loopback_host, load_settings


@pytest.fixture(autouse=True)
def _clear_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FINANCE_HOST", raising=False)
    monkeypatch.delenv("FINANCE_PORT", raising=False)


def test_defaults() -> None:
    s = load_settings()
    assert s.host == "127.0.0.1"
    assert s.port == 8080


def test_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINANCE_HOST", "0.0.0.0")
    monkeypatch.setenv("FINANCE_PORT", "9000")
    s = load_settings()
    assert (s.host, s.port) == ("0.0.0.0", 9000)


@pytest.mark.parametrize("value", ["", "   "])
def test_blank_is_default(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("FINANCE_HOST", value)
    monkeypatch.setenv("FINANCE_PORT", value)
    s = load_settings()
    assert (s.host, s.port) == ("127.0.0.1", 8080)


@pytest.mark.parametrize("value", ["abc", "0", "65536", "-1", "80.5"])
def test_invalid_port(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("FINANCE_PORT", value)
    with pytest.raises(ValueError, match="FINANCE_PORT"):
        load_settings()


def test_port_bounds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINANCE_PORT", "1")
    assert load_settings().port == 1
    monkeypatch.setenv("FINANCE_PORT", "65535")
    assert load_settings().port == 65535


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1", "LOCALHOST"])
def test_loopback(host: str) -> None:
    assert is_loopback_host(host)


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", "::", ""])
def test_not_loopback(host: str) -> None:
    assert not is_loopback_host(host)
