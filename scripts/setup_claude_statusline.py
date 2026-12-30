#!/usr/bin/env python3
"""Claude Code のステータスラインを設定するスクリプト。

~/.claude は Dev Container でホストの ~/.claude を bind mount しており、リポジトリに入らない。
別のマシンや新しいホストで Dev Container を作り直したときに、手作業をせず設定し終えるため、
このスクリプトを引数なしで 1 回実行する。手動で 1 回実行する作り捨てのスクリプトとして扱う。

置く statusline-command.sh の仕様:

- 表示する 4 項目を ` | ` で区切って 1 行に出す。
  接続先プロバイダ | モデル名 | 5 時間制限の使用率とリセット時刻 | 週間制限の使用率とリセット日時
- 制限枠は使用率をリセット日時の手前に併記する
  （例: `5h 42% (15:30)`、`週間 67% (11/14(土) 09:00)`）。
  使用率は used_percentage（0〜100 の数値。小数を含む）を小数第 1 位で四捨五入して
  % を付ける。欠落・非数値・0〜100 の範囲外のときは使用率の位置が - になる。
  リセット日時は 5 時間制限が時刻のみ、週間制限が曜日付きの日時。
  使用率とリセット日時の両方が取れない枠は `5h -`・`週間 -` のように - だけを出し、
  片方だけ取れるときは取れない側を - で埋める（`5h - (15:30)`、`5h 42% (-)`）。
- 接続先プロバイダは、CLAUDE_STATUSLINE_PROVIDER に空白以外の値があればその値を
  そのまま表示する（OpenDesign Go のランチャーが中継経由の起動で設定する）。
  無ければ ANTHROPIC_BASE_URL のホスト名で決める。
  - 未設定・空白のみ・anthropic.com 系: Anthropic
  - opencode.ai 系: OpenCode Go
  - ollama.com 系: Ollama Cloud
  - deepinfra.com 系: deepinfra
  - maas.aliyuncs.com 系: Alibaba Token Plan
  - fireworks.ai 系: Fireworks AI
  - 知らないホスト: ホスト名をそのまま表示する
- rate_limits は初回の API 応答後にだけ含まれ、サブスクリプション以外では含まれない。
  含まれないときは使用率もリセット日時も取れず、枠は `5h -`・`週間 -` になる。
  タイムゾーンは TZ があればそれを、無ければ Asia/Tokyo を使う。
- 2 行目に、コンテキスト使用率・コスト・effort・PR の状態を
  `ctx 8% | $0.012 | effort high | PR #1234 pending` の形で常に 1 行出す。
  項目は ctx・cost・effort・PR の順に ` | ` で区切る。
  - ctx は context_window.used_percentage（0〜100 の数値）を
    既存の使用率と同じく四捨五入した整数に % を付ける。
    null が渡されることがあり、そのときは - にする。
  - cost は cost.total_cost_usd（0 以上の数値）を小数 3 桁の `$0.012` 形式で出す
    （`$0.100` のように桁数を固定する）。値が取れないときは $ を付けずに - を出す。
  - effort は effort.level（文字列）をそのまま `effort <値>` に出す。
  - PR は pr.number（正の整数）と pr.review_state を `PR #1234 pending` の形で出す。
    review_state が欠落・null のときは `PR #1234`、空文字列・文字列以外のときは
    `PR #1234 -` にする。pr.number が正の整数でなければ `PR -`。
  - 値が欠落・null・型違い・範囲外（ctx が 0〜100 の外、cost が負）のときは
    その項目を - にし、推定値や既定値で埋めない。2 行目は常に 1 行出し、行の形は変えない。

あわせて ~/.claude/settings.json の statusLine を設定する。変更するのは statusLine キーだけで、
ほかのキーは残す。settings.json が存在するのに JSON として壊れている、または JSON の object で
ないときは、~/.claude の作成を含めて何も書かずに終了コード 1 で終わる。
"""

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import cast

STATUS_LINE: dict[str, str] = {"type": "command", "command": "bash ~/.claude/statusline-command.sh"}

STATUSLINE_SCRIPT = r"""#!/usr/bin/env bash
# Claude Code のステータスライン。
# 接続先のプロバイダ、現在のモデル、レート制限の使用率とリセット日時を表示する。
# rate_limits は初回 API 応答後にだけ含まれる（サブスクリプション以外では含まれない）。
# 使用率とリセット日時の両方が取れない枠は - だけを出し、片方が取れない側は - で埋める。
#
# 2 行目は、コンテキスト使用率・コスト・effort・PR の状態を
#   ctx 8% | $0.012 | effort high | PR #1234 pending
# の形で常に 1 行出す。値が欠落・null・型違い・範囲外の項目は - にし、行の形は変えない。
# cost が取れないときは $ を付けずに - を出す。
# PR は review_state が欠落・null なら番号だけ（PR #1234）、空文字列・型違いなら
# PR #1234 - にし、pr.number が正の整数でなければ PR - にする。
#
# 接続先は、Claude Code が接続先を切り替えるのに使う ANTHROPIC_BASE_URL で判定する。
# zshrc.txt のランチャーとの対応:
#   ANTHROPIC_BASE_URL なし                              → Anthropic 公式（ccd / ccdo / ccds）
#   https://api.deepinfra.com/anthropic                  → deepinfra（ccdd / ccddg）
#   https://opencode.ai/zen/go                           → OpenCode Go（ccdgo）
#   https://ollama.com                                   → Ollama Cloud（ccdol / agent-runner の claude-code_ollama_*）
#   https://token-plan.ap-southeast-1.maas.aliyuncs.com/apps/anthropic → Alibaba Token Plan（ccda / claude-alibaba）
#   https://api.fireworks.ai/inference                   → Fireworks AI（ccdfw / claude-fireworks）
#   CLAUDE_STATUSLINE_PROVIDER=OpenDesign Go           → OpenDesign Go（ccdodg / claude-opendesign-go）
#     （中継経由のため ANTHROPIC_BASE_URL は http://127.0.0.1:<port> を指す）
# CLAUDE_STATUSLINE_PROVIDER に空白以外の値があれば、ホスト名の判定よりその値を優先する。
set -u

# システムのタイムゾーンが未設定の環境でも日本時間で表示する。
# TZ が設定されていればそちらを優先する。
export TZ="${TZ:-Asia/Tokyo}"

input=$(cat)

# フィールドをまとめて読むと空の項目が詰められるため、個別に取り出す。
model=$(printf '%s' "$input" | jq -r '.model.display_name // .model.id // empty' 2>/dev/null) || model=""
five_hour=$(printf '%s' "$input" | jq -r '.rate_limits.five_hour.resets_at // empty' 2>/dev/null) || five_hour=""
seven_day=$(printf '%s' "$input" | jq -r '.rate_limits.seven_day.resets_at // empty' 2>/dev/null) || seven_day=""
# 使用率は 0〜100 の数値だけを採用して整数に丸め、% を付ける。欠落・非数値・範囲外は空にする。
five_hour_pct=$(printf '%s' "$input" | jq -r '.rate_limits.five_hour.used_percentage // empty
  | select(type == "number" and . >= 0 and . <= 100) | round | "\(.)%"' 2>/dev/null) || five_hour_pct=""
seven_day_pct=$(printf '%s' "$input" | jq -r '.rate_limits.seven_day.used_percentage // empty
  | select(type == "number" and . >= 0 and . <= 100) | round | "\(.)%"' 2>/dev/null) || seven_day_pct=""

# 2 行目の各項目も、既定値で埋めずに取れた値だけを採用する。
# 欠落・null・型違い・範囲外は空にし、表示時に - で埋める。
ctx_pct=$(printf '%s' "$input" | jq -r '.context_window.used_percentage // empty
  | select(type == "number" and . >= 0 and . <= 100) | round | "\(.)%"' 2>/dev/null) || ctx_pct=""
cost=$(printf '%s' "$input" | jq -r '.cost.total_cost_usd // empty
  | select(type == "number" and . >= 0)
  | (.*1000|round) as $m
  | ($m%1000|tostring) as $frac
  | (if ($frac|length)==1 then "00"+$frac
     elif ($frac|length)==2 then "0"+$frac
     else $frac end) as $frac3
  | "$\(($m/1000)|floor).\($frac3)"' 2>/dev/null) || cost=""
effort=$(printf '%s' "$input" | jq -r '.effort.level // empty
  | select(type == "string" and length > 0)' 2>/dev/null) || effort=""
pr_number=$(printf '%s' "$input" | jq -r '.pr.number // empty
  | select(type == "number" and . > 0 and . == floor) | "#\(.)"' 2>/dev/null) || pr_number=""
pr_state=$(printf '%s' "$input" | jq -r '.pr.review_state
  | if . == null then "" elif (type == "string" and length > 0) then . else "-" end' 2>/dev/null) || pr_state=""
[ -n "$model" ] || model="model?"

# プロバイダ名が前置されたモデル名（例: deepseek-ai/DeepSeek-V4.1-Flash）は、
# 前置部分と区切りの / を落として表示する。落とすと空になる値はそのまま残す。
stripped="${model##*/}"
if [ -n "$stripped" ]; then
  model="$stripped"
fi

weekdays=(日 月 火 水 木 金 土)

# 使用率をリセット日時の手前に「使用率% (リセット日時)」の形で併記する。
# 使用率とリセット日時の両方が取れないときは「ラベル -」だけを出し、
# 片方だけ取れるときは取れない側を - で埋める。
# 5 時間制限のリセットは時刻のみ、週間制限は「11/14(土) 09:00」のように曜日を付ける。
short_reset() {
  local label=$1 epoch=$2 pct=$3 when=""
  if [ -n "$epoch" ]; then
    when=$(date -d "@$epoch" '+%H:%M' 2>/dev/null) || when=""
  fi
  if [ -z "$pct" ] && [ -z "$when" ]; then
    printf '%s -' "$label"
    return
  fi
  printf '%s %s (%s)' "$label" "${pct:--}" "${when:--}"
}

weekly_reset() {
  local label=$1 epoch=$2 pct=$3 when=""
  if [ -n "$epoch" ]; then
    local md wd
    md=$(date -d "@$epoch" '+%m/%d' 2>/dev/null) || md=""
    wd=$(date -d "@$epoch" '+%w' 2>/dev/null) || wd=""
    if [ -n "$md" ] && [ -n "$wd" ]; then
      when="$md(${weekdays[$wd]}) $(date -d "@$epoch" '+%H:%M')"
    fi
  fi
  if [ -z "$pct" ] && [ -z "$when" ]; then
    printf '%s -' "$label"
    return
  fi
  printf '%s %s (%s)' "$label" "${pct:--}" "${when:--}"
}

# 接続先のプロバイダ名を返す。CLAUDE_STATUSLINE_PROVIDER に空白以外の値があれば
# その値をそのまま返す（OpenDesign Go のように中継経由で ANTHROPIC_BASE_URL が
# 127.0.0.1 を指す起動で、ランチャーが設定する）。無ければ ANTHROPIC_BASE_URL で
# 判定し、未設定なら Anthropic 公式。
# 知らない接続先はホスト名をそのまま出す。判定できないのに公式と表示して
# 黙って誤らせないため、既知の接続先に当てはまらない値はホスト名で見せる。
provider_label() {
  local name="${CLAUDE_STATUSLINE_PROVIDER-}" url="${ANTHROPIC_BASE_URL-}" host=""

  # ランチャーが明示した名前はホスト判定より優先する。空白だけの値は未設定と同じ扱いにする。
  if [ -n "${name//[[:space:]]/}" ]; then
    printf '%s' "$name"
    return
  fi

  # 空白だけの値は未設定と同じ扱いにする。
  if [ -z "${url//[[:space:]]/}" ]; then
    printf '%s' "Anthropic"
    return
  fi

  # scheme://host[:port]/path から host だけを取り出す。scheme の無い値も受け付ける。
  host="${url#*://}"
  host="${host%%/*}"
  host="${host%%[?]*}"
  host="${host%%#*}"
  case "$host" in
    \[*\]*) ;;                 # IPv6 リテラルはそのまま
    *:*) host="${host%%:*}" ;; # ポートを落とす
  esac
  host="${host,,}"

  case "$host" in
    "" | anthropic.com | *.anthropic.com) printf '%s' "Anthropic" ;;
    opencode.ai | *.opencode.ai) printf '%s' "OpenCode Go" ;;
    ollama.com | *.ollama.com) printf '%s' "Ollama Cloud" ;;
    deepinfra.com | *.deepinfra.com) printf '%s' "deepinfra" ;;
    maas.aliyuncs.com | *.maas.aliyuncs.com) printf '%s' "Alibaba Token Plan" ;;
    fireworks.ai | *.fireworks.ai) printf '%s' "Fireworks AI" ;;
    *) printf '%s' "$host" ;;
  esac
}

printf '%s | %s | %s | %s\n' \
  "$(provider_label)" \
  "$model" \
  "$(short_reset 5h "$five_hour" "$five_hour_pct")" \
  "$(weekly_reset 週間 "$seven_day" "$seven_day_pct")"

pr=""
if [ -n "$pr_number" ]; then
  pr="$pr_number"
  if [ -n "$pr_state" ]; then
    pr="$pr $pr_state"
  fi
fi

printf 'ctx %s | %s | effort %s | PR %s\n' \
  "${ctx_pct:--}" "${cost:--}" "${effort:--}" "${pr:--}"
"""


def claude_dir() -> Path:
    """Claude Code の設定ディレクトリ（~/.claude）を返す。"""
    return Path.home() / ".claude"


def replace_file(path: Path, text: str, mode: int) -> None:
    """path を、同じディレクトリの一時ファイル経由で text に置き換える。

    path が既にあればその権限を引き継ぎ、無ければ mode を使う。
    path の親ディレクトリが無ければ作る。途中で失敗しても一時ファイルを残さない。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = path.stat().st_mode & 0o777
    except FileNotFoundError:
        pass

    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f"{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def write_statusline_script(path: Path) -> None:
    """path に statusline-command.sh（実行権限 755）を置く。"""
    replace_file(path, STATUSLINE_SCRIPT, 0o755)


class SettingsError(Exception):
    """settings.json を読めない（JSON として壊れている、または object でない）ときに送出する。"""


def load_settings(settings_path: Path) -> dict[str, object]:
    """settings_path を読んで dict で返す。何も書かず、ディレクトリも作らない。

    存在しなければ空の dict を返す。JSON として壊れているとき、または JSON の object でない
    ときは SettingsError を送出する。OSError はそのまま送出する。
    """
    try:
        with settings_path.open(encoding="utf-8") as f:
            loaded: object = json.load(f)
    except FileNotFoundError:
        return {}
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise SettingsError(f"{settings_path} が JSON として壊れています: {exc}") from exc
    if not isinstance(loaded, dict):
        raise SettingsError(f"{settings_path} が JSON の object ではありません")
    # JSON の object のキーは必ず str になる。
    return cast("dict[str, object]", loaded)


def write_settings(settings_path: Path, settings: dict[str, object]) -> None:
    """settings_path に settings を JSON で書く（新規の権限は 644）。"""
    text = json.dumps(settings, ensure_ascii=False, indent=2) + "\n"
    replace_file(settings_path, text, 0o644)


def main() -> int:
    settings_path = claude_dir() / "settings.json"

    # 読み込みと検証を、すべての書き込みより先に行う。settings.json が壊れているときは、
    # ~/.claude の作成も statusline-command.sh の置き換えもしないで止まる。
    try:
        settings = load_settings(settings_path)
    except SettingsError as exc:
        print(f"エラー: {exc}", file=sys.stderr)
        return 1

    script_path = claude_dir() / "statusline-command.sh"
    write_statusline_script(script_path)

    settings["statusLine"] = STATUS_LINE
    write_settings(settings_path, settings)

    print(f"statusline-command.sh を置きました: {script_path}")
    print(f"settings.json の statusLine を設定しました: {settings_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
