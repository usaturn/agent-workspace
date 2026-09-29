"""レビュートリアージ PoC の CLI（#389 cli）。

input（#383）・client（#385）・policy（#387）を 1 つのコマンドで結線する。
既定は通信しない dry-run で、送信候補の state と内容ハッシュを書き出す。
``--live`` は許可ファイルに書いたハッシュの state だけを Jev へ送る。
``--response-file`` は保存した outcome を再生する。
書き込むのは新規作成した出力ディレクトリの中だけで、git は読み取り専用のサブコマンドだけを使う。
使い方の定義元は ``README.rst``、型と署名の定義元は ``interfaces.rst``。
"""

import re
from typing import NamedTuple

__all__ = ["LocationRef", "location_refs"]

_SPAN = re.compile(r"`([^`\n]+)`")
# `path:481`–`483` のように、終わりの行が別のバッククォートにある形
_SPLIT_RANGE = re.compile(r"`([^`\n]*:L?[1-9][0-9]{0,8})`\s*[-–~〜]\s*`L?([1-9][0-9]{0,8})`")
# 行番号は 9 桁まで。巨大な値で int() の桁数上限に当たらないようにする
_REF = re.compile(r"(?P<path>[^\s:`]*):L?(?P<start>[1-9][0-9]{0,8})(?:\s*[-–~〜]\s*L?(?P<end>[1-9][0-9]{0,8}))?")


class LocationRef(NamedTuple):
    """``location`` の 1 つの参照。``path`` が空文字なら、直前に解決したパスを指す。"""

    path: str
    start: int
    end: int


def location_refs(location: str) -> tuple[LocationRef, ...]:
    """``location`` のバッククォートで囲んだ ``path:行`` の参照を出現順に返す純粋関数。

    ``path:12``・``path:10-12``・``path:L10-L20``・``:586``（直前のパス）と、
    終わりの行が別のバッククォートにある ``path:481``–``483`` を読む。``end < start`` の参照は捨てる。
    """
    text = _SPLIT_RANGE.sub(lambda match: f"`{match.group(1)}-{match.group(2)}`", location)
    refs: list[LocationRef] = []
    for span in _SPAN.findall(text):
        match = _REF.fullmatch(span.strip())
        if match is None:
            continue
        start = int(match.group("start"))
        end = int(match.group("end") or start)
        if end >= start:
            refs.append(LocationRef(match.group("path"), start, end))
    return tuple(refs)
