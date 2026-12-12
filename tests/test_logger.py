from __future__ import annotations

import logging
from collections.abc import Iterator
from logging.handlers import RotatingFileHandler
from pathlib import Path

import pytest

from app.logger import ROOT_LOGGER_NAME, get_logger, setup_logging, shutdown_logging


@pytest.fixture(autouse=True)
def _clean_handlers() -> Iterator[None]:
    shutdown_logging()
    yield
    shutdown_logging()


def _count() -> int:
    return len(
        [
            h
            for h in logging.getLogger(ROOT_LOGGER_NAME).handlers
            if isinstance(h, RotatingFileHandler)
        ]
    )


def test_writes_to_file(tmp_path: Path) -> None:
    path = tmp_path / "logs" / "app.log"
    setup_logging(path)
    get_logger("app.test").info("hello-log")
    for h in logging.getLogger(ROOT_LOGGER_NAME).handlers:
        h.flush()
    assert "hello-log" in path.read_text(encoding="utf-8")


def test_no_duplicate_handlers(tmp_path: Path) -> None:
    path = tmp_path / "app.log"
    setup_logging(path)
    setup_logging(path)
    assert _count() == 1


def test_output_path_can_be_replaced(tmp_path: Path) -> None:
    first, second = tmp_path / "a.log", tmp_path / "b.log"
    setup_logging(first)
    setup_logging(second)
    assert _count() == 1
    get_logger("x").warning("moved")
    shutdown_logging()
    assert "moved" in second.read_text(encoding="utf-8")
    assert "moved" not in first.read_text(encoding="utf-8")


def test_get_logger_prefixes_name(tmp_path: Path) -> None:
    setup_logging(tmp_path / "app.log")
    assert get_logger("services.x").name == "app.services.x"
