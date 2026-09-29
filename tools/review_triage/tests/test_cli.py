"""cli（#389）のオフライン試験。外部ネットワーク・実キー・実データ（reviews/）を使わない。"""

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

from tools.review_triage.cli import (
    EvidenceNote,
    GitError,
    GitSource,
    LocationRef,
    build_evidence,
    candidate_pairs,
    location_refs,
)
from tools.review_triage.inputs import load_reviews
from tools.review_triage.models import Repository, ReviewBatch, ReviewFinding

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


_FIXTURE_DATE = "2026-09-01T00:00:00Z"


def _fixture_git(*args: str, cwd: Path) -> str:
    """試験の準備用の git。利用者の設定と GIT_ 変数を読まず、作者と日時を固定する。"""
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    env |= {
        "GIT_AUTHOR_NAME": "Fixture",
        "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
        "GIT_AUTHOR_DATE": _FIXTURE_DATE,
        "GIT_COMMITTER_NAME": "Fixture",
        "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
        "GIT_COMMITTER_DATE": _FIXTURE_DATE,
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    completed = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True)
    return completed.stdout.strip()


def _commit(repo: Path, message: str = "fixture") -> str:
    _fixture_git("add", "-A", cwd=repo)
    _fixture_git("commit", "-q", "--allow-empty", "-m", message, cwd=repo)
    return _fixture_git("rev-parse", "HEAD", cwd=repo)


@dataclass(frozen=True)
class Workspace:
    """合成ソースの git リポジトリと、その HEAD を指すレビューディレクトリ。"""

    tmp: Path
    repo: Path
    head: str
    reviews: Path


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    repo = tmp_path / "repo"
    shutil.copytree(SOURCE, repo)
    _fixture_git("init", "-q", "-b", "main", cwd=repo)
    head = _commit(repo)
    return Workspace(tmp=tmp_path, repo=repo, head=head, reviews=_render_reviews(tmp_path, head))


@pytest.fixture
def odd_ws(ws: Workspace) -> Workspace:
    """symlink・UTF-8 でないファイル・`#` を含むパス・同名ファイル・CRLF・長いファイルを足した commit。"""
    src = ws.repo / "src"
    os.symlink("calc.js", src / "link.js")
    (src / "latin1.txt").write_bytes(b"caf\xe9\n")
    (src / "has#hash.js").write_text("x\n", encoding="utf-8")
    (src / "crlf.js").write_bytes(b"first\r\nsecond\r\nthird\r\n")
    for name in ("a", "b"):
        (ws.repo / name).mkdir()
        (ws.repo / name / "x.js").write_text("one\ntwo\nthree\n", encoding="utf-8")
    (ws.repo / "docs").mkdir()
    long_text = "".join(f"line {number}\n" for number in range(1, 201))
    (ws.repo / "docs" / "long.txt").write_text(long_text, encoding="utf-8")
    head = _commit(ws.repo, "odd files")
    return Workspace(tmp=ws.tmp, repo=ws.repo, head=head, reviews=ws.reviews)


def _batch(ws: Workspace) -> ReviewBatch:
    return load_reviews(ws.reviews, repository=Repository.PARENT, reviewed_head=ws.head)


def _numbered(path: Path, start: int, end: int) -> str:
    """``path`` の ``start``〜``end`` 行を、CLI の抜粋と同じ行番号付きの形にする。"""
    lines = path.read_text(encoding="utf-8").split("\n")
    return "\n".join(f"{number:>6}  {lines[number - 1]}" for number in range(start, end + 1))


def _with_location(ws: Workspace, location: str) -> ReviewFinding:
    """fixture の指摘の ``location`` だけを差し替える。"""
    return _batch(ws).finding("alpha-model/active/L-1").model_copy(update={"location": location})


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


# --- GitSource ---------------------------------------------------------------


def test_git_source_resolves_short_and_full_heads(ws: Workspace) -> None:
    source = GitSource(ws.repo)
    assert source.resolve_commit(ws.head[:7]) == ws.head
    assert source.resolve_commit(ws.head) == ws.head


@pytest.mark.parametrize("sha", ["0123456789abcdef", "XYZ", "--help", "", "abc"])
def test_git_source_rejects_unknown_or_malformed_commits(ws: Workspace, sha: str) -> None:
    with pytest.raises(GitError):
        GitSource(ws.repo).resolve_commit(sha)


def test_git_source_rejects_a_directory_outside_git(tmp_path: Path) -> None:
    (tmp_path / "plain").mkdir()
    with pytest.raises(GitError):
        GitSource(tmp_path / "plain")


def test_git_source_reads_paths_from_the_repository_root(ws: Workspace) -> None:
    source = GitSource(ws.repo / "src")
    assert source.root.resolve() == ws.repo.resolve()
    expected = (ws.repo / "src" / "calc.js").read_text(encoding="utf-8").split("\n")[:-1]
    assert source.blob_lines(ws.head, "src/calc.js") == tuple(expected)


# --- build_evidence ----------------------------------------------------------


def test_evidence_numbers_lines_and_adds_context(ws: Workspace) -> None:
    finding = _batch(ws).finding("alpha-model/active/L-1")
    evidence = build_evidence(finding, GitSource(ws.repo), head=ws.head)
    assert evidence.context == {"blob:src/calc.js#L1-L10": _numbered(ws.repo / "src" / "calc.js", 1, 10)}
    assert evidence.anchors == (LocationRef("src/calc.js", 5, 5),)
    assert evidence.note == EvidenceNote(
        finding_id="alpha-model/active/L-1", context_keys=("blob:src/calc.js#L1-L10",)
    )


@pytest.mark.parametrize(
    ("finding_id", "keys", "anchors"),
    [
        # 範囲の参照（13-14）を前後 5 行に広げる
        ("alpha-model/active/M-1", ["blob:src/calc.js#L8-L19"], [("src/calc.js", 13, 14)]),
        # 短いパス calc.js は同じ位置欄の src/calc.js に解決し、重なる範囲を 1 つにまとめる
        ("beta-model/active/M-1", ["blob:src/calc.js#L8-L19"], [("src/calc.js", 13, 13), ("src/calc.js", 14, 14)]),
        # `:20` は直前のパスを指す
        ("beta-model/active/L-1", ["blob:src/calc.js#L15-L26"], [("src/calc.js", 21, 21), ("src/calc.js", 20, 20)]),
        # ファイル末尾（33 行）で切り詰める
        ("gamma-model/active/L-1", ["blob:src/calc.js#L25-L33"], [("src/calc.js", 30, 30)]),
        ("beta-model/active/I-1", ["blob:src/util.js#L1-L5"], [("src/util.js", 4, 4)]),
        # 行番号の無い参照は evidence にならない
        ("alpha-model/active/I-1", [], []),
    ],
)
def test_evidence_for_fixture_findings(
    ws: Workspace, finding_id: str, keys: list[str], anchors: list[tuple[str, int, int]]
) -> None:
    evidence = build_evidence(_batch(ws).finding(finding_id), GitSource(ws.repo), head=ws.head)
    assert list(evidence.context) == keys
    assert evidence.anchors == tuple(LocationRef(*anchor) for anchor in anchors)
    assert evidence.note.unresolved == ()


@pytest.mark.parametrize(
    ("location", "unresolved"),
    [
        ("`src/missing.js:3`", "src/missing.js:3-3: not found at reviewed head"),
        ("`src/link.js:1`", "src/link.js:1-1: not a regular file at reviewed head"),
        ("`src:1`", "src:1-1: not a regular file at reviewed head"),
        ("`src/latin1.txt:1`", "src/latin1.txt:1-1: not valid UTF-8"),
        ("`src/has#hash.js:1`", "src/has#hash.js:1-1: unusable path"),
        ("`../outside.js:1`", "../outside.js:1-1: unusable path"),
        ("`src/calc.js:99`", "src/calc.js:99-99: line out of range"),
        ("`:3`", ":3-3: bare line reference without a preceding path"),
        ("`a/x.js:1`、`b/x.js:1`、`x.js:2`", "x.js:2-2: ambiguous short path"),
    ],
)
def test_unusable_references_are_recorded_and_skipped(odd_ws: Workspace, location: str, unresolved: str) -> None:
    evidence = build_evidence(_with_location(odd_ws, location), GitSource(odd_ws.repo), head=odd_ws.head)
    assert unresolved in evidence.note.unresolved
    assert all(not key.startswith(f"blob:{unresolved.split(':')[0]}#") for key in evidence.context)


def test_crlf_lines_lose_the_carriage_return(odd_ws: Workspace) -> None:
    evidence = build_evidence(_with_location(odd_ws, "`src/crlf.js:2`"), GitSource(odd_ws.repo), head=odd_ws.head)
    assert evidence.context == {"blob:src/crlf.js#L1-L3": "     1  first\n     2  second\n     3  third"}


def test_excerpts_are_limited_per_finding(odd_ws: Workspace) -> None:
    refs = "、".join(f"`docs/long.txt:{line}`" for line in range(10, 200, 20))
    evidence = build_evidence(_with_location(odd_ws, refs), GitSource(odd_ws.repo), head=odd_ws.head)
    assert list(evidence.context) == [f"blob:docs/long.txt#L{line - 5}-L{line + 5}" for line in range(10, 130, 20)]
    assert "excerpt limit reached: 4 excerpt(s) dropped" in evidence.note.unresolved
    assert len(evidence.anchors) == 10


def test_diff_base_adds_a_diff_section_for_changed_paths(ws: Workspace) -> None:
    calc = ws.repo / "src" / "calc.js"
    lines = calc.read_text(encoding="utf-8").split("\n")
    lines[13] = "    return high;"
    calc.write_text("\n".join(lines), encoding="utf-8")
    new_head = _commit(ws.repo, "fix clamp")
    source = GitSource(ws.repo)
    batch = _batch(ws)
    changed = build_evidence(batch.finding("alpha-model/active/M-1"), source, head=new_head, diff_base=ws.head)
    assert list(changed.context) == ["blob:src/calc.js#L8-L19", "diff:src/calc.js"]
    assert changed.context["diff:src/calc.js"].startswith("diff --git a/src/calc.js b/src/calc.js\n")
    assert "+    return high;" in changed.context["diff:src/calc.js"]
    untouched = build_evidence(batch.finding("beta-model/active/I-1"), source, head=new_head, diff_base=ws.head)
    assert list(untouched.context) == ["blob:src/util.js#L1-L5"]
    plain = build_evidence(batch.finding("alpha-model/active/M-1"), source, head=new_head)
    assert list(plain.context) == ["blob:src/calc.js#L8-L19"]


# --- candidate_pairs ---------------------------------------------------------


def test_candidate_pairs_link_near_references_across_files(ws: Workspace) -> None:
    batch = _batch(ws)
    source = GitSource(ws.repo)
    active = batch.active_findings()
    anchors = {finding.finding_id: build_evidence(finding, source, head=ws.head).anchors for finding in active}
    assert candidate_pairs(active, anchors) == (("alpha-model/active/M-1", "beta-model/active/M-1"),)


@pytest.mark.parametrize(
    ("first", "second", "paired"),
    [
        (("src/a.js", 10, 10), ("src/a.js", 15, 15), True),  # 間が 5 行
        (("src/a.js", 10, 10), ("src/a.js", 16, 16), False),  # 間が 6 行
        (("src/a.js", 10, 20), ("src/a.js", 12, 12), True),  # 内側
        (("src/a.js", 10, 10), ("src/b.js", 10, 10), False),  # 別のパス
    ],
)
def test_candidate_pairs_gap(
    ws: Workspace, first: tuple[str, int, int], second: tuple[str, int, int], paired: bool
) -> None:
    batch = _batch(ws)
    alpha, beta = batch.finding("alpha-model/active/L-1"), batch.finding("beta-model/active/L-1")
    anchors = {alpha.finding_id: [LocationRef(*first)], beta.finding_id: [LocationRef(*second)]}
    expected = ((alpha.finding_id, beta.finding_id),) if paired else ()
    assert candidate_pairs([alpha, beta], anchors) == expected


def test_candidate_pairs_skip_the_same_file_and_missing_anchors(ws: Workspace) -> None:
    batch = _batch(ws)
    m1, l1, gamma = (
        batch.finding(finding_id)
        for finding_id in ("alpha-model/active/M-1", "alpha-model/active/L-1", "gamma-model/active/L-1")
    )
    same = [LocationRef("src/a.js", 10, 10)]
    assert candidate_pairs([m1, l1, gamma], {m1.finding_id: same, l1.finding_id: same}) == ()
