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

``result_shape = "json"`` の役割では、依頼プロンプトの直後（スキル行より前）に
``Answer with a single JSON object as your final message.`` を付ける。
``role.skills`` があるときは prompt に ``Use the following skills: $<name>.`` 行を加える。
``agent.skill_sources`` を設定した場合は、設定順で最初に実在する
``<source>/<スキル名>/SKILL.md``（source は work_dir 相対または絶対）を解決し、
その絶対パスで読み込むよう明示する行を加える。この設定パスを native discovery より優先させる。
絶対パスのスキル名、``..`` を含む名前、解決後に source ディレクトリの外へ出る symlink は
設定解決に採用せず、ネイティブ探索への依頼にフォールバックする。
実在しない source はそのまま native discovery に依頼し、バージョンを推測しない。
ファイルの複製・導入は行わない。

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
  最終応答の取り出し元。
- ``{"type": "error"}`` / ``turn.failed`` … response_failed と分類する。

``item.completed`` の ``agent_message`` のうち、最後に取得できた文字列の ``text`` を失敗時も ``response_sink.text`` に入れる。
該当する本文が無ければ ``response_missing``、本文があり ``error`` または ``turn.failed`` があれば ``response_not_completed`` とする。
JSON の役割では、この最終テキストを ``first_json_object`` に渡し、抽出に成功した場合は最初の非空 object を payload にする（ ``70bc280b`` 時点）。
先頭を選ぶのは互換性のための例外で、詳細は `JSON 結果の抽出規則 <../json-results.rst>`__ を参照。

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
  ``/bin/bash -lc 'cat <path>'``。``aggregated_output`` が実在するファイルの
  生バイトを UTF-8 として厳密にデコードした内容と完全一致する場合だけ
  SHA-256 を記録する。``aggregated_output`` の欠落、部分観測、読み込み後の
  内容変更・削除、非 UTF-8 のバイトは版を不明のままにする。開始イベント、
  失敗、本文や ``echo`` による言及、rollout のツール呼び出し引数・
  ``parsed_cmd`` だけでは読み込み成功と判断しない。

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

追加の実機確認（指定スキル・書き込み）
--------------------------------------

2026-10-07 UTC、adapter の修正 commit ``78b6201`` を隔離した checkout で実行した。
一時リポジトリの ``.agents/skills/audit-native`` と、ネイティブ探索外の
``agent.skill_sources`` の ``audit-external`` を ``role.skills`` に指定した。

- ``$audit-native`` / ``$audit-external`` を含む prompt で、両 SKILL.md の読み込み成功と
  本文にだけ記した2つのマーカーを含む最終 JSON を観測した。所要22.7秒、exit 0。
- CLI は複数ファイルをまとめた ``cat`` を使ったため、対応する単一ファイル読み込みの
  条件には該当せず、この run の ``skill_versions`` は空 map。読み込み自体の成功と
  adapter が版を記録できるかは区別する。
- 書き込みロールでは ``RESULT.txt`` の期待した生バイトと ``written: true`` を確認。
  所要31.0秒、exit 0。全 run で終了確認済み、他 checkout の変更なし。

共有のバックグラウンドのプロセス
--------------------------------

2026-11-18〜19 に Issue #1071 の観測をした（codex-cli 0.170.0）。方法は probe
（``tools.agent_runner.evals.issue_1071_probe``）で runner の CLI を包み、
runner が送った signal と supervisor の子孫を記録する。起動の例は
`「期限と保持」 <../interfaces.rst>`_ にある。依頼は ``roles.inspect``
（``result_shape = "json"``、読み取りだけ）で、``git rev-parse HEAD`` を 1 回
実行させた。

観測した起動経路は ``codex_openai_gpt6-sol_default``（``codex exec``）。
success、exit 0、stop_confirmed true、18.2 秒（gpt-6.2-sol）。runner の送信は
0 件。子孫は ``node``（codex.js）→ ``codex``（native）→ シェル・
``codex-code-mode-host``（自分の process group）・``bwrap`` で、すべて自分で
終わった。共有のバックグラウンドのプロセスは現れなかった。

試行の前後とも app-server の daemon は動いていない
（``codex app-server daemon version`` は control socket に接続できない）。
``codex exec`` は共有の app-server daemon を起動も利用もしなかった。

ヘルプには TUI の ``--no-daemon``（「Run without the shared background server,
even if it is already running」）、
``codex app-server daemon start/stop/restart/...``、``codex remote-control``
がある。``codex exec --help`` に daemon の選択肢は無い。adapter は
``codex exec --json ...`` を使い、daemon の選択肢を使わない。

未観測の起動経路: runner の起動（``codex exec``）には無い。ヘルプに daemon・
共有 server の選択肢がある TUI・``codex remote-control`` などは adapter が
使わない起動経路で、観測していない。

制約・既知の限界
----------------

- rollout ファイルが見つからない環境（別 HOME、後片付け済み等）では
  model/provider/effort/cli_version は null になる。推測で埋めない。
- ``skill_versions`` は対応する単純な ``cat`` の成功が観測でき、観測内容が
  現在のバイトと一致する SKILL.md のみ。複合コマンド、オプション、シェル展開や
  成功不明の呼び出しは解析せず、版を記録しない。読み込み成功と内容一致の両方を
  観測できなければ空 map。
- ``-c model_reasoning_effort=...`` の受理は rollout の ``effort`` でしか確認できない。
- ``-s read-only`` は書き込みを一切許さない。リポジトリの外の uv のキャッシュ（``~/.cache/uv``）や
  ``/tmp`` にも書けない。2026-10-18 UTC、``codex-cli 0.163.0`` の
  ``codex sandbox -c 'sandbox_mode="read-only"' -- <command>`` で確かめた（モデルは呼んでいない）。
  ``uv run --project tools/devenv --locked python <helper> --help`` は、pr-review の
  ``review_run.py`` と review-verify の ``dispatch.py`` のどちらも、uv がロックの一時ファイルを作れず
  ``Read-only file system (os error 30)`` で終了コード 2 になる（sandbox の外では 0）。
  ``mktemp -d`` も終了コード 1 になる。
- そのため、helper を実行して結果を保存する PR レビューの役割（workflow ``review`` の ``inspect``、
  workflow ``fix`` の ``self-review``・``fix-check``）には codex を割り当てられない（#731）。
  呼び出し側（PR 修正ループの ``start``・``check-options``、``run_roles.py``、review-verify の
  ``dispatch.py``）が、一次担当・fallback のどちらに書いた設定も起動の前に拒否する。
  規則は ``.agents/skills/review-verify/scripts/dispatch.py`` の ``READ_ONLY_SANDBOX_RUNTIMES``。
  上の「実機 run」の inspect の確認は、ファイルを読んで値を返すだけの課題で、helper の実行を含まない。
  adapter が ``writes = false`` で書き込み先を許すようになったら、この規則から外す。

