"""GitHub の URL の解析（origin の値は外部の形式）。"""

import pytest

from tools.workspace import repo_from_url


@pytest.mark.parametrize(
    ("url", "repo"),
    [
        ("https://github.com/usaturn/maatlog.git", "usaturn/maatlog"),
        ("https://github.com/usaturn/maatlog", "usaturn/maatlog"),
        ("https://github.com/usaturn/maatlog/", "usaturn/maatlog"),
        ("https://github.com/usaturn/maatlog.git/", "usaturn/maatlog"),
        ("git@github.com:usaturn/maatlog.git", "usaturn/maatlog"),
        ("ssh://git@github.com/usaturn/maatlog.git", "usaturn/maatlog"),
        ("https://github.com/Usaturn/MaatLog.git", "Usaturn/MaatLog"),
        ("https://github.com/usaturn/wabun-rst-ulint.git", "usaturn/wabun-rst-ulint"),
    ],
)
def test_parses_github_urls(url: str, repo: str) -> None:
    assert repo_from_url(url) == repo


@pytest.mark.parametrize(
    "url",
    [
        "https://gitlab.com/usaturn/maatlog.git",
        "https://github.com.evil.test/usaturn/maatlog.git",
        "https://github.com/usaturn",
        "https://github.com/usaturn/maatlog/issues",
        "/tmp/origin.git",
        "file:///tmp/origin.git",
        "https://github.com/usaturn/..",
    ],
)
def test_rejects_other_urls(url: str) -> None:
    assert repo_from_url(url) is None
