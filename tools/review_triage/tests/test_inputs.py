import os
import stat
from pathlib import Path

import pytest

from tools.review_triage import inputs
from tools.review_triage.inputs import REVIEW_FILE_BYTE_LIMIT, ReviewInputError, load_reviews
from tools.review_triage.models import Repository, ReviewBatch

REVIEWED_HEAD = "a" * 40
MINIMAL = (
    "- 対象: PR #999 / head `aaaaaaaaaaaa` / 2026-09-22\n"
    "\n"
    "## Low\n"
    "\n"
    "### L-1: 最小の指摘\n"
    "\n"
    "- 位置: `a.py:1`\n"
    "- 検出時 HEAD: `aaaaaaaaaaaa`\n"
    "- 内容: 合成データ。\n"
    "- 根拠: 合成データ。\n"
    "- 推奨対応: なし。\n"
)


def _review_dir(tmp_path: Path, files: dict[str, str], name: str = "pr-999-runtime") -> Path:
    directory = tmp_path / name
    directory.mkdir(parents=True)
    for file_name, text in files.items():
        (directory / file_name).write_text(text, encoding="utf-8")
    return directory


def _load(directory: Path) -> ReviewBatch:
    return load_reviews(directory, repository=Repository.PARENT, reviewed_head=REVIEWED_HEAD)


def test_default_file_limit_is_one_megabyte() -> None:
    assert REVIEW_FILE_BYTE_LIMIT == 1_000_000


def test_rejects_bad_reviewed_head_repository_and_review_dir(tmp_path: Path) -> None:
    directory = _review_dir(tmp_path, {"ok.md": MINIMAL})
    for head in ("", "abc123", "A" * 40, "a" * 41, "g" * 12, "a" * 12 + "\n"):
        with pytest.raises(ReviewInputError):
            load_reviews(directory, repository=Repository.PARENT, reviewed_head=head)
    with pytest.raises(ReviewInputError):
        load_reviews(
            directory,
            repository="usaturn/other",  # pyright: ignore[reportArgumentType]
            reviewed_head=REVIEWED_HEAD,
        )
    with pytest.raises(ReviewInputError):
        _load(tmp_path / "missing")
    with pytest.raises(ReviewInputError):
        _load(directory / "ok.md")
    link = tmp_path / "linked-dir"
    link.symlink_to(directory, target_is_directory=True)
    with pytest.raises(ReviewInputError):
        _load(link)


def test_accepts_repository_given_as_string(tmp_path: Path) -> None:
    directory = _review_dir(tmp_path, {"ok.md": MINIMAL})
    batch = load_reviews(
        directory,
        repository="usaturn/maatlog",  # pyright: ignore[reportArgumentType]
        reviewed_head=REVIEWED_HEAD,
    )
    assert batch.repository is Repository.PUBLIC
    assert batch.review_dir == "pr-999-runtime"
    assert batch.reviewed_head == REVIEWED_HEAD
    assert [review_file.source_file for review_file in batch.files] == ["ok.md"]
    assert batch.files[0].model_name == "ok"


def test_skips_entries_it_must_not_read(tmp_path: Path) -> None:
    outside = tmp_path / "outside.md"
    outside.write_text(MINIMAL, encoding="utf-8")
    directory = _review_dir(tmp_path, {"ok.md": MINIMAL, ".hidden.md": MINIMAL, "notes.txt": "memo"})
    (directory / "link.md").symlink_to(outside)
    (directory / "sub").mkdir()
    os.mkfifo(directory / "pipe.md")
    (directory / "bad.md").write_bytes(b"\xff\xfe broken")
    batch = _load(directory)
    assert [review_file.source_file for review_file in batch.files] == ["ok.md"]
    assert batch.anomalies == (
        ".hidden.md: ignored hidden entry",
        "bad.md: skipped, not valid UTF-8",
        "link.md: skipped symlink",
        "notes.txt: ignored non-markdown entry",
        "pipe.md: skipped non-regular file",
        "sub: ignored directory",
    )


def test_skips_oversized_files_without_truncating(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    directory = _review_dir(tmp_path, {"big.md": MINIMAL})
    monkeypatch.setattr(inputs, "REVIEW_FILE_BYTE_LIMIT", 64)
    batch = _load(directory)
    assert batch.files == ()
    assert batch.findings == ()
    assert batch.anomalies == ("big.md: skipped, larger than 64 bytes", "no review files")


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read files without permission bits")
def test_records_unreadable_files(tmp_path: Path) -> None:
    directory = _review_dir(tmp_path, {"locked.md": MINIMAL, "ok.md": MINIMAL})
    locked = directory / "locked.md"
    locked.chmod(0)
    try:
        batch = _load(directory)
    finally:
        locked.chmod(stat.S_IRUSR | stat.S_IWUSR)
    assert [review_file.source_file for review_file in batch.files] == ["ok.md"]
    assert batch.anomalies == ("locked.md: skipped, unreadable (PermissionError)",)


def test_empty_directory_reports_no_review_files(tmp_path: Path) -> None:
    batch = _load(_review_dir(tmp_path, {}))
    assert batch.files == ()
    assert batch.anomalies == ("no review files",)
