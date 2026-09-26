"""レビュー文書を ReviewBatch に分解する（#383 input）。

``review_dir`` 直下の通常ファイル ``*.md`` だけを読む。
symlink・サブディレクトリ・本文に書かれたパスはたどらない。
ネットワーク・サブプロセス・環境変数・Git を使わず、書き込みもしない。
レビュー本文はデータとしてだけ扱い、本文中の命令・パス・URL を実行・参照しない。
読まなかった項目と解釈できなかったブロックは捨てず、``anomalies`` と ``unparsed`` に残す。
"""

import hashlib
import os
import re
import stat
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

from tools.review_triage.models import (
    FindingStatus,
    Marker,
    Repository,
    ReviewBatch,
    ReviewFile,
    ReviewFinding,
    ReviewHistoryRow,
    Severity,
    UnparsedBlock,
    finding_key,
)

REVIEW_FILE_BYTE_LIMIT = 1_000_000

_HEAD = re.compile(r"[0-9a-f]{7,40}")
_HEADER = re.compile(
    r"- 対象: (?:PR #(?P<pr>[1-9][0-9]*)|\[PR #(?P<pr_link>[1-9][0-9]*)\]\([^)]*\))"
    r" / head `?(?P<head>[0-9a-f]{7,40})`? / (?P<date>[0-9]{4}-[0-9]{2}-[0-9]{2})(?: .*)?"
)
_FENCE = re.compile(r"`{3,}|~{3,}")
_FINDING_HEADING = re.compile(r"### (?P<code>[A-Z]{1,2}-[0-9]+)[:：][ \t]*(?P<rest>.*)")
_FIELD = re.compile(r"- (?P<name>[^:：\s][^:：]{0,19}?)[:：][ \t]?(?P<value>.*)")
_DETECTED_HEAD = re.compile(r"`?(?P<head>[0-9a-f]{7,40})(?![0-9A-Za-z])")
_TABLE_SEPARATOR = re.compile(r":?-+:?")
_FINDING_CODE = re.compile(r"[A-Z]{1,2}-[0-9]+")

_ACTIVE_SECTIONS: dict[str, Severity] = {
    "Critical": Severity.CRITICAL,
    "High": Severity.HIGH,
    "Medium": Severity.MEDIUM,
    "Low": Severity.LOW,
    "Info": Severity.INFO,
}
_CARRIED_SECTIONS: dict[str, FindingStatus] = {
    "Resolved findings": FindingStatus.RESOLVED,
    "Pending previous findings": FindingStatus.PENDING,
}
_CODE_SEVERITY: dict[str, Severity] = {
    "C": Severity.CRITICAL,
    "H": Severity.HIGH,
    "M": Severity.MEDIUM,
    "L": Severity.LOW,
    "I": Severity.INFO,
}
_MARKERS: dict[str, Marker] = {
    "検証済み": Marker.VERIFIED,
    "要設計判断": Marker.DESIGN_JUDGMENT,
    "確認推奨": Marker.CONFIRM_RECOMMENDED,
}
_EXPECTED_ACTIVE = ("位置", "検出時 HEAD", "内容", "根拠", "推奨対応")
_EXPECTED_RESOLVED = ("検出時 HEAD", "解消確認時 HEAD", "確認根拠")
# 値を使う箇条名（フィールドと missing の判定）。これ以外の名前は body に残るだけで、重複しても記録しない
_KNOWN_FIELDS = frozenset(_EXPECTED_ACTIVE + _EXPECTED_RESOLVED)
_NO_FINDINGS_WORDS = ("なし", "ありません", "省略", "N/A", "None")
_NO_FINDINGS_MAX_CHARS = 40
_HISTORY_SECTION = "Review history"


class ReviewInputError(ValueError):
    """review_dir・repository・reviewed_head の指定が不正。"""


class _Skip(Exception):
    """読まなかった項目。引数は anomaly に書く理由。"""


class _Section(NamedTuple):
    name: str
    status: FindingStatus | None = None
    severity: Severity | None = None
    history: bool = False


class _Context:
    """1 ファイルの解析状態。"""

    def __init__(self, *, source_file: str, repository: Repository, review_dir: str, reviewed_head: str) -> None:
        self.source_file = source_file
        self.model_name = source_file.removesuffix(".md")
        self.repository = repository
        self.review_dir = review_dir
        self.reviewed_head = reviewed_head
        self.lines: list[str] = []
        self.fenced: list[bool] = []
        self.header_head: str | None = None
        self.findings: list[ReviewFinding] = []
        self.unparsed: list[UnparsedBlock] = []
        self.anomalies: list[str] = []
        self.used_ids: set[str] = set()

    def note(self, line: int | None, message: str) -> None:
        where = self.source_file if line is None else f"{self.source_file}:{line}"
        self.anomalies.append(f"{where}: {message}")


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
    context.lines = _split_lines(text)
    target_pr, header_date = _parse_header(context)
    context.fenced = _fence_mask(context)
    history = _walk(context)
    return ReviewFile(
        source_file=context.source_file,
        model_name=context.model_name,
        target_pr=target_pr,
        header_head=context.header_head,
        header_date=header_date,
        history=tuple(history),
    )


def _split_lines(text: str) -> list[str]:
    """``\\n`` だけで行に分ける。``str.splitlines()`` は ``\\x0b`` などでも分割し、行番号がずれる。"""
    lines = [line.removesuffix("\r") for line in text.removeprefix("\ufeff").split("\n")]
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def _parse_header(context: _Context) -> tuple[int | None, str | None]:
    """1 行目から PR 番号と日付を読み、``header_head`` を設定する。HEAD の混在を記録する。"""
    match = _HEADER.fullmatch(context.lines[0]) if context.lines else None
    if match is None:
        context.note(1, "unrecognized header line")
        return None, None
    head = match.group("head")
    context.header_head = head
    if not (head.startswith(context.reviewed_head) or context.reviewed_head.startswith(head)):
        context.note(None, f"header head {head} differs from reviewed_head {context.reviewed_head}")
    return int(match.group("pr") or match.group("pr_link")), match.group("date")


def _fence_mask(context: _Context) -> list[bool]:
    """コードフェンスの内側（開始行と終了行を含む）を真にする。閉じないフェンスは無視して記録する。

    閉じないと分かった開始の最短の長さを文字ごとに覚え、それ以上の長さの開始では末尾までの走査を省く。
    後の開始を閉じられる行は前の開始も閉じるため、省いても結果は変わらない。
    """
    lines = context.lines
    fenced = [False] * len(lines)
    shortest_unclosed: dict[str, int] = {}
    index = 0
    while index < len(lines):
        opener = _FENCE.match(lines[index].lstrip())
        if opener is None:
            index += 1
            continue
        fence = opener.group()
        known = shortest_unclosed.get(fence[0])
        close = None if known is not None and len(fence) >= known else _fence_close(lines, index + 1, fence)
        if close is None:
            shortest_unclosed[fence[0]] = len(fence) if known is None else min(known, len(fence))
            context.note(index + 1, "unclosed code fence ignored")
            index += 1
            continue
        for covered in range(index, close + 1):
            fenced[covered] = True
        index = close + 1
    return fenced


def _fence_close(lines: Sequence[str], start: int, opener: str) -> int | None:
    for index in range(start, len(lines)):
        stripped = lines[index].strip()
        if len(stripped) >= len(opener) and stripped == opener[0] * len(stripped):
            return index
    return None


def _walk(context: _Context) -> list[ReviewHistoryRow]:
    """節・見出し・本文を順に読み、指摘と unparsed を ``context`` に積む。履歴の行を返す。"""
    lines, fenced = context.lines, context.fenced
    history: list[ReviewHistoryRow] = []
    section = _Section("")
    paragraph: list[int] = []
    table_row = 0
    index = 0
    while index < len(lines):
        line = lines[index]
        if not fenced[index] and line.startswith(("# ", "## ")):
            _flush_preamble(context, section, paragraph)
            section = _classify_section(line)
            table_row = 0
        elif not fenced[index] and line.startswith("### "):
            _flush_preamble(context, section, paragraph)
            end = _block_end(context, index + 1)
            _heading_block(context, section, index, end)
            index = end
            continue
        elif section.status is not None:
            if line.strip():
                paragraph.append(index)
            else:
                _flush_preamble(context, section, paragraph)
        elif section.history:
            table_row = _history_line(context, index, table_row, history)
        index += 1
    _flush_preamble(context, section, paragraph)
    return history


def _classify_section(line: str) -> _Section:
    """``## `` の後ろ（末尾の空白だけ除く）で節を判定する。``# `` の見出しは指摘の節にも履歴の節にもならない。"""
    if not line.startswith("## "):
        return _Section(line.removeprefix("# ").rstrip())
    name = line.removeprefix("## ").rstrip()
    if name in _ACTIVE_SECTIONS:
        return _Section(name, FindingStatus.ACTIVE, _ACTIVE_SECTIONS[name])
    if name in _CARRIED_SECTIONS:
        return _Section(name, _CARRIED_SECTIONS[name])
    return _Section(name, history=name == _HISTORY_SECTION)


def _history_line(context: _Context, index: int, table_row: int, history: list[ReviewHistoryRow]) -> int:
    """Review history 節の 1 行を読み、表の中での次の行番号（表の外なら 0）を返す。"""
    line = context.lines[index]
    if not line.startswith("|"):
        return 0
    row = _history_row(line)
    if row is not None:
        history.append(row)
    elif table_row > 0 and not _is_separator(line):
        context.note(index + 1, "unrecognized review history row")
    return table_row + 1


def _table_cells(line: str) -> list[str]:
    """両端の ``|`` を 1 つずつ除いて ``|`` で分け、各セルの前後の空白を除く。"""
    return [cell.strip() for cell in line.strip().removeprefix("|").removesuffix("|").split("|")]


def _history_row(line: str) -> ReviewHistoryRow | None:
    cells = _table_cells(line)
    if len(cells) != 3:
        return None
    reviewed_at, head, mode = cells[0], cells[1].strip("`"), cells[2]
    if not reviewed_at or not mode or not _HEAD.fullmatch(head):
        return None
    return ReviewHistoryRow(reviewed_at=reviewed_at, head=head, mode=mode)


def _is_separator(line: str) -> bool:
    return all(_TABLE_SEPARATOR.fullmatch(cell) for cell in _table_cells(line))


def _block_end(context: _Context, start: int) -> int:
    """``start`` 以降で最初のフェンス外の ``#`` / ``##`` / ``###`` 見出しの位置（無ければ行数）。"""
    for index in range(start, len(context.lines)):
        if not context.fenced[index] and context.lines[index].startswith(("# ", "## ", "### ")):
            return index
    return len(context.lines)


def _last_content(lines: Sequence[str], start: int, end: int) -> int:
    last = start
    for index in range(start, end):
        if lines[index].strip():
            last = index
    return last


def _add_unparsed(context: _Context, start: int, end: int, reason: str) -> None:
    """0 始まりの ``start``〜``end - 1`` から末尾の空行を除いた範囲を、原文なしで記録する。"""
    last = _last_content(context.lines, start, end)
    text = "\n".join(context.lines[start : last + 1])
    context.unparsed.append(
        UnparsedBlock(
            source_file=context.source_file,
            line_start=start + 1,
            line_end=last + 1,
            text_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            reason=reason,
        )
    )


def _flush_preamble(context: _Context, section: _Section, paragraph: list[int]) -> None:
    """指摘の節で最初の見出しより前にある段落を、「指摘なし」の記述でなければ unparsed にする。"""
    if not paragraph:
        return
    texts = [context.lines[index] for index in paragraph]
    if section.status is not None and not _is_no_findings_statement(texts):
        _add_unparsed(context, paragraph[0], paragraph[-1] + 1, "text outside a finding heading")
    paragraph.clear()


def _is_no_findings_statement(lines: Sequence[str]) -> bool:
    """``（該当なし）`` のような 1 行の記述か。長文や指摘コードを含む文は該当しない。"""
    if len(lines) != 1:
        return False
    text = lines[0].strip()
    return (
        len(text) <= _NO_FINDINGS_MAX_CHARS
        and _FINDING_CODE.search(text) is None
        and any(word in text for word in _NO_FINDINGS_WORDS)
    )


def _heading_block(context: _Context, section: _Section, start: int, end: int) -> None:
    match = _FINDING_HEADING.fullmatch(context.lines[start])
    status = section.status
    if status is None:
        if match is not None:
            _add_unparsed(context, start, end, "finding heading outside a finding section")
        return
    if match is None:
        _add_unparsed(context, start, end, "unrecognized finding heading")
        return
    finding = _make_finding(context, section, status, start, end, match)
    if finding is None:
        _add_unparsed(context, start, end, "finding heading without title")
        return
    context.findings.append(finding)


def _make_finding(
    context: _Context, section: _Section, status: FindingStatus, start: int, end: int, match: re.Match[str]
) -> ReviewFinding | None:
    code = match.group("code")
    title, marker, unknown_marker = _split_marker(match.group("rest").strip())
    if not title:
        return None
    heading_line = start + 1
    if unknown_marker is not None:
        context.note(heading_line, f"unknown marker 【{unknown_marker}】")
    letter_severity = _CODE_SEVERITY.get(code.split("-")[0])
    if status is FindingStatus.ACTIVE:
        severity = section.severity or Severity.UNKNOWN
        if letter_severity is not severity:
            context.note(heading_line, f"code {code} does not match section {section.name}")
    else:
        severity = letter_severity or Severity.UNKNOWN
    last = _last_content(context.lines, start, end)
    fields = _parse_fields(context, start + 1, last + 1)
    detected_head = _detected_head(context, heading_line, fields.get("検出時 HEAD"))
    finding_id = _unique_finding_id(context, heading_line, f"{context.model_name}/{status.value}/{code}")
    expected = _EXPECTED_RESOLVED if status is FindingStatus.RESOLVED else _EXPECTED_ACTIVE
    return ReviewFinding(
        finding_id=finding_id,
        finding_key=finding_key(context.repository, context.review_dir, finding_id),
        repository=context.repository,
        review_dir=context.review_dir,
        source_file=context.source_file,
        model_name=context.model_name,
        line_start=heading_line,
        line_end=last + 1,
        reviewed_head=context.header_head,
        detected_head=detected_head,
        severity=severity,
        status=status,
        code=code,
        title=title,
        marker=marker,
        body="\n".join(context.lines[start : last + 1]),
        location=fields.get("位置") or None,
        content=fields.get("内容") or None,
        evidence=fields.get("根拠") or None,
        recommendation=fields.get("推奨対応") or None,
        missing=tuple(name for name in expected if not fields.get(name)),
    )


def _split_marker(rest: str) -> tuple[str, Marker, str | None]:
    """見出し末尾のマーカを分ける。未知のマーカは題名に残し、その名前を返す。

    末尾の ``】`` と、その手前にある最後の ``】`` より後で最初の ``【`` との間をマーカとする。
    ``(?P<title>.*?)【(?P<marker>[^】]*)】`` の fullmatch と同じ結果になる（``rest`` は改行を含まない 1 行）。
    この正規表現は閉じない ``【`` が並ぶ行でバックトラックが二乗時間になるため、文字列の検索で線形時間に分ける。
    """
    if not rest.endswith("】"):
        return rest, Marker.NONE, None
    last = len(rest) - 1
    opening = rest.find("【", rest.rfind("】", 0, last) + 1, last)
    if opening < 0:
        return rest, Marker.NONE, None
    name = rest[opening + 1 : last]
    marker = _MARKERS.get(name)
    if marker is None:
        return rest, Marker.NONE, name
    return rest[:opening].strip(), marker, None


def _parse_fields(context: _Context, start: int, end: int) -> dict[str, str]:
    """フェンス外で字下げのない ``- 名前: 値`` を箇条として読み、値を使う名前だけを返す。

    空行・空白で始まる行・フェンス内の行は継続行。名前は空白を除かずに照合し、同じ名前は最初の値を採る。
    """
    lines, fenced = context.lines, context.fenced
    values: dict[str, str] = {}
    index = start
    while index < end:
        match = None if fenced[index] else _FIELD.fullmatch(lines[index])
        if match is None:
            index += 1
            continue
        bullet_line = index + 1
        name = match.group("name")
        parts = [match.group("value")]
        index += 1
        while index < end and (fenced[index] or not lines[index].strip() or lines[index].startswith((" ", "\t"))):
            parts.append(lines[index].removeprefix("  "))
            index += 1
        if name not in _KNOWN_FIELDS:
            continue
        if name in values:
            context.note(bullet_line, f"duplicate field {name}; first value kept")
            continue
        values[name] = "\n".join(parts).strip()
    return values


def _detected_head(context: _Context, heading_line: int, value: str | None) -> str | None:
    if not value:
        return None
    match = _DETECTED_HEAD.match(value)
    if match is None:
        context.note(heading_line, "unrecognized 検出時 HEAD value")
        return None
    return match.group("head")


def _unique_finding_id(context: _Context, heading_line: int, base: str) -> str:
    finding_id, suffix = base, 2
    while finding_id in context.used_ids:
        finding_id, suffix = f"{base}~{suffix}", suffix + 1
    if finding_id != base:
        context.note(heading_line, f"duplicate finding id {base}; renamed to {finding_id}")
    context.used_ids.add(finding_id)
    return finding_id
