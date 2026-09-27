"""CliHerdrClient: 実際の herdr コマンドを subprocess で呼び、HerdrClient を満たす実装（#449）。

引数は list で組み立て、シェルを経由しない。
成功の応答 JSON は herdr.py の型へ、エラー JSON と 0 以外の終了は HerdrError へ変換する。
メソッドごとに herdr を1回だけ実行し、再試行しない（timeout の送信を再送しないため）。

上限時間: SubprocessRunner の timeout_s=None は上限なし（subprocess.run と同じ）を意味する。
CliHerdrClient は常に有限の値を渡す。agent wait・agent prompt は timeout_ms / 1000 + WAIT_GRACE_S、
ほかは DEFAULT_COMMAND_TIMEOUT_S である。
プロセスがこの上限を超えた場合は、操作が行われたか分からないため timeout（exit_code は None）にする。

送信の回避手順: probe（herdr_behavior.rst）で claude・devin・pi・cursor の4種類とも不要だったため持たない。
必要になった場合は prompt_agent の中に閉じて追加し、呼び出し側に種別ごとの分岐を持ち込まない。
型・署名・意味の定義元は interfaces.rst。
"""

import subprocess
from collections.abc import Sequence

from tools.herdr_pr_review.herdr import CommandResult

DEFAULT_COMMAND_TIMEOUT_S = 30.0  # herdr 側に待機の上限が無いコマンドの上限。probe の最長は tab close の 775 ms
WAIT_GRACE_S = 10.0  # agent wait・agent prompt の --timeout に足す余裕
NOTIFICATION_SOUND = "none"  # probe が観測した値


class SubprocessRunner:
    """CommandRunner を満たす既定の runner。例外は変換せずに送出し、変換は CliHerdrClient が行う。"""

    def __call__(self, argv: Sequence[str], *, timeout_s: float | None) -> CommandResult:
        completed = subprocess.run(
            list(argv),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            check=False,
        )
        return CommandResult(
            argv=tuple(argv), exit_code=completed.returncode, stdout=completed.stdout, stderr=completed.stderr
        )
