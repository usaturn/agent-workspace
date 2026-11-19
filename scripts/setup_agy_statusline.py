#!/usr/bin/env python3
"""Antigravity CLI（agy）のステータスラインを設定するスクリプト。

~/.gemini は Dev Container でホストの ~/.gemini を bind mount しており、リポジトリに入らない。
別のマシンや新しいホストで Dev Container を作り直したときに、手作業をせず設定し終えるため、
このスクリプトを引数なしで 1 回実行する。agy を終了した状態で実行する（起動中の agy が
settings.json を書き戻すことがあるため）。手動で 1 回実行する作り捨てのスクリプトとして扱う。

置く ~/.gemini/antigravity-cli/statusline-command.sh の仕様:

agy は状態が変わるたびに statusLine.command を sh -c で実行し、セッションの状態を JSON で
stdin に渡す。スクリプトは次の 3 行（知らない枠があれば 4 行）を出す。

    Google AI Pro | Gemini 4 Hydrogen | effort medium | ctx 0% | $0.012
    Gemini 5h 15% (06:31) | 週間 6% (11/26(木) 18:27) | Argon 週間 0% (11/26(木) 05:04)
    3p 5h 0% (07:51) | 週間 0% (11/27(金) 02:51)

- 1 行目は契約プラン・モデル・effort・コンテキスト使用率・コストを ` | ` で区切る。
  - 契約プランは plan_tier。API キーや Vertex AI で使うときは無いので - にする。
  - モデルは model.display_name（無ければ model.id）。末尾の ` (<X>)` は、X が model.effort と
    大文字小文字を無視して一致するときだけ外す。モデルが取れなければ model? にする。
  - effort は model.effort（effort が複数あるモデルだけに付く）。
  - ctx は context_window.used_percentage（0〜100 の数値）を整数に丸めて % を付ける。
  - コストは cost.total_usd（0 以上の数値。定価からの見積もり）を小数 3 桁の `$0.012` 形式で出す
    （`$0.100` のように桁数を固定する）。値が取れないときは $ を付けずに - を出す。
- 2〜3 行目は quota（利用制限の枠）を系統ごとに出す。枠の ID は公式文書に無く、
  agy 1.5.12 の実機で確かめたもの。今のモデルに関係なく、すべての枠が渡される。
  - 2 行目: gemini-5h → `Gemini 5h`、gemini-weekly → `週間`、gemini-argon-wtu-weekly → `Argon 週間`
  - 3 行目: 3p-5h → `3p 5h`、3p-weekly → `週間`
  - 使用率は round((1 − remaining_fraction) × 100) に % を付ける。remaining_fraction が
    0〜1 の数値でないときは、remaining_amount（数値か空でない文字列）があれば `残 <値>`、
    無ければ使用率の位置を - にする。
  - リセット日時は reset_time（ISO 8601）を、TZ があればそれで、無ければ Asia/Tokyo で表示する。
    5h の枠は時刻のみ、週間の枠は `11/26(木) 18:27` のように曜日を付ける。
  - disabled が true の枠は `<ラベル> 無効` を出す。
  - 使用率とリセット日時の両方が取れない枠（起動直後で quota が無いときを含む）は
    `5h -` のように - だけを出し、片方だけ取れるときは取れない側を - で埋める
    （`5h - (06:31)`、`5h 15% (-)`）。既知の 5 枠はいつも同じ位置に出す。
  - まだ使っていない枠は、残量が 100% で、リセット日時が「今から窓の長さ後」として届く。
    推定で直さず、届いた値をそのまま出す。
- 4 行目は、上の 5 つ以外の ID の枠があるときだけ `その他 <ID> 50% (11/26(木) 18:27)` を
  ID の順に ` | ` で並べる。窓の長さが分からないので、リセット日時は曜日付きで出す。
- 値が欠落・null・型違い・範囲外のときはその項目を - にし、推定値や既定値で埋めない。
  1〜3 行目は常に出し、行の形は変えない。

あわせて ~/.gemini/antigravity-cli/settings.json の statusLine を設定する。agy 標準のステータスラインは
置き換える（stack_with_default は設定しない）。変更するのは statusLine キーだけで、ほかのキーは残す。
settings.json は BOM 付きの UTF-8 でも読み、書き出しは BOM なしにする。settings.json が存在するのに
JSON として壊れている、または JSON の object でないときは、ディレクトリの作成を含めて何も書かずに
終了コード 1 で終わる。
"""

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import cast

STATUS_LINE: dict[str, str] = {"type": "command", "command": "bash ~/.gemini/antigravity-cli/statusline-command.sh"}

STATUSLINE_SCRIPT = r"""#!/usr/bin/env bash
"""


def agy_dir() -> Path:
    """agy の設定ディレクトリ（~/.gemini/antigravity-cli）を返す。"""
    return Path.home() / ".gemini" / "antigravity-cli"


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
    """path に statusline-command.sh（新規は実行権限 755）を置く。"""
    replace_file(path, STATUSLINE_SCRIPT, 0o755)


class SettingsError(Exception):
    """settings.json を読めない（JSON として壊れている、または object でない）ときに送出する。"""


def load_settings(settings_path: Path) -> dict[str, object]:
    """settings_path を読んで dict で返す。何も書かず、ディレクトリも作らない。

    存在しなければ空の dict を返す。BOM 付きの UTF-8 も読む。JSON として壊れているとき、
    または JSON の object でないときは SettingsError を送出する。OSError はそのまま送出する。
    """
    try:
        with settings_path.open(encoding="utf-8-sig") as f:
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
    settings_path = agy_dir() / "settings.json"

    # 読み込みと検証を、すべての書き込みより先に行う。settings.json が壊れているときは、
    # ディレクトリの作成も statusline-command.sh の置き換えもしないで止まる。
    try:
        settings = load_settings(settings_path)
    except SettingsError as exc:
        print(f"エラー: {exc}", file=sys.stderr)
        return 1

    script_path = agy_dir() / "statusline-command.sh"
    write_statusline_script(script_path)

    settings["statusLine"] = STATUS_LINE
    write_settings(settings_path, settings)

    print(f"statusline-command.sh を置きました: {script_path}")
    print(f"settings.json の statusLine を設定しました: {settings_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
