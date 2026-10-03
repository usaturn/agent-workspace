"""通常レビューと PR 修正ループで使う格子配置。分割操作は呼び出し側へ委譲する。"""

import math
from collections.abc import Callable

from tools.herdr_pr_review.herdr import SplitDirection


def grid_shape(count: int) -> tuple[int, int]:
    """count 件のペインを並べる格子の (行数, 列数)。列数は ceil(sqrt(count))。"""
    if count < 1:
        raise ValueError(f"count must be 1 or greater: {count}")
    columns = math.isqrt(count - 1) + 1
    return -(-count // columns), columns


def create_grid(
    root_pane: str,
    count: int,
    *,
    split_pane: Callable[[str, SplitDirection], str],
) -> list[str]:
    """行優先のペイン ID を返す。最後の行は左の列から埋め、分割の例外はそのまま伝える。"""
    rows, columns = grid_shape(count)
    last_row = count - (rows - 1) * columns
    tops = [root_pane]
    for _ in range(1, columns):
        tops.append(split_pane(tops[-1], SplitDirection.RIGHT))
    grid: list[list[str]] = []
    for column, top in enumerate(tops):
        cells = [top]
        for _ in range(1, rows if column < last_row else rows - 1):
            cells.append(split_pane(cells[-1], SplitDirection.DOWN))
        grid.append(cells)
    return [grid[column][row] for row in range(rows) for column in range(columns) if row < len(grid[column])]
