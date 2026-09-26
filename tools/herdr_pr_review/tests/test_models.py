import tools.herdr_pr_review as package


def test_package_imports() -> None:
    assert package.__all__ == []
    assert package.__doc__ is not None
    assert "herdr-pr-review" in package.__doc__
