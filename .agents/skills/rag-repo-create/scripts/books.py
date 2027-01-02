"""調査結果と、画像を見た記録（books.json）から、作成用の入力と台帳を作る。仕様は references/ の文書。"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
import tempfile
import tomllib
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

Json = dict[str, Any]
# 頁の範囲（両端を含む）。日時のような大きい番号では範囲も大きくなるので、1 頁ずつの集合に展開しない。
Span = tuple[int, int]
BOOK_KEYS = {"folder", "id", "title", "edition", "printing", "seen", "missing_on_paper"}
SEEN_KEYS = {"image", "book", "printed_pages"}
BASIS_NOTES = {
    "printed": "示した頁をすべて紙面で確かめた",
    "file_names": "一部または全部を、ファイル名の番号から推定した",
    "unknown": "ファイル名の番号と紙面の頁番号が合うと確かめられないので、番号からは推定していない",
}


class Stop(Exception):
    """止まる条件に当たった。"""


def encode(value: object, indent: int | None = 2) -> bytes:
    # UTF-8 で表せない名前（サロゲート）は \udcXX と書く。JSON の読み込みで元のパスに戻る。
    return (json.dumps(value, ensure_ascii=False, indent=indent) + "\n").encode("utf-8", "backslashreplace")


def write(path: Path, data: bytes) -> None:
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}-")
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(data)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def exists(path: Path) -> bool:
    # Path.exists は、権限などで調べられないときも「無い」と答える。取り違えないように、ほかの OSError は上に渡す。
    try:
        path.lstat()
    except FileNotFoundError, NotADirectoryError:
        return False
    return True


def load(path: Path) -> Json:
    try:
        value = json.loads(path.read_bytes())
    except (OSError, ValueError) as exc:
        raise Stop(f"読めません: {path}: {exc}") from exc
    if not isinstance(value, dict) or value.get("version") != 1:
        raise Stop(f"version が 1 の JSON ではありません: {path}")
    return value


def strings(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) and item.strip() for item in value)


# --- start ---


def may_change(request: Json) -> bool:
    """GitHub に作り始める前か。repo-create は、作成を試す直前に state.json の create を書く。"""
    if request["work_dir"] is None:
        return True
    state = Path(request["work_dir"]) / "state.json"
    try:
        if not exists(state):
            return True
        value = json.loads(state.read_bytes())
        return value["create"] is None
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise Stop(f"repo-create の記録を読めません: {state}") from exc


def start(root: Path, images: Path, system: str, repo_name: str | None, work_dir: Path | None) -> Json:
    real = str(images.resolve(strict=True))
    if not Path(real).is_dir():
        raise Stop(f"画像ディレクトリではありません: {images}")
    if not system.strip() or len(system.splitlines()) != 1:
        raise Stop("システム名は、空白だけでない 1 行で指定してください")
    if repo_name is not None and not re.fullmatch(r"[a-z0-9][a-z0-9-]*", repo_name):
        raise Stop(f"リポジトリ名は登録名にも使うので、英小文字・数字・ハイフンだけにしてください: {repo_name}")
    key = hashlib.sha256(os.fsencode(real) + b"\0" + system.encode()).hexdigest()[:16]
    setup = root.resolve() / ".setup" / key
    path = setup / "request.json"
    request: Json = {"version": 1, "images": real, "system": system, "repo_name": None, "work_dir": None}
    if exists(path):
        request = load(path)
    new_dir = None if work_dir is None else str(work_dir.resolve(strict=True))
    for field, value in (("repo_name", repo_name), ("work_dir", new_dir)):
        old = request[field]
        if value is None or value == old:
            continue
        if old is not None and not may_change(request):
            raise Stop(f"この指定では、{field} を {old} として GitHub に作り始めています: {path}")
        if field == "repo_name":
            # repo-create の作業領域は名前ごとなので、名前を変えたら作り直す。
            request["work_dir"] = None
        request[field] = value
    setup.mkdir(parents=True, exist_ok=True)
    write(path, encode(request))
    files = {name: str(setup / f"{name}.json") for name in ("request", "survey", "books")}
    return {**request, "files": files}


# --- check ---


def validate(books: Json) -> None:
    entries = books.get("books")
    if set(books) != {"version", "books"} or not isinstance(entries, list) or not entries:
        raise Stop("books.json は version と、1 冊以上の books だけを持ちます")
    for book in entries:
        if not isinstance(book, dict) or set(book) != BOOK_KEYS:
            raise Stop(f"books.json の書籍のキーは {sorted(BOOK_KEYS)} です: {book!r}")
        if not isinstance(book["id"], str) or not re.fullmatch(r"[A-Za-z0-9_-]+", book["id"]):
            raise Stop(f"書籍 ID は英数字・ハイフン・アンダースコアです: {book['id']!r}")
        if not strings(book["missing_on_paper"]) or not isinstance(book["seen"], list):
            raise Stop(f"{book['id']}: missing_on_paper は文字列の配列、seen は配列です")
        for seen in book["seen"]:
            if not isinstance(seen, dict) or set(seen) - {"sha256"} != SEEN_KEYS:
                raise Stop(f"{book['id']}: seen のキーは {sorted(SEEN_KEYS)} です: {seen!r}")
            if not isinstance(seen["image"], str) or not (seen["book"] is None or strings([seen["book"]])):
                raise Stop(f"{book['id']}: seen の image・book が文字列ではありません: {seen!r}")
            if seen["printed_pages"] is not None and not strings(seen["printed_pages"]):
                raise Stop(f"{book['id']}: printed_pages は文字列の配列か null です: {seen!r}")
    for field in ("folder", "id"):
        values = [book[field] if field == "folder" else book[field].casefold() for book in entries]
        if repeated := sorted({value for value in values if values.count(value) > 1}):
            raise Stop(f"{field} が重複しています: {repeated}")


def sync_seen(survey: Json, books: Json, dropped: list[str]) -> None:
    """見た記録を今の画像に合わせる。変わった画像・無くなった画像の記録を外し、そのパスを dropped に足す。"""
    hashes = {image["path"]: image["sha256"] for book in survey["books"] for image in book["images"]}
    for book in books["books"]:
        kept = []
        for seen in book["seen"]:
            current = hashes.get(seen["image"])
            if current is not None and seen.get("sha256", current) == current:
                kept.append({**seen, "sha256": current})
            else:
                dropped.append(seen["image"])
        book["seen"] = kept


def check(survey_path: Path, books_path: Path, books_toml: Path | None, dropped: list[str]) -> list[tuple[Json, Json]]:
    survey, books = load(survey_path), load(books_path)
    validate(books)
    sync_seen(survey, books, dropped)
    # 後の検査で止まっても、見た時点の SHA-256 を残す。残さないと、後で差し替えた画像を見たことにしてしまう。
    write(books_path, encode(books))

    surveyed = {book["folder"]: book for book in survey["books"]}
    folders = {book["folder"] for book in books["books"]}
    if folders != set(surveyed):
        raise Stop(
            f"books.json と調査結果のフォルダが違います。書いていない: {sorted(set(surveyed) - folders)}"
            f" / 調査結果に無い: {sorted(folders - set(surveyed))}"
        )
    problems: list[str] = []
    for book in books["books"]:
        source = surveyed[book["folder"]]
        seen = {entry["image"]: entry for entry in book["seen"]}
        counts = Counter(entry["image"] for entry in book["seen"])
        if repeated := [path for path, count in counts.items() if count > 1]:
            problems.append(f"{book['id']}: 同じ画像の記録が seen に複数あります。1 件にまとめてください: {repeated}")
        if strangers := sorted(set(seen) - {image["path"] for image in source["images"]}):
            problems.append(f"{book['id']}: 別のフォルダの画像が seen にあります: {strangers}")
        found: dict[str, list[str]] = {}
        for entry in book["seen"]:
            if entry["book"] is not None:
                found.setdefault(entry["book"], []).append(entry["image"])
        if set(found) - {book["id"]}:
            problems.append(f"{book['folder']}: 1 つのフォルダに複数の書籍が混ざっています: {found}")
        for group in source["to_identify"]:
            opened = [path for path in group if path in seen]
            if not any(seen[path]["book"] for path in opened) and len(opened) < min(3, len(group)):
                rest = [path for path in group if path not in seen][:3]
                problems.append(f"{book['id']}: どの書籍の画像かが未確認です。開いて seen に書いてください: {rest}")
    if books_toml is not None:
        try:
            registered = tomllib.loads(books_toml.read_text(encoding="utf-8"))["books"]
            known = {(entry["id"], entry["title"]) for entry in registered}
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise Stop(f"books.toml を読めません: {books_toml}: {exc}") from exc
        problems += [
            f"{book['id']}: 同じ id・title の書籍が {books_toml} にありません"
            for book in books["books"]
            if (book["id"], book["title"]) not in known
        ]
    if problems:
        raise Stop("\n".join(problems))
    return [(surveyed[book["folder"]], book) for book in books["books"]]


# --- prepare ---


def page_number(text: str) -> int | None:
    text = unicodedata.normalize("NFKC", text).strip()
    return int(text) if re.fullmatch(r"[0-9]+", text) else None


def page_span(text: str) -> Span | None:
    match = re.fullmatch(r"([0-9]+)(?:-([0-9]+))?", unicodedata.normalize("NFKC", text).strip())
    if match is None:
        return None
    first, last = int(match[1]), int(match[2] or match[1])
    if first > last:
        raise Stop(f"頁の範囲が逆です: {text}")
    return first, last


def merge(spans: Iterable[Span]) -> list[Span]:
    """重なる範囲と続く範囲をまとめ、昇順に並べる。"""
    result: list[Span] = []
    for first, last in sorted(spans):
        if result and first <= result[-1][1] + 1:
            result[-1] = (result[-1][0], max(result[-1][1], last))
        else:
            result.append((first, last))
    return result


def without(spans: Iterable[Span], numbers: set[int]) -> list[Span]:
    """範囲から、頁を除く。"""
    result: list[Span] = []
    for first, last in spans:
        for number in sorted(number for number in numbers if first <= number <= last):
            if first < number:
                result.append((first, number - 1))
            first = number + 1
        if first <= last:
            result.append((first, last))
    return result


def texts(spans: Iterable[Span]) -> list[str]:
    return [str(first) if first == last else f"{first}-{last}" for first, last in spans]


def missing_pages(source: Json, book: Json) -> Json:
    """渡されていない頁と、その根拠。条件は references/book-images.md の「渡されていない頁」。"""
    printed = {seen["image"]: seen["printed_pages"] for seen in book["seen"]}
    main = [image for image in source["images"] if image["series"] and image["series"] == source["main_series"]]
    readable = sorted((i for i in main if i["error"] is None), key=lambda i: (i["file_number"], i["path"]))
    confirmed = [image for image in readable if printed.get(image["path"])]
    third = math.ceil(len(readable) / 3)
    matched = (
        len(confirmed) >= max(1, min(3, len(readable)))
        and any(image in readable[:third] for image in confirmed)
        and any(image in readable[-third:] for image in confirmed)
        and all([page_number(page) for page in printed[i["path"]]] == [i["file_number"]] for i in confirmed)
        and all((image["frames"] or 1) == 1 for image in main)
    )

    on_paper: list[Span] = []
    other_pages: list[str] = []
    for text in book["missing_on_paper"]:
        span = page_span(text)
        if span is None:
            other_pages.append(text)
        else:
            on_paper.append(span)
    numbers = {page_number(page) for pages in printed.values() for page in pages or []}
    present = {number for number in numbers if number is not None}
    gaps: list[Span] = [(first, last) for first, last in source["gaps"]]
    others = {image["file_number"] for image in source["images"] if image not in main} - {None}

    upper = 0
    if matched:
        for image in reversed(readable):
            pages = printed.get(image["path"])
            if pages is None:
                raise Stop(
                    f"{book['id']}: 末尾の画像の頁番号が未確認です。開いて seen に書いてください: {image['path']}"
                )
            if pages:
                upper = image["file_number"]
                break
    # upper は主系列にある番号なので、飛びの途中には来ない。
    inferred = [(first, last) for first, last in gaps if last <= upper]
    if not matched or any(first <= number <= last for first, last in inferred for number in others):
        missing, basis, undecided = without(merge(on_paper), present), "unknown", gaps
    else:
        seen_numbers = {image["file_number"] for image in confirmed}
        between = [
            (first, last)
            for first, last in inferred
            if (first == 1 or first - 1 in seen_numbers) and last + 1 in seen_numbers
        ]
        by_paper = merge(on_paper + between)
        missing = without(merge(inferred + without(on_paper, {image["file_number"] for image in main})), present)
        proven = all(any(low <= first and last <= high for low, high in by_paper) for first, last in missing)
        basis = "printed" if missing and proven else "file_names"
        undecided = gaps[len(inferred) :]
    return {
        "missing_pages": texts(missing),
        "missing_pages_basis": basis,
        "basis_note": BASIS_NOTES[basis],
        "missing_other_pages": other_pages,
        "undecided_gaps": texts(undecided),
    }


def prepare(request_path: Path, survey_path: Path, books_path: Path, output: Path, dropped: list[str]) -> Json:
    output.unlink(missing_ok=True)
    request = load(request_path)
    entries, report = [], []
    for source, book in check(survey_path, books_path, None, dropped):
        missing = missing_pages(source, book)
        entries.append(
            {key: book[key] for key in ("id", "title", "edition", "printing")}
            | {"images": len(source["images"])}
            | {key: missing[key] for key in ("missing_pages", "missing_pages_basis")}
        )
        report.append({"id": book["id"], "title": book["title"], "images": len(source["images"]), **missing})
    write(output, encode({"version": 1, "system": request["system"], "books": entries}))
    return {"output": str(output), "books": report}


# --- ledger ---


def read_lines(path: Path, accept: Callable[[Json], bool]) -> tuple[bytes, list[Json]]:
    if not exists(path):
        return b"", []
    data = path.read_bytes()
    rows = []
    for number, line in enumerate(data.splitlines(), 1):
        try:
            row = json.loads(line)
        except ValueError as exc:
            raise Stop(f"台帳の行を読めません: {path}:{number}") from exc
        if not isinstance(row, dict) or row.get("version") != 1 or not accept(row):
            raise Stop(f"台帳の行の形が違います: {path}:{number}")
        rows.append(row)
    return data if not data or data.endswith(b"\n") else data + b"\n", rows


def new_rows(root: str, source: Json, book: Json, rows: list[Json]) -> list[Json]:
    printed = {seen["image"]: seen["printed_pages"] for seen in book["seen"]}
    known = {row["path"] for row in rows}
    used = [int(match[1]) for row in rows if (match := re.fullmatch(r"img-([0-9]+)", row["image"]))]
    number = max(used, default=0)
    result = []
    order = sorted(source["images"], key=lambda i: (i["file_number"] is None, i["file_number"] or 0, i["path"]))
    for image in order:
        path = str(Path(root) / image["path"])
        if path in known:
            continue
        number += 1
        pages = printed.get(image["path"])
        result.append(
            {
                "version": 1,
                "book": book["id"],
                "image": f"img-{number:04d}",
                "path": path,
                "sha256": image["sha256"],
                "width": image["width"],
                "height": image["height"],
                "frames": image["frames"],
                "file_number": image["file_number"],
                "printed_pages": None if pages is None else [unicodedata.normalize("NFKC", page) for page in pages],
                "kind": None,
                "state": "new",
            }
        )
    return result


def replacement(row: Json, error: str) -> Json:
    return {
        "version": 1,
        "book": row["book"],
        "image": row["image"],
        "printed_page": None,
        "level": "unreadable",
        "place": None,
        "problem": error,
        "cause": "ファイルの破損、またはコピーや変換の途中で切れた可能性",
        "impact": "high",
        "request": f"同じ頁を撮り直すか、元のデータからコピーし直した画像（元のファイル名: {Path(row['path']).name}）",
        "status": "open",
    }


def ledger(survey_path: Path, books_path: Path, books_toml: Path, output_root: Path, dropped: list[str]) -> Json:
    checked = check(survey_path, books_path, books_toml, dropped)
    survey = load(survey_path)
    requests_path = output_root / "replacements.jsonl"
    requests_data, requests = read_lines(requests_path, lambda row: {"book", "image"} <= set(row))
    requested = {(row["book"], row["image"]) for row in requests}

    writes: list[tuple[Path, bytes]] = []
    additions: list[Json] = []
    report = []
    for source, book in checked:
        path = output_root / book["id"] / "pages.jsonl"
        data, rows = read_lines(path, lambda row: {"image", "path", "sha256", "width"} <= set(row))
        if len({row["image"] for row in rows}) != len(rows):
            raise Stop(f"台帳の画像 ID が重複しています: {path}")
        added = new_rows(survey["root"], source, book, rows)
        if added:
            writes.append((path, data + b"".join(encode(row, None) for row in added)))
        errors = {str(Path(survey["root"]) / image["path"]): image["error"] for image in source["images"]}
        hashes = {str(Path(survey["root"]) / image["path"]): image["sha256"] for image in source["images"]}
        broken = [row for row in rows + added if row["width"] is None]
        additions += [
            replacement(row, errors.get(row["path"]) or "画像として読めません")
            for row in broken
            if (book["id"], row["image"]) not in requested
        ]
        report.append(
            {
                "id": book["id"],
                "title": book["title"],
                "ledger": str(path),
                "images": len(rows) + len(added),
                "added": len(added),
                "broken": [row["path"] for row in broken],
                "changed": [row["path"] for row in rows if hashes.get(row["path"], row["sha256"]) != row["sha256"]],
                "removed": [row["path"] for row in rows if row["path"] not in hashes],
                "multi_page_tiff": [image["path"] for image in source["images"] if (image["frames"] or 1) > 1],
                **{key: source[key] for key in ("duplicates", "same_content", "unnumbered")},
                **missing_pages(source, book),
            }
        )
    # 依頼が無くても一覧を作る。無いままだと、依頼が 0 件なのか、作り忘れたのかを区別できない。
    if additions or not exists(requests_path):
        writes.append((requests_path, requests_data + b"".join(encode(row, None) for row in additions)))
    for path, data in writes:
        path.parent.mkdir(parents=True, exist_ok=True)
        write(path, data)
    return {
        "books": report,
        "replacements": str(requests_path),
        "replacements_added": len(additions),
        "other_files": survey["other_files"],
        "empty_folders": survey["empty_folders"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("start", help="指定に対応する記録の場所を決める")
    command.add_argument("--root", type=Path, required=True, help="<親の main worktree>/tmp/trpg-rag")
    command.add_argument("--images", type=Path, required=True)
    command.add_argument("--system", required=True)
    command.add_argument("--repo-name")
    command.add_argument("--work-dir", type=Path)
    for name, text in (
        ("check", "止まる条件を判定する"),
        ("prepare", "作成用の入力 trpg-rag.json を書く"),
        ("ledger", "台帳と差し替え依頼の一覧を書く"),
    ):
        command = commands.add_parser(name, help=text)
        command.add_argument("--survey", type=Path, required=True)
        command.add_argument("--books", type=Path, required=True)
        if name == "prepare":
            command.add_argument("--request", type=Path, required=True)
            command.add_argument("--output", type=Path, required=True)
        else:
            command.add_argument("--books-toml", type=Path, required=name == "ledger")
        if name == "ledger":
            command.add_argument("--output-root", type=Path, required=True)
    args = parser.parse_args()
    dropped: list[str] = []
    try:
        if args.command == "start":
            result = start(args.root, args.images, args.system, args.repo_name, args.work_dir)
        elif args.command == "check":
            result = {"books": [book["id"] for _, book in check(args.survey, args.books, args.books_toml, dropped)]}
        elif args.command == "prepare":
            result = prepare(args.request, args.survey, args.books, args.output, dropped)
        else:
            result = ledger(args.survey, args.books, args.books_toml, args.output_root, dropped)
    except (Stop, OSError) as exc:
        print(exc, file=sys.stderr)
        if dropped:
            print(f"変わったか無くなったので、seen から外した画像: {dropped}", file=sys.stderr)
        return 1
    sys.stdout.buffer.write(encode(result if args.command == "start" else {**result, "dropped_seen": dropped}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
