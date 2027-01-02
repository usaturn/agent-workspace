"""壊れてもエラーが出ない 3 つの挙動を、スクリプトを起動して確かめる。"""

from __future__ import annotations

import json
import struct
import subprocess
import sys
import zlib
from pathlib import Path
from typing import Any

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def png(shade: int) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", 4, 4, 8, 0, 0, 0, 0)
    pixels = zlib.compress((b"\0" + bytes([shade]) * 4) * 4)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")


def make_images(root: Path, names: list[str], *, broken: str | None = None) -> None:
    root.mkdir()
    for shade, name in enumerate(names, 1):
        data = png(shade)
        (root / name).write_bytes(data[: len(data) // 2] if name == broken else data)


def survey(tmp_path: Path) -> Path:
    output = tmp_path / "survey.json"
    subprocess.run(
        ["uv", "run", "--script", SCRIPTS / "images.py", "survey", tmp_path / "画像", "--output", output], check=True
    )
    return output


def write_books(tmp_path: Path, seen: list[dict[str, Any]]) -> Path:
    book = {
        "folder": ".",
        "id": "ALPHA",
        "title": "架空の基本ルール",
        "edition": None,
        "printing": None,
        "seen": seen,
        "missing_on_paper": [],
    }
    path = tmp_path / "books.json"
    path.write_text(json.dumps({"version": 1, "books": [book]}), encoding="utf-8")
    return path


def books_script(*args: str | Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, SCRIPTS / "books.py", *args], capture_output=True, text=True)


def make_ledger(tmp_path: Path, *, broken: str | None = None) -> tuple[list[str | Path], Path]:
    names = ["001.png", "002.png", "003.png"]
    make_images(tmp_path / "画像", names, broken=broken)
    seen = [
        {"image": name, "book": "ALPHA", "printed_pages": [str(number)]}
        for number, name in enumerate(names, 1)
        if name != broken
    ]
    books_toml = tmp_path / "books.toml"
    books_toml.write_text('version = 1\n[[books]]\nid = "ALPHA"\ntitle = "架空の基本ルール"\n', encoding="utf-8")
    output = tmp_path / "ledger"
    command: list[str | Path] = ["ledger", "--survey", survey(tmp_path), "--books", write_books(tmp_path, seen)]
    command += ["--books-toml", books_toml, "--output-root", output]
    result = books_script(*command)
    assert result.returncode == 0, result.stderr
    return command, output


def rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_mixed_folder_writes_no_creation_input(tmp_path: Path) -> None:
    make_images(tmp_path / "画像", ["A001.png", "A002.png", "B001.png", "B002.png"])
    books = write_books(
        tmp_path,
        [
            {"image": "A001.png", "book": "ALPHA", "printed_pages": ["1"]},
            {"image": "A002.png", "book": "ALPHA", "printed_pages": ["2"]},
            {"image": "B001.png", "book": "BETA", "printed_pages": ["1"]},
        ],
    )
    request = tmp_path / "request.json"
    request.write_text(json.dumps({"version": 1, "system": "架空の遊戯"}), encoding="utf-8")
    output = tmp_path / "trpg-rag.json"
    output.write_text("前回の入力", encoding="utf-8")
    result = books_script(
        "prepare", "--request", request, "--survey", survey(tmp_path), "--books", books, "--output", output
    )
    assert result.returncode == 1 and "B001.png" in result.stderr
    assert not output.exists()


def test_broken_image_is_in_the_ledger_and_the_replacements(tmp_path: Path) -> None:
    _, output = make_ledger(tmp_path, broken="002.png")
    pages = {Path(row["path"]).name: row for row in rows(output / "ALPHA/pages.jsonl")}
    assert len(pages) == 3 and pages["002.png"]["width"] is None
    assert [(row["image"], row["level"]) for row in rows(output / "replacements.jsonl")] == [
        (pages["002.png"]["image"], "unreadable")
    ]


def test_second_run_keeps_the_advanced_state(tmp_path: Path) -> None:
    command, output = make_ledger(tmp_path)
    path = output / "ALPHA/pages.jsonl"
    advanced = path.read_text(encoding="utf-8").replace('"new"', '"compared"', 1)
    path.write_text(advanced, encoding="utf-8")
    (tmp_path / "画像/004.png").write_bytes(png(4))
    survey(tmp_path)
    books = json.loads((tmp_path / "books.json").read_text(encoding="utf-8"))
    books["books"][0]["seen"].append({"image": "004.png", "book": "ALPHA", "printed_pages": ["4"]})
    (tmp_path / "books.json").write_text(json.dumps(books), encoding="utf-8")
    result = books_script(*command)
    assert result.returncode == 0, result.stderr
    assert [row["state"] for row in rows(path)] == ["compared", "new", "new", "new"]
