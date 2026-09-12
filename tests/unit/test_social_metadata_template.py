from pathlib import Path

import pytest
from jinja2 import Environment, FileSystemLoader, select_autoescape

from maatlog.social_metadata import (
    OpenGraphPropertyView,
    SocialMetadataView,
    TwitterCardPropertyView,
    serialize_json_ld,
)
from tests.conftest import HtmlPage
from tests.social_metadata import (
    JsonLdCollector,
    assert_no_social_metadata,
    json_ld_objects,
    open_graph_values,
    twitter_values,
)


def render_metadata(metadata: SocialMetadataView) -> HtmlPage:
    theme_root = Path(__file__).resolve().parents[2] / "src" / "maatlog" / "themes" / "maatlog-base"
    environment = Environment(loader=FileSystemLoader(theme_root), autoescape=select_autoescape())
    template = environment.get_template("maatlog/components/social-metadata.html")
    return HtmlPage(template.render(maatlog={"metadata": metadata}))


def test_social_metadata_partial_preserves_values_and_escapes_html() -> None:
    page = render_metadata(
        SocialMetadataView(
            open_graph=(
                OpenGraphPropertyView(property="article:tag", content="one"),
                OpenGraphPropertyView(property="article:tag", content="two"),
            ),
            twitter=(TwitterCardPropertyView(name="twitter:title", content='Title "<&'),),
            json_ld=serialize_json_ld({"headline": "</script> 日本語"}),
        )
    )

    assert open_graph_values(page, "article:tag") == ["one", "two"]
    assert twitter_values(page, "twitter:title") == ['Title "<&']
    assert json_ld_objects(page) == [{"headline": "</script> 日本語"}]
    assert page.text.lower().count("</script>") == 1


def test_empty_metadata_renders_no_social_metadata() -> None:
    page = render_metadata(SocialMetadataView())

    assert_no_social_metadata(page)
    assert page.text == ""


def test_json_ld_collector_concatenates_chunks_and_collects_each_script() -> None:
    parser = JsonLdCollector()
    parser.feed('<script type="application/ld+json">')
    parser.handle_data('{"headline":')
    parser.handle_data('"日本語"}')
    parser.feed('</script><script type="application/ld+json">{}</script>')
    parser.close()

    assert parser.bodies == ['{"headline":"日本語"}', "{}"]


def test_json_ld_objects_selects_only_exact_json_ld_type() -> None:
    page = HtmlPage(
        '<script type="application/json">invalid</script>'
        '<script type="application/ld+json; charset=utf-8">invalid</script>'
        '<script type="application/ld+json">{"first": 1}</script>'
        '<script type="application/ld+json">{"second": 2}</script>'
    )

    assert json_ld_objects(page) == [{"first": 1}, {"second": 2}]


def test_json_ld_collector_rejects_nested_capture() -> None:
    parser = JsonLdCollector()
    parser.handle_starttag("script", [("type", "application/ld+json")])

    with pytest.raises(AssertionError, match="nested JSON-LD script"):
        parser.handle_starttag("script", [("type", "application/ld+json")])


def test_json_ld_objects_rejects_unterminated_script() -> None:
    with pytest.raises(AssertionError, match="unterminated JSON-LD script"):
        json_ld_objects(HtmlPage('<script type="application/ld+json">{}'))
