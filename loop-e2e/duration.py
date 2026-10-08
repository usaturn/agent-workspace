"""作業時間の表記（例: 1h30m、45m、2h）を分に直す小さな関数（#570 の実機確認用）。"""

from __future__ import annotations


def parse_minutes(text: str) -> int:
    """``<時間>h<分>m`` の形の表記を分に直す。時間と分のどちらかは省略できる。

    例: ``"1h30m"`` → 90、``"2h"`` → 120、``"45m"`` → 45。
    """
    hours, separator, rest = text.strip().partition("h")
    if not separator:
        hours, rest = "0", hours
    minutes = rest.removesuffix("m")
    return int(hours) * 60 + (int(minutes) if minutes else 0)


if __name__ == "__main__":
    import sys

    for argument in sys.argv[1:]:
        print(argument, parse_minutes(argument))
