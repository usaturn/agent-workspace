# /// script
# requires-python = ">=3.14"
# dependencies = ["pillow>=12,<13"]
# ///
"""画像を調べる（survey）。エージェントが見るための縮小表示を作る（view）。仕様は references/book-images.md。"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import io
import json
import os
import re
import stat
import sys
import tempfile
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

SUFFIXES = {".png", ".webp", ".jpg", ".jpeg", ".tif", ".tiff"}
FORMATS = ("PNG", "WEBP", "JPEG", "TIFF")
CANDIDATES = 5


class Stop(Exception):
    """止まる条件に当たった。"""


@dataclass
class Page:
    path: str
    sha256: str
    width: int | None
    height: int | None
    frames: int | None
    error: str | None
    file_number: int | None = None
    series: str | None = None


def pillow() -> Any:
    image: Any = importlib.import_module("PIL.Image")
    # 大判のスキャンを、画素数の上限で壊れた画像と取り違えない。
    image.MAX_IMAGE_PIXELS = None
    return image


def inspect(root: Path, relative: str) -> Page:
    # 読めないファイルは壊れた画像ではないので、OSError のまま上に渡して止める。
    data = (root / relative).read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    try:
        with pillow().open(io.BytesIO(data), formats=FORMATS) as image:
            frames = image.n_frames if image.format == "TIFF" else 1
            width, height = image.size
            for frame in range(frames):
                image.seek(frame)
                image.load()
    except MemoryError:
        raise
    except Exception as exc:  # noqa: BLE001 - 壊れ方ごとに Pillow の例外の型が違う
        # 形式を認識できないときの例外の文は、メモリ上の番地を含むので使わない。
        detail = (
            type(exc).__name__ if type(exc).__name__ == "UnidentifiedImageError" else f"{type(exc).__name__}: {exc}"
        )
        reason = f"画像として読めません（{detail}）" if data else "ファイルが空です"
        return Page(relative, digest, None, None, None, " ".join(reason.split()))
    return Page(relative, digest, width, height, frames, None)


def is_file(path: Path) -> bool:
    # Path.exists・is_file は、権限などで調べられないときも「無い」と答える。切れた symlink だけを除き、ほかは止める。
    try:
        return stat.S_ISREG(path.stat().st_mode)
    except FileNotFoundError:
        return False


def walk(root: Path) -> tuple[dict[str, list[str]], list[str], list[str]]:
    def fail(error: OSError) -> None:
        raise error

    folders: dict[str, list[str]] = {}
    others: list[str] = []
    empty: list[str] = []
    for current, directories, files in os.walk(root, onerror=fail):
        directories.sort()
        base = Path(current)
        folder = base.relative_to(root).as_posix()
        if not directories and not files:
            empty.append(folder)
        others += [(base / name).relative_to(root).as_posix() for name in directories if (base / name).is_symlink()]
        for name in sorted(files):
            path = base / name
            relative = path.relative_to(root).as_posix()
            if is_file(path) and not name.startswith(".") and path.suffix.lower() in SUFFIXES:
                folders.setdefault(folder, []).append(relative)
            else:
                others.append(relative)
    return folders, others, empty


def split_name(relative: str) -> tuple[tuple[str, ...], tuple[int, ...]]:
    parts = re.split(r"([0-9]+)", unicodedata.normalize("NFKC", Path(relative).stem).casefold())
    return tuple(parts[::2]), tuple(int(number) for number in parts[1::2])


def read_numbers(pages: list[Page]) -> str | None:
    """各画像の番号と系列を決め、主系列の名前を返す。"""
    names = {page.path: split_name(page.path) for page in pages}
    shapes: dict[tuple[str, ...], list[Page]] = defaultdict(list)
    for page in pages:
        shapes[names[page.path][0]].append(page)

    members: dict[str, list[Page]] = defaultdict(list)
    layouts: dict[str, tuple[int, list[int]]] = {}
    for texts, group in shapes.items():
        if len(group) < 2 or len(texts) < 2:
            continue
        columns = list(zip(*(names[page.path][1] for page in group), strict=True))
        position = max(
            range(len(columns)),
            key=lambda index: (len(set(columns[index])), min(columns[index]) - max(columns[index]), index),
        )
        keys = [
            index for index, values in enumerate(columns) if index != position and len(set(values)) * 2 <= len(group)
        ]
        # 名前にある # と * を、位置を表す # と * と区別する。区別しないと、別の系列が同じ名前になって混ざる。
        literals = [re.sub(r"[#*\\]", r"\\\g<0>", text) for text in texts]
        for page in group:
            numbers = names[page.path][1]
            label = literals[0]
            for index, text in enumerate(literals[1:]):
                label += ("#" if index == position else str(numbers[index]) if index in keys else "*") + text
            page.file_number, page.series = numbers[position], label
            members[label].append(page)
            layouts[label] = (position, keys)
    if not members:
        return None

    main = min(members, key=lambda label: (-len(members[label]), label))
    position, keys = layouts[main]
    texts, numbers = names[members[main][0].path]
    for page in pages:
        other_texts, other_numbers = names[page.path]
        if (
            page.series is None
            and len(other_numbers) > position
            and other_texts[: position + 1] == texts[: position + 1]
            and all(other_numbers[index] == numbers[index] for index in keys if index < position)
        ):
            page.file_number, page.series = other_numbers[position], main
    return main


def ranges(numbers: Iterable[int]) -> list[list[int]]:
    result: list[list[int]] = []
    for number in sorted(set(numbers)):
        if result and result[-1][1] == number - 1:
            result[-1][1] = number
        else:
            result.append([number, number])
    return result


def gaps(numbers: Iterable[int]) -> list[list[int]]:
    result, expected = [], 1
    for first, last in ranges(number for number in numbers if number > 0):
        if first > expected:
            result.append([expected, first - 1])
        expected = last + 1
    return result


def to_identify(series: dict[str, list[Page]]) -> list[list[str]]:
    """どの書籍かを確かめる画像の組。組ごとの条件は books.py の check が判定する。"""
    groups: list[list[str]] = []
    large = [pages for pages in series.values() if len(pages) >= 2]
    if len(large) >= 2:
        groups += [[page.path for page in pages if page.error is None] for pages in large]
    for pages in series.values():
        contents: dict[int, dict[str, Page]] = defaultdict(dict)
        for page in pages:
            assert page.file_number is not None
            contents[page.file_number].setdefault(page.sha256, page)
        repeated = [number for number, different in contents.items() if len(different) >= 2]
        for first, last in ranges(repeated):
            opened = [
                [page.path for page in contents[number].values() if page.error is None]
                for number in range(first, last + 1)
            ]
            groups += [[path] for path in next((paths for paths in opened if len(paths) >= 2), opened[0])]
    return [group for group in groups if group]


def repeated_numbers(pages: list[Page]) -> list[int]:
    counts = Counter(page.file_number for page in pages if page.file_number is not None)
    return [number for number, count in counts.items() if count > 1]


def survey_book(folder: str, pages: list[Page]) -> dict[str, object]:
    main = read_numbers(pages)
    series: dict[str, list[Page]] = defaultdict(list)
    same: dict[str, list[str]] = defaultdict(list)
    for page in pages:
        same[page.sha256].append(page.path)
        if page.series is not None:
            series[page.series].append(page)
    main_pages = sorted(series[main], key=lambda page: (page.file_number or 0, page.path)) if main else []
    readable = [page.path for page in main_pages if page.error is None] or [
        page.path for page in pages if page.error is None
    ]
    step = (len(readable) - 1) / (CANDIDATES - 1)
    numbers = [page.file_number for page in main_pages if page.file_number is not None]
    return {
        "folder": folder,
        "main_series": main,
        "series": {label: len(members) for label, members in sorted(series.items())},
        "gaps": gaps(numbers),
        "duplicates": {
            label: repeated
            for label, members in sorted(series.items())
            if (repeated := ranges(repeated_numbers(members)))
        },
        "unnumbered": [page.path for page in pages if page.file_number is None],
        "same_content": [paths for paths in same.values() if len(paths) > 1],
        "broken": [page.path for page in pages if page.error is not None],
        "check_pages": sorted({readable[round(index * step)] for index in range(CANDIDATES)}, key=readable.index),
        "to_identify": to_identify(series),
        "images": [asdict(page) for page in pages],
    }


def survey(root: Path) -> dict[str, object]:
    folders, others, empty = walk(root)
    if not folders:
        raise Stop(f"画像がありません: {root}")
    books, unreadable = [], []
    with ThreadPoolExecutor() as pool:
        for folder, names in folders.items():
            pages = list(pool.map(lambda name: inspect(root, name), names))
            if all(page.error is not None for page in pages):
                unreadable += [f"{page.path}: {page.error}" for page in pages]
            else:
                books.append(survey_book(folder, pages))
    if unreadable:
        raise Stop("読める画像が 1 枚も無いフォルダがあります:\n" + "\n".join(unreadable))
    return {"version": 1, "root": str(root), "books": books, "other_files": others, "empty_folders": empty}


def encode(value: object) -> bytes:
    # UTF-8 で表せない名前（サロゲート）は \udcXX と書く。JSON の読み込みで元のパスに戻る。
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8", "backslashreplace")


def write(path: Path, data: bytes) -> None:
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}-")
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(data)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def eight_bits(image: Any) -> Any:
    """8 ビットを超える階調を 0〜255 に縮める。convert だけでは、255 を超える値がすべて白になる。"""
    if image.mode.startswith("I;16"):
        # 値の範囲はビット数で決まる。12 ビットの TIFF もこのモードで開く。
        top = (1 << (image.tag_v2[258][0] if image.format == "TIFF" else 16)) - 1
        table = [round(min(value, top) * 255 / top) for value in range(1 << 16)]
        if "transparency" in image.info:
            table[image.info["transparency"]] = 255
        gray = image.convert("I").point(table, "L")
        gray.info.pop("transparency", None)
        return gray
    if image.mode in ("I", "F"):
        # 値の範囲が形式から決まらないので、画素の最小を黒、最大を白にする。
        low, high = image.getextrema()
        scale = 255 / ((high - low) or 1)
        return image.point(lambda value: value * scale - low * scale).convert("L")
    return image


def view(source: Path, output: Path, frame: int, side: int) -> None:
    with pillow().open(source, formats=FORMATS) as image:
        image.seek(frame)
        small = eight_bits(image)
        # RGB への変換は透過を捨て、透明な所の下の色（多くは黒）を出すので、白い背景に重ねる。
        small = small.convert("RGBA" if small.has_transparency_data else "RGB")
        small.thumbnail((side, side))
        if small.mode == "RGBA":
            white = pillow().new("RGBA", small.size, "white")
            small = pillow().alpha_composite(white, small).convert("RGB")
        small.save(output, format="PNG")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("survey", help="画像を調べて JSON に書く")
    command.add_argument("images", type=Path)
    command.add_argument("--output", type=Path, required=True)
    command = commands.add_parser("view", help="1 枚を縮小した PNG を作る")
    command.add_argument("image", type=Path)
    command.add_argument("--output", type=Path, required=True)
    command.add_argument("--frame", type=int, default=0, help="TIFF の頁（0 から）")
    command.add_argument("--max-side", type=int, default=1600)
    args = parser.parse_args()
    try:
        if args.command == "view":
            view(args.image, args.output, args.frame, args.max_side)
            return 0
        args.output.unlink(missing_ok=True)
        result = survey(args.images.resolve(strict=True))
        write(args.output, encode(result))
    except (Stop, OSError, EOFError) as exc:
        print(exc, file=sys.stderr)
        return 1
    books = result["books"]
    assert isinstance(books, list)
    summary = [{key: value for key, value in book.items() if key != "images"} for book in books]
    sys.stdout.buffer.write(encode({**result, "books": summary}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
