"""books.toml と game.toml の形を検査する。"""

import re
import sys
import tomllib
import unicodedata
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import cast

PAGES = re.compile(r"([0-9]+)(?:-([0-9]+))?")
BASES = ("printed", "file_names", "unknown")
POLICIES = ("full_text", "separate_gm", "external_ocr")


def _table(value: object) -> Mapping[str, object] | None:
    # TOML と JSON のキーは文字列に限られる。
    return cast("Mapping[str, object]", value) if isinstance(value, dict) else None


def _text_error(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return "空白だけでない文字列にしてください"
    if any(unicodedata.category(char) in {"Cc", "Cs", "Zl", "Zp"} for char in value):
        return "改行・制御文字・不正な文字を含められません"
    return None


def _pages_error(value: object) -> str | None:
    if not isinstance(value, list):
        return "配列にしてください"
    for page in cast("list[object]", value):
        match = PAGES.fullmatch(page) if isinstance(page, str) else None
        if match is None or (match[2] is not None and int(match[1]) > int(match[2])):
            return f'"57" か "1-8" の形にしてください: {page!r}'
    return None


def check_books(data: Mapping[str, object]) -> list[str]:
    """books.toml の内容のエラーを返す。"""
    errors: list[str] = []
    if type(data.get("version")) is not int or data["version"] != 1:
        errors.append("version は 1 にしてください")
    books = data.get("books")
    if not isinstance(books, list) or not books:
        return [*errors, "books に書籍を 1 冊以上書いてください"]
    seen: set[str] = set()
    for number, item in enumerate(cast("list[object]", books), 1):
        where = f"{number} 冊目"
        book = _table(item)
        if book is None:
            errors.append(f"{where}: 書籍の項目の形が違います")
            continue
        book_id = book.get("id")
        if not isinstance(book_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", book_id):
            errors.append(f"{where}: id は英数字・ハイフン・アンダースコアにしてください")
        elif book_id in seen:
            errors.append(f"{where}: id が重複しています: {book_id}")
        else:
            seen.add(book_id)
        images = book.get("images")
        if type(images) is not int or images < 1:
            errors.append(f"{where}: images は 1 以上の整数にしてください")
        if book.get("missing_pages_basis") not in BASES:
            errors.append(f"{where}: missing_pages_basis は {'・'.join(BASES)} のどれかにしてください")
        checks: tuple[tuple[str, Callable[[object], str | None]], ...] = (
            ("title", _text_error),
            ("edition", _text_error),
            ("printing", _text_error),
            ("missing_pages", _pages_error),
        )
        for key, check in checks:
            if error := check(book.get(key)):
                errors.append(f"{where}: {key} は{error}")
    return errors


def check_game(data: Mapping[str, object]) -> list[str]:
    """game.toml の内容のエラーを返す。ほかの表は共通ツールが足すので見ない。"""
    errors: list[str] = []
    if type(data.get("version")) is not int or data["version"] != 1:
        errors.append("version は 1 にしてください")
    if error := _text_error(data.get("name")):
        errors.append(f"name は{error}")
    policy = _table(data.get("policy")) or {}
    errors.extend(
        f"policy.{key} は true か false にしてください" for key in POLICIES if not isinstance(policy.get(key), bool)
    )
    return errors


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    errors: list[str] = []
    for name, check in (("books.toml", check_books), ("game.toml", check_game)):
        try:
            data = tomllib.loads((root / name).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            errors.append(f"{name}: 読み込めません: {exc}")
        else:
            errors.extend(f"{name}: {error}" for error in check(data))
    for error in errors:
        print(error, file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
