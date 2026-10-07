codex ランタイムの観測記録
============================

#566 の adapter（``tools.agent_runner.adapters.codex``）が依拠する、
実機で観測した ``codex`` CLI の非対話挙動を記録する。
観測は 2026-10-07 UTC、Dev Container 上の ``codex-cli 0.160.1``
（ChatGPT ログイン済み）で行った。

起動
----

argv は ``codex exec --json -s <sandbox> -m <model> [-c model_reasoning_effort=<effort>] [args...] -``。
prompt は末尾の ``-`` 引数と組み合わせて stdin から渡し、argv には一切含めない。

- ``exec`` … 非対話実行サブコマンド。TOML では ``command = ["codex", "exec"]`` とする。
- ``--json`` … JSONL イベントを stdout に出す。
- ``-s read-only`` … 書き込み不可ロール用。書き込みロールは ``workspace-write``。
- ``-m`` … 設定 model をそのまま渡す。
- ``-c model_reasoning_effort=<値>`` … effort 設定時のみ付ける。
- 対話確認なしで完走する。``--dangerously-bypass-approvals-and-sandbox`` は使わない。

出力形式
--------

stdout は 1 行 1 イベントの JSONL。

- ``{"type": "thread.started", "thread_id": "..."}`` … session_id の取り出し元。
- ``{"type": "item.completed", "item": {"type": "agent_message", "text": "..."}}`` …
  最後の agent_message の ``text`` が最終応答。
- ``{"type": "error"}`` / ``turn.failed`` … response_failed と分類する。

identity
--------

- ``session_id`` … ``thread.started.thread_id``。
- ``model`` / ``provider`` / ``effort`` / ``cli_version`` … JSONL イベントには
  入らない。``$CODEX_HOME`` または ``$HOME/.codex`` 配下の
  ``sessions/**/rollout-*<session_id>.jsonl`` を探し、レコードの
  ``payload.cli_version`` / ``model_provider`` / ``model`` / ``effort`` の
  実測値を使う。ファイルが無ければ null のまま。
- ``skill_versions`` … ``item.completed`` の ``command_execution`` が
  ``status: completed``・``exit_code: 0`` で終了した読み込みだけを記録する。
  対象は単一の絶対パスを読む ``cat <path>`` と、実機で観測した
  ``/bin/bash -lc 'cat <path>'``。``**/skills/**/SKILL.md`` が実在すれば
  SHA-256 を記録する。開始イベント、失敗、本文や ``echo`` による言及、
  rollout のツール呼び出し引数・``parsed_cmd`` だけでは読み込み成功と判断しない。

認証と失敗
----------

- 未ログイン時は ``not logged in`` / ``login`` 系の文言が stderr に出て
  非零終了 → ``awaiting_authentication``。
- 認証・承認系の文言判定は、stderr・JSON を解釈できない stdout 行・
  ``error``/``turn.failed`` イベントにだけ適用する。イベントとして解釈できた
  応答本文やツール出力の文言では失敗扱いしない。
- 承認待ちは ``-s read-only`` の限り発生しない。approval フラグは使わない。

実機 run（実行器経由、読み取り専用）
------------------------------------

- 対象: 一時 git リポジトリの ``TARGET.txt`` を読み ``{"marker": 8642}`` を返す inspect 役割。
- 結果: ``success``、payload ``{"marker": 8642}``、所要 14.4 秒、exit 0。
- 実測: model ``gpt-6.1-sol``、provider ``openai``、effort ``xhigh``、
  cli_version ``0.160.1``、session_id ``01a1125f-e41a-7b21-8437-4d559a86ab0e``。
- 読まれたスキル: ``using-superpowers`` = ``82c5c8866ad7f5dd4440ce66bd7806ba48a2f13771beae5cf112e53f08fe36ba``
  （出所: stdout/rollout が参照した
  ``~/.codex/plugins/cache/openai-curated-remote/superpowers/6.4.2/skills/using-superpowers/SKILL.md``。
  リポジトリの ``.agents/skills`` ではなくプラグインキャッシュ側だった）。

制約・既知の限界
----------------

- rollout ファイルが見つからない環境（別 HOME、後片付け済み等）では
  model/provider/effort/cli_version は null になる。推測で埋めない。
- ``skill_versions`` は対応する単純な ``cat`` の成功が観測できた SKILL.md のみ。
  複合コマンド、オプション、シェル展開や成功不明の呼び出しは解析せず、版を記録しない。
  読み込み成功を観測できなければ空 map。
- ``-c model_reasoning_effort=...`` の受理は rollout の ``effort`` でしか確認できない。

