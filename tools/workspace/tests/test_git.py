"""GitHub の URL の解析（origin の値は外部の形式）。"""

from tools.workspace import repo_from_url


def test_rejects_host_that_only_starts_with_github() -> None:
    assert repo_from_url("https://github.com.evil.test/usaturn/maatlog.git") is None
