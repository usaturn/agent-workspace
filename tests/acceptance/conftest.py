"""Pytest fixtures for the MaatLog acceptance suite."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from acceptance.magazine import MAGAZINE_PROJECT_ROOT
from acceptance.site import AcceptanceSite
from acceptance.width_contract import WIDTH_CONTRACT_PROJECT_ROOT
from playwright.sync_api import sync_playwright

if TYPE_CHECKING:
    import importlib.util

    from playwright.sync_api import Browser

    _tests_conftest = Path(__file__).resolve().parent.parent / "conftest.py"
    _spec = importlib.util.spec_from_file_location("_maatlog_tests_conftest", _tests_conftest)
    assert _spec is not None and _spec.loader is not None
    _module = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_module)
    ProjectFactory = _module.ProjectFactory

__all__ = ["AcceptanceSite", "magazine_site", "shared_browser", "site", "width_contract_site"]


@pytest.fixture(scope="module")
def shared_browser() -> Generator[Browser]:
    """モジュールごとに1回だけ起動する共有 Chromium（Issue #313）。

    BrowserContext は共有しない。各ケースが必要なオプションで ``new_context()`` し、
    必ず自分で閉じる。モジュール終了時に ``browser.close()`` と Playwright
    停止が行われる。

    未移行のテストが自前で ``with sync_playwright()`` を開始する間は、この
    fixture の Playwright インスタンスを生かしたままにできない（同一スレッドで
    2つの sync API インスタンスを重ねられない）。そのため scope は module とし、
    module を抜けた時点で確実に停止する。
    """
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            yield browser
        finally:
            browser.close()


@pytest.fixture
def site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AcceptanceSite:
    return AcceptanceSite(tmp_path / "acceptance", monkeypatch)


@pytest.fixture
def magazine_site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AcceptanceSite:
    """Magazine 専用 fixture プロジェクトのビルドドライバ。"""
    return AcceptanceSite(tmp_path / "magazine", monkeypatch, project_root=MAGAZINE_PROJECT_ROOT)


@pytest.fixture
def width_contract_site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AcceptanceSite:
    """幅契約共有 fixture プロジェクトのビルドドライバ（Issue #202 で凍結）。"""
    return AcceptanceSite(tmp_path / "width-contract", monkeypatch, project_root=WIDTH_CONTRACT_PROJECT_ROOT)
