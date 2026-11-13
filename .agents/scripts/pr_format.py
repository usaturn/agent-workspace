"""PR v1 の純粋変換とローカル CLI。仕様は .agents/pr-format.md。"""

import argparse
import json
import os
import re
import string
import sys
import tempfile
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

if TYPE_CHECKING:
    # .agents は配布packageでない。型検査では隣接モジュールを相対解決する。
    from .issue_format import scan_lines
    from .pr_format_models import Check, PRInput, Snapshot, freshness
else:
    from issue_format import scan_lines
    from pr_format_models import Check, PRInput, Snapshot, freshness

BODY_LIMIT = 65536
VISIBLE_START = "<!-- pr-format:visible:start:v1 -->"
VISIBLE_END = "<!-- pr-format:visible:end:v1 -->"
JSON_START = "<!-- pr-format:v1"
_HEADINGS = ("変更の要点", "検証結果", "レビューの焦点・残件")
_MARKERS = (VISIBLE_START, VISIBLE_END, JSON_START)
_CANDIDATE = re.compile(r"^[ \t]*<!--[ \t]*pr-format:")
_COMMENT_END = re.compile(r"-->|--!>")
_QUOTE_PREFIX = re.compile(r"^ {0,3}> ?")
_LIST_PREFIX = re.compile(r"^ {0,3}(?:[-*+]|[0-9]{1,9}[.)])(?: {1,4}(?=\S)| |$)")
_KIND_ORDER = {"acceptance": 0, "formal": 1, "other": 2}
# HTML block の開始は段落を中断する。コードスパンを次の block まで伸ばさない。
_HTML_BLOCK = (
    r"</?(?:address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|dd|details|"
    r"dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|form|frame|frameset|h[1-6]|head|header|hr|"
    r"html|iframe|legend|li|link|main|menu|menuitem|nav|noframes|ol|optgroup|option|p|param|search|section|"
    r"summary|table|tbody|td|tfoot|th|thead|title|tr|track|ul|pre|script|style|textarea)(?=[ \t\r\n\f/>]|$)"
)
_RAW_HTML = re.compile(
    _HTML_BLOCK
    + r"|<\?|<!(?-i:[A-Z])|<!\[CDATA\["
    + r"|</?[A-Za-z][A-Za-z0-9-]*(?:[ \t\r\n\f]+[A-Za-z_:][A-Za-z0-9_.:-]*"
    + r"(?:[ \t\r\n\f]*=[ \t\r\n\f]*(?:[^\s\"'=<>`]+|'[^']*'|\"[^\"]*\"))?)*[ \t\r\n\f]*/?>",
    re.IGNORECASE,
)
_INLINE_BREAK = re.compile(
    r"^[ \t]*$|^ {0,3}(?:#{1,6}(?:[ \t]|$)|>|[-*+](?:[ \t]|$)|[0-9]{1,9}[.)][ \t]|"
    r"`{3,}|~{3,}|(?:=+|-+)[ \t]*$|<!--|<\?|<!(?-i:[A-Z])|<!\[CDATA\[|" + _HTML_BLOCK + r")",
    re.IGNORECASE,
)


class FormatError(ValueError):
    """CLI で reason code を伴って報告する、公開・集計前の拒否。"""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise FormatError("invalid_json", f"JSON キーが重複しています: {key}")
        result[key] = value
    return result


def _reject_constant(value: str) -> Any:
    raise FormatError("invalid_json", f"JSON でない定数です: {value}")


def parse_json(text: str) -> Any:
    """重複キーの後勝ちや非 JSON 定数を受け付けない。"""
    try:
        return json.loads(text, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    except (ValueError, RecursionError) as error:
        if isinstance(error, FormatError):
            raise
        raise FormatError("invalid_json", str(error)) from error


def _text(value: str) -> str:
    # HTML と Markdown の構文文字を文字参照にし、改行にも空の行を作らない。
    # <pre> / code fence は使わないので、閉じ記号を含む入力にも依存しない。
    escaped = "".join(f"&#{ord(char)};" if char in string.punctuation or char == "\r" else char for char in value)
    return escaped.replace("\n", "<br>\n")


def _paragraph(label: str, value: str | None) -> str:
    return f"<p>{label}: {_text(value) if value is not None else 'なし'}</p>\n\n"


def _ref(repository: str, number: int, own: str) -> str:
    return f"#{number}" if repository.lower() == own.lower() else f"{repository}#{number}"


def _head_relation(check: Check, observed: str | None) -> str:
    reference = f"本文作成時に観測したHEAD {observed or '不明'}"
    relation = freshness(check.head, observed)
    if relation == "current":
        if check.status not in ("passed", "failed"):
            return f"{reference}とHEADは一致するが、判定 {check.status} は実行済みを示さない"
        return f"{reference}と実測HEADが一致（この検証をそのSHAで実行した記録）"
    if relation == "stale":
        return f"{reference}と実測HEADが異なる（その観測HEADでは未検証）"
    return f"{reference}との一致不明（短縮または不明のHEADから一致を推測しない）"


def visible(data: PRInput) -> str:
    """v1 の正規描画。変更時は過去の v1 の検査への影響も扱うこと。"""
    parts = [VISIBLE_START + "\n\n", f"## {_HEADINGS[0]}\n\n", _paragraph("変更後の挙動", data.summary)]
    parts.append(_paragraph("タイトル", data.title))
    for issue in data.issues:
        relation = "Closes" if issue.relation == "closes" else "Refs"
        # 関係行は GitHub が解釈できる通常の Markdown。repo と番号は検証済み。
        parts.append(f"{relation} {_ref(issue.repository, issue.number, data.repository)}\n\n")
    parts.extend(
        [f"## {_HEADINGS[1]}\n\n", _paragraph("比較の基準", f"本文作成時に観測したHEAD {data.current_head or '不明'}")]
    )
    for index, check in enumerate(sorted(data.checks, key=lambda item: _KIND_ORDER[item.kind]), 1):
        parts.append(f"### 検証 {index} ({check.kind})\n\n")
        for label, value in (
            ("ID", check.id),
            ("対象・受け入れ条件", check.target),
            (
                "関係Issue",
                " / ".join(_ref(issue.repository, issue.number, data.repository) for issue in check.issues) or None,
            ),
            ("判定", check.status),
            ("結果", check.result),
            ("根拠", check.evidence),
            ("実測HEAD", check.head or "不明"),
            ("HEAD不明理由", check.head_unknown_reason),
            ("HEADの関係", _head_relation(check, data.current_head)),
            ("未実施・適用外の理由", check.reason),
            ("次の確認方法・時期", check.next_step),
        ):
            parts.append(_paragraph(label, value))
    parts.append(f"## {_HEADINGS[2]}\n\n")
    for item in data.remaining:
        for label, value in (
            ("判断・未確認・持ち越し", item.description),
            ("未確認理由", item.reason),
            ("次の確認方法・時期", item.next_step),
            ("根拠", item.evidence),
            ("発見HEAD", item.head),
            ("追跡先", item.tracking),
        ):
            parts.append(_paragraph(label, value))
    pending = [check for check in data.checks if check.status == "not_run"]
    for check in pending:
        parts.extend(
            [
                _paragraph("未実施の確認", check.target),
                _paragraph("未実施理由", check.reason),
                _paragraph("次の確認方法・時期", check.next_step),
            ]
        )
    if not data.remaining and not pending:
        parts.append("残件なし。\n\n")
    parts.extend(
        [
            "<details>\n<summary>設計判断・実行記録</summary>\n\n",
            _paragraph("記録", data.details),
            "</details>\n\n",
            VISIBLE_END + "\n",
        ]
    )
    return "".join(parts)


def _metadata(data: PRInput) -> str:
    payload = json.dumps(data.model_dump(), ensure_ascii=False, indent=2, allow_nan=False)
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e")
    return f"{JSON_START}\n{payload}\n-->\n"


@dataclass(frozen=True)
class _Ranges:
    visible_start: int
    visible_end: int  # 末尾の LF まで、この範囲が所有する
    json_start: int
    json_end: int  # あれば末尾の LF も所有する
    payload: str


def _ranges(body: str) -> _Ranges:
    # 位置・raw は元本文から採り、コメント/コードの文脈だけ PR 側で解釈する。
    candidates = [
        line
        for line, outside in zip(scan_lines(body), _manual_lines(body, keep_markers=True), strict=True)
        if _CANDIDATE.match(line.text) and _CANDIDATE.match(outside)
    ]
    if not candidates:
        raise FormatError("legacy_body", "v1 ブロックの無い本文は自動変換しません")
    for line in candidates:
        version = re.search(r":v([0-9]+)", line.text)
        if version is not None and version[1] != "1":
            raise FormatError("unknown_version", f"未対応の版です: {version[0]}")
        if line.text not in _MARKERS:
            raise FormatError("boundary_invalid", f"境界行が不正です: line {line.number}")
    if len(candidates) != 3 or tuple(line.text for line in candidates) != _MARKERS:
        raise FormatError("boundary_invalid", "境界の欠落・重複・順序違いがあります")
    first, last, metadata = candidates
    close = _COMMENT_END.search(body, metadata.start + len(metadata.raw))
    if close is None:
        raise FormatError("invalid_json", "末尾 JSON コメントが閉じていません")
    if close[0] != "-->" or body[body.rfind("\n", 0, close.start()) + 1 : close.start()] not in ("", "\r"):
        raise FormatError("invalid_json", "JSON コメントが途中で閉じています")
    end = close.end()
    if body[end : end + 2] == "\r\n":
        end += 2
    elif body[end : end + 1] == "\n":
        end += 1
    elif end != len(body):
        raise FormatError("boundary_invalid", "JSON 終端の後は改行が必要です")
    payload = body[metadata.start + len(metadata.raw) + 1 : close.start()]
    if "<" in payload or ">" in payload:
        raise FormatError("invalid_json", "埋込 JSON の < と > は unicode escape が必要です")
    return _Ranges(first.start, last.start + len(last.raw) + 1, metadata.start, end, payload)


def _paragraph_tail(lines: list[str], index: int, containers: list[int | None]) -> Iterator[str]:
    """コードスパン等の閉じは、同じコンテナ・段落内でだけ先読みする。"""
    for number in range(index + 1, len(lines)):
        line = lines[number].removesuffix("\r").expandtabs(4)
        for indent in containers:
            if indent is None:
                quote = _QUOTE_PREFIX.match(line)
                if quote is None:
                    return
                line = line[quote.end() :]
            elif line.startswith(" " * indent):
                line = line[indent:]
            else:
                return
        if _INLINE_BREAK.match(line):
            return
        yield line


@dataclass
class _InlineContext:
    comment: bool = False
    code: re.Pattern[str] | None = None
    html: bool = False
    quote: str | None = None

    def mask(self, line: str, lines: list[str], index: int, containers: list[int | None]) -> str:
        """コメントは空白、対応するコードスパン・エスケープは構文を持たない文字にする。"""
        result: list[str] = []
        position = 0
        while position < len(line):
            fill = "x"  # コード/escapeだけの段落も setext 見出しの本文になり得る。
            if self.comment:
                fill = " "
                close = _COMMENT_END.search(line, position)
                end = close.end() if close is not None else len(line)
                self.comment = close is None
            elif self.code is not None:
                close = self.code.search(line, position)
                end = close.end() if close is not None else len(line)
                if close is not None:
                    self.code = None
            elif self.html:
                # 複数行タグの属性中でも、コメント/コードの字句を解釈しない。
                char = line[position]
                if self.quote is not None:
                    if char == self.quote:
                        self.quote = None
                elif char in "\"'":
                    self.quote = char
                elif char == ">":
                    self.html = False
                result.append(char)
                position += 1
                continue
            elif line[position] == "\\" and position + 1 < len(line) and line[position + 1] in string.punctuation:
                end = position + 2
            elif line.startswith("<!--", position):
                self.comment = True
                continue
            elif tag := _RAW_HTML.match(line, position):
                # タグの属性中の backtick をコードスパンとして除去しない。
                result.append(tag[0])
                position = tag.end()
                continue
            elif re.match(r"</?[A-Za-z][A-Za-z0-9-]*(?:[ \t]|$)", line[position:]):
                paragraph = "\n".join([line[position:], *_paragraph_tail(lines, index, containers)])
                if _RAW_HTML.match(paragraph):
                    self.html = True
                    continue
                result.append(line[position])
                position += 1
                continue
            elif ticks := re.match(r"`+", line[position:]):
                end = position + ticks.end()
                closer = re.compile(r"(?<!`)" + re.escape(ticks[0]) + r"(?!`)")
                found = closer.search(line, end) is not None
                if not found:
                    for following in _paragraph_tail(lines, index, containers):
                        if closer.search(following) is not None:
                            found = True
                            break
                if found:
                    self.code = closer
                else:
                    result.append(line[position:end])
                    position = end
                    continue
            else:
                result.append(line[position])
                position += 1
                continue
            result.append(fill * (end - position))
            position = end
        return "".join(result)


def _manual_lines(text: str, *, keep_markers: bool = False) -> list[str]:
    """1入力行につき1要素で、コメント・コード・コンテナを除いた内容を返す。

    フェンスが先ならコメント文字列はコード、コメントが先ならフェンス文字列は非表示。
    囲みの開始・終了条件は共通 scanner に任せ、元本文の位置やバイトは変更しない。
    """
    # None は引用、それ以外はリスト内容までの字下げ幅（親コンテナからの相対値）。
    containers: list[int | None] = []
    opening: str | None = None
    outside: list[str] = []
    inline = _InlineContext()
    lines = text.split("\n")
    for line_index, raw in enumerate(lines):
        line = raw.removesuffix("\r").expandtabs(4)
        separator = ""
        for index, indent in enumerate(containers):
            if indent is None:
                quote = _QUOTE_PREFIX.match(line)
                if quote is not None:
                    line = line[quote.end() :]
                    continue
            elif not line.strip() or line.startswith(" " * indent):
                line = line[indent:]
                continue
            # 継続しないコンテナと、その内部の囲みを終了する。
            containers = containers[:index]
            opening = None
            if inline.comment:
                raise FormatError("unsafe_manual_context", "手書きコンテナ内のコメントが閉じていません")
            inline.code = None
            separator = "\n"  # 別コンテナの段落と setext 下線を結び付けない。
            break
        if opening is not None:
            # 最後の空行の状態から、共通 scanner が閉じを認識したかを読む。
            if not scan_lines(opening + "\n" + line + "\n")[-1].in_fence:
                opening = None
            outside.append("")
            continue
        container_count = len(containers)
        while not inline.comment:
            if quote := _QUOTE_PREFIX.match(line):
                containers.append(None)
                line = line[quote.end() :]
            elif item := _LIST_PREFIX.match(line):
                # 空の項目にも、継続内容にはリスト記号後の1空白が必要。
                containers.append(item.end() if item[0].endswith(" ") else item.end() + 1)
                line = line[item.end() :]
            else:
                break
        if len(containers) != container_count:
            inline.code = None
            separator = "\n"
        if not inline.comment and scan_lines(line + "\n")[-1].in_fence:
            opening = line
            inline.code = None
            outside.append("")
        elif keep_markers and not inline.comment and _CANDIDATE.match(raw):
            # 生成域の境界コメント自体は消さない。外側のコメント内ならこの分岐に来ない。
            inline.code = None
            outside.append(raw.removesuffix("\r"))
        else:
            in_comment = inline.comment
            if not in_comment and re.match(r"^ {0,3}<!--", line):
                # 行頭コメントは HTML block として前の段落を中断する。
                separator = "\n"
            masked = inline.mask(line, lines, line_index, containers)
            if not line.strip() and not in_comment:
                masked = ""  # 実際の空行と、コメントで見えないだけの行を区別する。
            elif not masked:
                masked = " "
            outside.append(separator + masked)
    if inline.comment:
        raise FormatError("unsafe_manual_context", "手書き領域のコメントが閉じていません")
    return outside


def _manual_context(text: str, *, before: bool = False) -> None:
    """コード例を除外し、生成域を隠す HTML や先行 H2 を拒否する。

    任意 HTML の表示を推測せず、手書き領域の raw HTML は閉じたコメント以外を扱わない。
    """
    outside = "\n".join(_manual_lines(text))
    if _RAW_HTML.search(outside):
        raise FormatError("unsafe_manual_context", "手書き領域の raw HTML・未閉鎖コメントは生成域を隠す恐れがあります")
    if before:
        previous = ""
        for line in outside.split("\n"):
            if line and not line.strip():
                # インラインコメント内の改行は setext 見出しの段落を切らない。
                continue
            if re.match(r"^ {0,3}##(?:[ \t]+|$)", line) or (
                previous.strip() and re.fullmatch(r" {0,3}-+[ \t]*", line)
            ):
                raise FormatError("heading_order", "生成域より前にレベル2見出しを置けません")
            previous = line


def _inspect(body: str, *, allow_json_suffix: bool = False) -> tuple[PRInput, _Ranges]:
    if len(body) > BODY_LIMIT:
        raise FormatError("body_too_long", "本文が GitHub の65536文字上限を超えています")
    ranges = _ranges(body)
    payload = parse_json(ranges.payload)
    try:
        data = PRInput.model_validate(payload)
    except ValidationError as error:
        raise FormatError("invalid_data", str(error)) from error
    if body[ranges.visible_start : ranges.visible_end].replace("\r\n", "\n") != visible(data):
        raise FormatError("display_mismatch", "可視範囲が埋込データの正規描画と一致しません。手編集を確認してください")
    _manual_context(body[: ranges.visible_start], before=True)
    _manual_context(body[ranges.visible_end : ranges.json_start] + body[ranges.json_end :])
    if not allow_json_suffix and body[ranges.json_end :].strip():
        raise FormatError(
            "json_not_terminal", "JSON ブロックは本文の末尾に置いてください（renderで追記を保全して移動できます）"
        )
    return data, ranges


def check_body(
    body: str, *, head: str | None = None, title: str | None = None, allow_json_suffix: bool = False
) -> PRInput:
    data, _ = _inspect(body, allow_json_suffix=allow_json_suffix)
    if head is not None:
        # CLI と Python API の両方で完全 SHA を要求する。
        if re.fullmatch(r"[0-9a-fA-F]{40}", head) is None:
            raise FormatError("invalid_head", "観測HEADは完全40桁のSHAで指定してください")
        if data.current_head is None or data.current_head.lower() != head.lower():
            raise FormatError(
                "head_changed", "本文作成時の観測HEADが異なるか不明です。最新の入力で再renderしてください"
            )
    if title is not None and (not title.strip() or title != data.title):
        raise FormatError("title_mismatch", "提示タイトルが空か、埋込タイトルと一致しません")
    return data


def render(data: PRInput, *, existing: str | None = None) -> str:
    generated = visible(data)
    metadata = _metadata(data)
    if existing is None:
        result = generated + "\n" + metadata
    else:
        _, ranges = _inspect(existing, allow_json_suffix=True)
        # 2つの所有範囲以外は、改行を含めて削除も正規化もしない。
        preserved = (
            existing[: ranges.visible_start]
            + generated
            + existing[ranges.visible_end : ranges.json_start]
            + existing[ranges.json_end :]
        )
        # 改行無しの末尾追記も内容を変えず保持し、境界を独立した行へ戻す。
        # 挿入したLFは次回から領域外として保全され、追加し続けない。
        result = preserved + ("" if preserved.endswith("\n") else "\n") + metadata
    if check_body(result) != data:
        raise FormatError("round_trip_failed", "生成した本文を同じ入力に戻せませんでした")
    return result


def observation(data: PRInput, head: str | None) -> dict[str, Any]:
    """check の無指定 HEAD を、本文の保存済み観測で代用しない。"""
    return {
        "valid": True,
        "body_current_head": data.current_head,
        "observed_head": head,
        "checks": [
            dict(id=check.id, status=check.status, freshness=freshness(check.head, head)) for check in data.checks
        ],
    }


def extract_snapshots(values: Sequence[Any]) -> list[dict[str, Any]]:
    """全件が有効な場合だけ返す。PR番号は保存済み snapshot からだけ採用する。"""
    records: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for index, value in enumerate(values, 1):
        try:
            snapshot = Snapshot.model_validate(value)
        except ValidationError as error:
            raise FormatError("invalid_snapshot", f"snapshot {index}: {error}") from error
        if snapshot.key in seen:
            raise FormatError("duplicate_pr", f"snapshot {index}: 同じ repository+number が複数あります")
        seen.add(snapshot.key)
        try:
            data = check_body(snapshot.body)
        except FormatError as error:
            raise FormatError(
                error.code, f"snapshot {index} ({snapshot.repository}#{snapshot.number}): {error}"
            ) from error
        if data.repository.lower() != snapshot.repository.lower():
            raise FormatError("repository_mismatch", f"snapshot {index}: repository が埋込データと異なります")
        record = data.model_dump()
        record.update(number=snapshot.number, body_current_head=data.current_head, current_head=snapshot.current_head)
        record["checks"] = [
            dict(check.model_dump(), freshness=freshness(check.head, snapshot.current_head)) for check in data.checks
        ]
        records.append(record)
    return records


def _read(path: Path) -> str:
    # read_text の universal newline で手書き領域の CRLF を失わない。
    return path.read_bytes().decode("utf-8")


def _write(path: Path, content: str) -> None:
    # 全変換・検査後だけ書く。書込中の失敗でも以前の output を残す。
    temporary: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False
        ) as file:
            temporary = file.name
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            Path(temporary).unlink(missing_ok=True)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    render_parser = commands.add_parser("render")
    render_parser.add_argument("--input", type=Path, required=True)
    render_parser.add_argument("--existing", type=Path)
    render_parser.add_argument("--output", type=Path, required=True)
    check_parser = commands.add_parser("check")
    check_parser.add_argument("--body", type=Path, required=True)
    check_parser.add_argument("--head")
    check_parser.add_argument("--title")
    extract_parser = commands.add_parser("extract")
    extract_parser.add_argument("--input", type=Path, required=True)
    extract_parser.add_argument("--output", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "render":
            data = PRInput.model_validate(parse_json(_read(args.input)))
            body = render(data, existing=_read(args.existing) if args.existing is not None else None)
            _write(args.output, body)
        elif args.command == "check":
            data = check_body(_read(args.body), head=args.head, title=args.title)
            print(json.dumps(observation(data, args.head), ensure_ascii=False))
        else:
            values: list[Any] = []
            for line_number, line in enumerate(_read(args.input).split("\n"), 1):
                if not line.strip():
                    continue
                try:
                    values.append(parse_json(line))
                except FormatError as error:
                    raise FormatError(error.code, f"line {line_number}: {error}") from error
            records = extract_snapshots(values)
            _write(
                args.output,
                "".join(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n" for record in records),
            )
        return 0
    except FormatError as error:
        print(json.dumps({"code": error.code, "message": str(error)}, ensure_ascii=False), file=sys.stderr)
    except ValidationError as error:
        print(json.dumps({"code": "invalid_data", "message": str(error)}, ensure_ascii=False), file=sys.stderr)
    except (OSError, UnicodeError) as error:
        print(json.dumps({"code": "io_error", "message": str(error)}, ensure_ascii=False), file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
