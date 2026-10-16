pi ランタイム（pi / piccd / pigs）
===================================

``runtime = "pi"`` の adapter（``tools.agent_runner.adapters.pi``）の観測記録。
実機は pi 1.0.4、launcher として ``pigs`` で確認した。

launcher とランタイム
---------------------

``agent.command`` は pi 系 launcher（``pi`` / ``piccd`` / ``pigs``）の argv。
launcher 自身が既定の provider / model / thinking を持つ場合でも、
adapter が後置する同じオプションは「後の値が勝つ」ため、設定値が
実効値になることを実機で確認済み。

起動
----

``prepare`` は次の argv を組み立て、プロンプトは stdin へ渡す。argv に含めない。

.. code-block:: bash

   <command...> --print --mode json --no-session --no-approve \
     [--provider <agent.provider>] --model <agent.model> \
     [--thinking <agent.effort>] \
     [--skill <source>]... <agent.args...>

``--print --mode json`` が非対話の JSON イベント出力、``--no-session`` と
``--no-approve`` でセッション永続化と承認プロンプトを抑止する。
``agent.effort`` は ``--thinking`` に変換する。``agent.skill_sources`` は
各要素を ``--skill`` で渡す。

pi-lens の置き場所
------------------

``prepare`` は試行の領域に ``pi-lens/`` を作り（``<attempt>/pi-lens``、
mode 0700）、子の環境の ``PI_LENS_HOME`` をそこへ向ける。``agent.env`` に
``PI_LENS_HOME`` があっても adapter の値が勝つ。

- 理由: Pi の拡張 pi-lens（4.4.3 で確認）は、``PI_LENS_HOME`` が無く cwd が
  一時ディレクトリの下だと、``<cwd>/.pi-lens-probe-home`` にログを書く。
  runner の既定の出力先と PR 修正ループの出力先は ``/tmp`` の下なので、
  worktree に未追跡の ``logs/<日付>.jsonl``（``*.log`` を ignore しない
  repository では ``*.log`` も）が残り、force なしの ``git worktree remove``
  が拒否する。PR 修正ループの回収が ``retained`` になる原因だった（#655）。
  出力先が一時ディレクトリの外（review-verify などが使う親の
  ``tmp/agents/`` の下）でも、adapter は同じく試行の領域へ向ける。
  その場合、以前の pi-lens は ``~/.pi-lens`` に書いていた。
- 移るもの: pi-lens のマシン全体のディレクトリ全体。ログ・managed tools・
  install cache・instances.json・プロジェクトごとの状態が試行ごとになる。
  ``~/.pi-lens/config.json`` は移らない。必要になった tools は試行ごとに
  入れ直される。
- 保持: runner は ``<attempt>/pi-lens`` を redact も収集もしない。managed
  tools のリンクやバイナリを redact の対象にすると、成功した試行まで
  ``sensitive_paths`` で失敗扱いになるため。ログは以前も worktree や
  ``~/.pi-lens`` に redact なしで書かれていた。寿命は呼び出し側の試行の
  領域の扱いに従う（PR 修正ループは回収で出力ディレクトリごと消す）。
- 実機: pi 1.3.0 と pi-lens 4.4.3 を ``/tmp`` の下の worktree で
  ``pi --mode rpc --no-session --offline --no-mcp`` として起動し（``get_commands``
  だけを送る。モデルへの送信なし）、``PI_LENS_HOME`` を指定すると worktree に
  何も作られず、指定先に ``extension.log`` ・ ``sessionstart.log`` ・
  ``latency.log`` ・ ``instances.json`` ができることを確認した。

出力形式
--------

stdout は NDJSON。``{`` で始まらない行（OSC 777 の通知など、launcher が
混ぜる非 JSON 出力）は無視する。確認したイベント系列:

``session`` → ``agent_start`` → ``turn_start`` → ``message_start`` →
``message_update``* → ``message_end`` → ``turn_end`` → ``agent_end`` →
``agent_settled``

- ``session``: ``id``（session_id）。
- ``agent_end``: ``messages`` に最終 assistant message を含む。
  message は ``role`` / ``model`` / ``provider`` / ``thinkingLevel`` /
  ``stopReason``（または ``rawStopReason``）/ ``content``（``type=text``
  の部分列）を持つ。

成功・失敗の判定
----------------

- ``agent_end`` と ``agent_settled`` の両方が無い → ``response_failed``
  （終了コード 0 でも成立しない）。stderr・stdout 全体の認証・承認
  パターンがあれば ``awaiting_authentication`` / ``awaiting_approval``。
- ``agent_end`` に最終 assistant message が無い → ``response_failed``。
- ``stopReason`` が正常系（stop / endturn / completed 等）→ 最終テキストを
  result_shape に従って payload にする。
- interrupt / abort / cancel 系 → ``interrupted``。
- それ以外 → 本文・stderr の認証・承認パターンを優先し、無ければ
  ``response_failed``。

identity の取り出し
-------------------

- ``model`` / ``provider`` / ``effort``: 最終 assistant message の
  ``model`` / ``provider`` / ``thinkingLevel`` の実測値。
- ``session_id``: ``session`` イベントの ``id``。
- ``cli_version``: pi の JSON イベントには CLI 版の項目が無く null。
- ``skill_versions``: ``--skill`` で渡した読み込み元と、イベント列内の
  tool call に現れた ``SKILL.md`` パスを実ファイルへ解決して
  ``sha256:<hex>`` で記録する。

実機完走の観測
--------------

run_workflow 経由（雛形 ``workflows.review`` の inspect を
``--assign inspect=pi-gpt`` で単一実行、対象は読み取り専用の指示を受けた
detached worktree）で完走した。

- agent: ``pi-gpt``（command ``pigs``、設定 model ``gpt-6.1-sol``、
  provider ``openai-codex``、effort ``xhigh``）
- 実測 model ``gpt-6.1-sol`` / provider ``openai-codex`` /
  thinkingLevel ``xhigh``（launcher 既定値に adapter の指定が勝つことも確認）
- session_id: ``01a11281-15e7-7522-bb65-b7c060e27b74``、cli_version: null
- 結果: success（exit_code 0、stop_confirmed true、elapsed 約 14.5 秒）
- skill_versions: 実行中に ``.agents/skills/repository-ownership/SKILL.md``
  の読み込みが観測され、``sha256:22b4307a…`` が記録された。
- payload: 依頼した JSON object が返った。認証・承認待ちは発生しなかった。

既知の制限
----------

- 実効の thinking level は launcher が内部で持つ既定値と adapter が付ける
  ``--thinking`` の後者。設定に無い既定値は観測した実値として記録する。
- イベント系列の途中で出力が止まった場合は完走イベント欠落として
  ``response_failed`` に分類する。
