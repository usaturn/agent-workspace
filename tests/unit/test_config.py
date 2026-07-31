import pytest

from maatlog.config import MaatlogConfig
from maatlog.errors import MaatlogBuildError


def test_config_defaults():
    config = MaatlogConfig.from_values({})

    assert config.timezone.key == "UTC"
    assert config.archive_docname == "blog"
    assert config.page_size == 10
    assert config.generate_feeds is True
    assert config.feed_taxonomies == ("tag", "category", "author", "month")
    assert config.feed_limit == 20


def test_invalid_values_are_aggregated():
    with pytest.raises(MaatlogBuildError) as error:
        MaatlogConfig.from_values(
            {
                "maatlog_page_size": 0,
                "maatlog_archive_docname": "../blog/",
            }
        )

    assert [item.code for item in error.value.diagnostics] == [
        "maatlog.config.invalid",
        "maatlog.config.invalid",
    ]
