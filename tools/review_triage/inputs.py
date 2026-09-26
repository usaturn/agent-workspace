"""レビュー文書を ReviewBatch に分解する（#383 input）。

``review_dir`` 直下の通常ファイル ``*.md`` だけを読む。
symlink・サブディレクトリ・本文に書かれたパスはたどらない。
ネットワーク・サブプロセス・環境変数・Git を使わず、書き込みもしない。
"""

import os
import re
import stat
from pathlib import Path

from tools.review_triage.models import Repository, ReviewBatch, ReviewFile, ReviewFinding, UnparsedBlock

REVIEW_FILE_BYTE_LIMIT = 1_000_000

_HEAD = re.compile(r"[0-9a-f]{7,40}")


class ReviewInputError(ValueError):
    """review_dir・repository・reviewed_head の指定が不正。"""


class _Skip(Exception):
    """読まなかった項目。引数は anomaly に書く理由。"""


class _Context:
    """1 ファイルの解析状態。"""

    def __init__(self, *, source_file: str, repository: Repository, review_dir: str, reviewed_head: str) -> None:
        self.source_file = source_file
        self.model_name = source_file.removesuffix(".md")
        self.repository = repository
        self.review_dir = review_dir
        self.reviewed_head = reviewed_head
        self.findings: list[ReviewFinding] = []
        self.unparsed: list[UnparsedBlock] = []
        self.anomalies: list[str] = []


def load_reviews(review_dir: Path, *, repository: Repository, reviewed_head: str) -> ReviewBatch:
    """``review_dir`` 直下のレビューを ``ReviewBatch`` に分解する。

    ``repository`` は呼び出し側が明示する（``str`` も受け付けて正規化する）。
    指定が不正なら ``ReviewInputError``。読まなかった項目は例外にせず ``anomalies`` に記録する。
    """
    try:
        repo = Repository(repository)
    except ValueError as exc:
        raise ReviewInputError(f"unknown repository: {repository!r}") from exc
    if not _HEAD.fullmatch(reviewed_head):
        raise ReviewInputError(f"reviewed_head must be 7 to 40 lowercase hex characters: {reviewed_head!r}")
    if review_dir.is_symlink() or not review_dir.is_dir():
        raise ReviewInputError(f"review_dir must be an existing directory and not a symlink: {review_dir}")
    dir_name = review_dir.resolve().name
    if not dir_name:
        raise ReviewInputError(f"review_dir has no directory name: {review_dir}")
    try:
        entries = sorted(review_dir.iterdir(), key=lambda path: path.name)
    except OSError as exc:
        raise ReviewInputError(f"review_dir cannot be listed: {review_dir}") from exc
    files: list[ReviewFile] = []
    findings: list[ReviewFinding] = []
    unparsed: list[UnparsedBlock] = []
    anomalies: list[str] = []
    for entry in entries:
        try:
            text = _read_review_text(entry)
        except _Skip as skip:
            anomalies.append(f"{entry.name}: {skip}")
            continue
        context = _Context(source_file=entry.name, repository=repo, review_dir=dir_name, reviewed_head=reviewed_head)
        files.append(_parse_review(text, context))
        findings.extend(context.findings)
        unparsed.extend(context.unparsed)
        anomalies.extend(context.anomalies)
    if not files:
        anomalies.append("no review files")
    return ReviewBatch(
        repository=repo,
        review_dir=dir_name,
        reviewed_head=reviewed_head,
        files=tuple(files),
        findings=tuple(findings),
        unparsed=tuple(unparsed),
        anomalies=tuple(anomalies),
    )


def _read_review_text(entry: Path) -> str:
    """読む対象なら本文を返し、読まない項目は理由付きの ``_Skip`` を送出する。"""
    name = entry.name
    if name.startswith("."):
        raise _Skip("ignored hidden entry")
    try:
        info = os.lstat(entry)
    except OSError as exc:
        raise _Skip(f"skipped, unreadable ({type(exc).__name__})") from exc
    if stat.S_ISLNK(info.st_mode):
        raise _Skip("skipped symlink")
    if stat.S_ISDIR(info.st_mode):
        raise _Skip("ignored directory")
    if not name.endswith(".md"):
        raise _Skip("ignored non-markdown entry")
    if not stat.S_ISREG(info.st_mode):
        raise _Skip("skipped non-regular file")
    if info.st_size > REVIEW_FILE_BYTE_LIMIT:
        raise _Skip(f"skipped, larger than {REVIEW_FILE_BYTE_LIMIT} bytes")
    try:
        data = _read_regular_file(entry)
    except OSError as exc:
        raise _Skip(f"skipped, unreadable ({type(exc).__name__})") from exc
    if len(data) > REVIEW_FILE_BYTE_LIMIT:
        raise _Skip(f"skipped, larger than {REVIEW_FILE_BYTE_LIMIT} bytes")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _Skip("skipped, not valid UTF-8") from exc


def _read_regular_file(entry: Path) -> bytes:
    """``O_NOFOLLOW | O_NONBLOCK`` で開き、開いた後も通常ファイルで上限以下か確かめて上限 + 1 バイトまで読む。

    ``O_NONBLOCK`` は lstat の後に FIFO へ差し替えられた項目で ``open`` が止まらないようにするため。
    """
    descriptor = os.open(entry, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise _Skip("skipped non-regular file")
        if info.st_size > REVIEW_FILE_BYTE_LIMIT:
            raise _Skip(f"skipped, larger than {REVIEW_FILE_BYTE_LIMIT} bytes")
        chunks: list[bytes] = []
        remaining = REVIEW_FILE_BYTE_LIMIT + 1
        while remaining > 0:
            chunk = os.read(descriptor, min(remaining, 1 << 16))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)
    finally:
        os.close(descriptor)


def _parse_review(text: str, context: _Context) -> ReviewFile:
    """本文の解析は Task 2 で加える。ここではファイルの識別だけを返す。"""
    return ReviewFile(source_file=context.source_file, model_name=context.model_name)
