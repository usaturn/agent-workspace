import importlib.util
import os
from pathlib import Path, PurePosixPath

import pytest

from tools.herdr_pr_review.artifacts import (
    ArtifactError,
    ArtifactWatcher,
    ArtifactWrite,
    EvidenceLedger,
    artifact_root,
    planning_review_dir,
    review_dir_prefix,
    review_dirs_for_number,
    snapshot_artifacts,
)
from tools.herdr_pr_review.models import HerdrPrReviewError, PullRequestTarget, Repository

PARENT_445 = PullRequestTarget(repository=Repository.PARENT, number=445)
PUBLIC_12 = PullRequestTarget(repository=Repository.PUBLIC, number=12)
# Issue #483: pr-review は親の main worktree の reviews/<owner>/<repo>/ に保存する
PARENT_REVIEWS = Path("reviews/usaturn/maatlog-poc")
PUBLIC_REVIEWS = Path("reviews/usaturn/maatlog")
REVIEW_TARGET_SCRIPT = Path(__file__).resolve().parents[3] / ".agents" / "scripts" / "review_target.py"


def _save(path: Path, text: str) -> None:
    """pr-review の helper と同じく、一時ファイルからの os.replace で保存する。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


def _write(name: str, observed_at: float) -> ArtifactWrite:
    return ArtifactWrite(path=Path("/repo/reviews/usaturn/maatlog-poc/#445-feat-x") / name, observed_at=observed_at)


def _hide(root: Path) -> Path:
    """root を退避して同じ名前のファイルを置き、os.scandir(root) を NotADirectoryError にする。退避先を返す。"""
    hidden = root.with_name(f"{root.name}.hidden")
    root.rename(hidden)
    root.write_text("", encoding="utf-8")
    return hidden


def _restore(root: Path, hidden: Path) -> None:
    root.unlink()
    hidden.rename(root)


def test_artifact_root_and_prefix(tmp_path: Path) -> None:
    assert artifact_root(PARENT_445, tmp_path) == tmp_path / "reviews" / "usaturn" / "maatlog-poc"
    assert artifact_root(PUBLIC_12, tmp_path) == tmp_path / "reviews" / "usaturn" / "maatlog"
    assert review_dir_prefix(PARENT_445) == "#445-"
    assert review_dir_prefix(PUBLIC_12) == "#12-"


def test_snapshot_reads_only_markdown_directly_under_matching_directories(tmp_path: Path) -> None:
    review_dir = tmp_path / PARENT_REVIEWS / "#445-feat-x"
    _save(review_dir / "claude.md", "a")
    _save(review_dir / "notes.txt", "b")
    _save(review_dir / "nested" / "deep.md", "c")
    (review_dir / ".claude.md.k2j3").write_text("helper temporary", encoding="utf-8")
    (review_dir / ".hidden.md").write_text("hidden", encoding="utf-8")
    _save(tmp_path / PARENT_REVIEWS / "#4450-other" / "claude.md", "d")
    _save(tmp_path / PARENT_REVIEWS / "#44-other" / "claude.md", "e")
    (tmp_path / PARENT_REVIEWS / "#445-file.md").write_text("not a directory", encoding="utf-8")
    _save(tmp_path / PUBLIC_REVIEWS / "#445-public" / "claude.md", "f")

    states = snapshot_artifacts(PARENT_445, tmp_path)

    assert list(states) == [review_dir / "claude.md"]
    state = states[review_dir / "claude.md"]
    assert state.size == 1
    assert state.inode == (review_dir / "claude.md").stat().st_ino


def test_snapshot_of_public_target_reads_public_reviews(tmp_path: Path) -> None:
    _save(tmp_path / PARENT_REVIEWS / "#12-parent" / "claude.md", "parent")
    _save(tmp_path / PUBLIC_REVIEWS / "#12-public" / "claude.md", "public")
    assert list(snapshot_artifacts(PUBLIC_12, tmp_path)) == [tmp_path / PUBLIC_REVIEWS / "#12-public" / "claude.md"]


def test_snapshot_of_missing_root_is_empty(tmp_path: Path) -> None:
    assert snapshot_artifacts(PARENT_445, tmp_path) == {}
    assert snapshot_artifacts(PUBLIC_12, tmp_path) == {}


def test_snapshot_raises_artifact_error_when_root_is_not_a_directory(tmp_path: Path) -> None:
    (tmp_path / PARENT_REVIEWS).parent.mkdir(parents=True)
    (tmp_path / PARENT_REVIEWS).write_text("not a directory", encoding="utf-8")
    with pytest.raises(ArtifactError) as caught:
        snapshot_artifacts(PARENT_445, tmp_path)
    assert isinstance(caught.value, HerdrPrReviewError)
    assert caught.value.path == tmp_path / PARENT_REVIEWS
    assert str(tmp_path / PARENT_REVIEWS) in str(caught.value)


def test_watcher_reports_creation_and_replacement_after_the_baseline(tmp_path: Path) -> None:
    existing = tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md"
    _save(existing, "old")
    watcher = ArtifactWatcher(PARENT_445, tmp_path)
    assert watcher.poll(1.0) == ()

    created = tmp_path / PARENT_REVIEWS / "#445-feat-x" / "devin.md"
    _save(created, "new")
    assert watcher.poll(2.0) == (ArtifactWrite(path=created, observed_at=2.0),)

    _save(existing, "old")  # 同じ内容・同じ大きさでも os.replace で inode が変わる
    assert watcher.poll(3.0) == (ArtifactWrite(path=existing, observed_at=3.0),)
    assert watcher.poll(4.0) == ()


def test_watcher_reports_a_file_in_a_directory_created_after_the_baseline(tmp_path: Path) -> None:
    watcher = ArtifactWatcher(PARENT_445, tmp_path)
    path = tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md"
    _save(path, "first review")
    assert watcher.poll(5.0) == (ArtifactWrite(path=path, observed_at=5.0),)


def test_watcher_ignores_deletion_and_reports_recreation(tmp_path: Path) -> None:
    path = tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md"
    _save(path, "a")
    watcher = ArtifactWatcher(PARENT_445, tmp_path)
    path.unlink()
    assert watcher.poll(1.0) == ()
    _save(path, "a")
    assert watcher.poll(2.0) == (ArtifactWrite(path=path, observed_at=2.0),)


def test_watcher_orders_writes_in_one_poll_by_modification_time(tmp_path: Path) -> None:
    watcher = ArtifactWatcher(PARENT_445, tmp_path)
    first = tmp_path / PARENT_REVIEWS / "#445-feat-x" / "b.md"
    second = tmp_path / PARENT_REVIEWS / "#445-feat-x" / "a.md"
    _save(first, "1")
    os.utime(first, ns=(1_000, 1_000))
    _save(second, "2")
    os.utime(second, ns=(2_000, 2_000))
    assert [write.path for write in watcher.poll(1.0)] == [first, second]


def test_ledger_gives_each_reviewer_the_oldest_write_it_is_a_candidate_for() -> None:
    ledger = EvidenceLedger()
    first, second = _write("a.md", 1.0), _write("b.md", 2.0)
    ledger.record([first], candidates=[1, 2])
    ledger.record([second], candidates=[1, 2])
    assert ledger.claim(2) == first
    assert ledger.claim(1) == second
    assert ledger.pending == ()


def test_ledger_only_gives_writes_to_their_candidates() -> None:
    ledger = EvidenceLedger()
    write = _write("a.md", 1.0)
    ledger.record([write], candidates=[1])
    assert ledger.claim(2) is None
    assert ledger.claim(1) == write
    assert ledger.claim(1) is None


def test_ledger_drops_a_second_write_of_the_same_reviewer() -> None:
    ledger = EvidenceLedger()
    first, second = _write("a.md", 1.0), _write("a.md", 2.0)
    ledger.record([first, second], candidates=[1])
    assert ledger.claim(1) == first
    assert ledger.pending == ()


def test_ledger_retire_drops_writes_without_candidates() -> None:
    ledger = EvidenceLedger()
    shared, own = _write("a.md", 1.0), _write("b.md", 2.0)
    ledger.record([shared], candidates=[1, 2])
    ledger.record([own], candidates=[2])
    ledger.retire(2)
    assert ledger.pending == (shared,)
    ledger.retire(1)
    assert ledger.pending == ()


def test_ledger_ignores_writes_without_candidates() -> None:
    ledger = EvidenceLedger()
    ledger.record([_write("a.md", 1.0)], candidates=[])
    assert ledger.pending == ()


def test_artifact_root_matches_the_review_target_rule(tmp_path: Path) -> None:
    """監視する root と pr-review の保存先（review_target.py）が同じ規則であること。"""
    spec = importlib.util.spec_from_file_location("review_target", REVIEW_TARGET_SCRIPT)
    assert spec is not None and spec.loader is not None
    review_target = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(review_target)
    for target in (PARENT_445, PUBLIC_12):
        assert artifact_root(target, tmp_path) == review_target.repository_reviews_root(
            tmp_path, target.repository.value
        )


def test_review_dirs_for_number_searches_only_the_target_repository(tmp_path: Path) -> None:
    (tmp_path / PARENT_REVIEWS / "#12-parent").mkdir(parents=True)
    (tmp_path / PUBLIC_REVIEWS / "#123-other").mkdir(parents=True)
    (tmp_path / PUBLIC_REVIEWS / "#12-public").mkdir(parents=True)
    (tmp_path / "reviews" / "#12-old-layout").mkdir(parents=True)
    assert review_dirs_for_number(PUBLIC_12, tmp_path) == (tmp_path / PUBLIC_REVIEWS / "#12-public",)


def test_planning_review_dir_is_none_when_the_number_is_unique(tmp_path: Path) -> None:
    artifact = tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md"
    _save(artifact, "a")
    assert planning_review_dir(PARENT_445, tmp_path, [artifact]) is None


def test_planning_review_dir_ignores_the_same_number_of_another_repository(tmp_path: Path) -> None:
    artifact = tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md"
    _save(artifact, "a")
    (tmp_path / PUBLIC_REVIEWS / "#445-public").mkdir(parents=True)
    assert planning_review_dir(PARENT_445, tmp_path, [artifact, artifact]) is None


def test_planning_review_dir_for_public_target(tmp_path: Path) -> None:
    artifact = tmp_path / PUBLIC_REVIEWS / "#12-feat-pub" / "claude.md"
    _save(artifact, "a")
    (tmp_path / PUBLIC_REVIEWS / "#12-stale").mkdir(parents=True)
    assert planning_review_dir(PUBLIC_12, tmp_path, [artifact]) == PurePosixPath(
        "reviews/usaturn/maatlog/#12-feat-pub"
    )


def test_planning_review_dir_when_one_root_has_two_directories(tmp_path: Path) -> None:
    artifact = tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md"
    _save(artifact, "a")
    (tmp_path / PARENT_REVIEWS / "#445-stale").mkdir(parents=True)
    assert planning_review_dir(PARENT_445, tmp_path, [artifact]) == PurePosixPath(
        "reviews/usaturn/maatlog-poc/#445-feat-x"
    )


def test_planning_review_dir_is_none_when_artifacts_span_directories(tmp_path: Path) -> None:
    first = tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md"
    second = tmp_path / PARENT_REVIEWS / "#445-feat-y" / "devin.md"
    _save(first, "a")
    _save(second, "b")
    assert planning_review_dir(PARENT_445, tmp_path, [first, second]) is None
    assert planning_review_dir(PARENT_445, tmp_path, []) is None


def test_watcher_rebase_takes_the_current_state_as_the_baseline(tmp_path: Path) -> None:
    watcher = ArtifactWatcher(PARENT_445, tmp_path)
    _save(tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md", "before rebase")
    watcher.rebase()
    assert watcher.poll(1.0) == ()


def test_watcher_keeps_its_baseline_while_the_root_is_unreadable(tmp_path: Path) -> None:
    root = tmp_path / PARENT_REVIEWS
    root.mkdir(parents=True)
    watcher = ArtifactWatcher(PARENT_445, tmp_path)
    hidden = _hide(root)
    _save(hidden / "#445-feat-x" / "claude.md", "written while unreadable")
    with pytest.raises(ArtifactError):
        watcher.poll(1.0)
    _restore(root, hidden)
    assert watcher.poll(2.0) == (ArtifactWrite(path=root / "#445-feat-x" / "claude.md", observed_at=2.0),)


def test_failed_rebase_keeps_the_previous_baseline(tmp_path: Path) -> None:
    root = tmp_path / PARENT_REVIEWS
    root.mkdir(parents=True)
    watcher = ArtifactWatcher(PARENT_445, tmp_path)
    _save(root / "#445-feat-x" / "claude.md", "written before the failed rebase")
    hidden = _hide(root)
    with pytest.raises(ArtifactError):
        watcher.rebase()
    _restore(root, hidden)
    assert watcher.poll(1.0) == (ArtifactWrite(path=root / "#445-feat-x" / "claude.md", observed_at=1.0),)
