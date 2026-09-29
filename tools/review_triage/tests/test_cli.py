"""cli（#389）のオフライン試験。外部ネットワーク・実キー・実データ（reviews/）を使わない。"""

from pathlib import Path

import pytest

from tools.review_triage.cli import LocationRef, location_refs
from tools.review_triage.inputs import load_reviews
from tools.review_triage.models import Repository

FIXTURES = Path(__file__).parent / "fixtures" / "cli"
SOURCE = FIXTURES / "source"
REVIEWS = FIXTURES / "reviews" / "pr-9001-synthetic"
# 実データのディレクトリ名（reviews/#NNN-branch）と同じく `#` を含む名前で試す
REVIEW_DIR_NAME = "#9001-feat-synthetic"
FINDING_IDS = (
    "alpha-model/active/M-1",
    "alpha-model/active/L-1",
    "alpha-model/active/I-1",
    "alpha-model/resolved/I-2",
    "beta-model/active/M-1",
    "beta-model/active/L-1",
    "beta-model/active/I-1",
    "gamma-model/active/L-1",
    "gamma-model/active/L-2",
)
ACTIVE_IDS = tuple(finding_id for finding_id in FINDING_IDS if "/active/" in finding_id)


def _render_reviews(tmp_path: Path, head: str, *, name: str = REVIEW_DIR_NAME) -> Path:
    """fixture のレビューの ``{{HEAD}}`` を ``head`` の先頭 12 桁に置き換えて tmp へ書く。"""
    target = tmp_path / "reviews" / name
    target.mkdir(parents=True)
    for source in sorted(REVIEWS.iterdir()):
        text = source.read_text(encoding="utf-8").replace("{{HEAD}}", head[:12])
        target.joinpath(source.name).write_text(text, encoding="utf-8")
    return target


# --- location_refs -----------------------------------------------------------


@pytest.mark.parametrize(
    ("location", "expected"),
    [
        ("`src/calc.js:13`", [("src/calc.js", 13, 13)]),
        ("`src/calc.js:10-12`", [("src/calc.js", 10, 12)]),
        ("`src/calc.js:10–12`（関数）", [("src/calc.js", 10, 12)]),
        ("`src/calc.js:L10-L20`", [("src/calc.js", 10, 20)]),
        ("`a.py:5〜7`", [("a.py", 5, 7)]),
        ("`docs/configuration.rst:481`–`483`", [("docs/configuration.rst", 481, 483)]),
        ("`src/a.py:579`・`:586`・`:614`", [("src/a.py", 579, 579), ("", 586, 586), ("", 614, 614)]),
        ("`SKILL.md:25`, 同 `:29`", [("SKILL.md", 25, 25), ("", 29, 29)]),
        ("`src/calc.js:13`、`calc.js:14`（`clamp()` の分岐）", [("src/calc.js", 13, 13), ("calc.js", 14, 14)]),
        ("`src/calc.js:12-3`", []),
        ("`src/calc.js:0`", []),
        ("`src/calc.js:1234567890`", []),
        ("`src/calc.js`（ファイル全体）", []),
        ("`https://example.invalid:8443/x`", []),
        ("`resolve_variant_generator` の分岐", []),
        ("src/calc.js:13（バッククォートなし）", []),
        ("", []),
    ],
)
def test_location_refs(location: str, expected: list[tuple[str, int, int]]) -> None:
    assert location_refs(location) == tuple(LocationRef(*ref) for ref in expected)


def test_fixture_reviews_parse_cleanly(tmp_path: Path) -> None:
    """fixture は input の規則どおりに読め、anomaly と未解釈ブロックを出さない。"""
    head = "0123456789ab"
    batch = load_reviews(_render_reviews(tmp_path, head), repository=Repository.PARENT, reviewed_head=head)
    assert batch.anomalies == ()
    assert batch.unparsed == ()
    assert tuple(finding.finding_id for finding in batch.findings) == FINDING_IDS
    assert tuple(finding.finding_id for finding in batch.active_findings()) == ACTIVE_IDS
