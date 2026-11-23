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
``result_shape = "json"`` の役割では、依頼プロンプトの末尾に
``Answer with a single JSON object as your final message.`` を付けてから
stdin へ渡す。

.. code-block:: bash

   <command...> --print --mode json --no-session --no-approve \
     [--provider <agent.provider>] --model <agent.model> \
     [--thinking <agent.effort>] \
     [--skill <source>]... <agent.args...>

``--print --mode json`` が非対話の JSON イベント出力、``--no-session`` が
セッションを保存しない ephemeral な実行にする。
Pi のセッション記録には残らないが、runner が停止を確認し、ほかの保存条件も満たした試行の最終応答は、
`インターフェース <../interfaces.rst>`_ の「最終応答の保存」に示す保存先に残る。
``agent.effort`` は ``--thinking`` に変換する。

``--no-approve`` は、その run に限り project trust を拒否する指定である。
ツール実行の承認プロンプトの抑止でも、sandbox のようなアクセス制限でもない。
project trust が制御するのは working folder 由来の設定・資源の読み込みで、
起動後のツールは Pi プロセスの OS ユーザー権限で動く。pi 1.5.2 の
``pi --help`` は ``--no-approve, -na  Ignore project-local files for this run``
と説明するが、実際に読み込まなくなるのは下記の trust 対象資源である
（実機観測は 1.0.4 由来のまま、この意味付けを 1.5.2 の ``pi --help`` と
同梱 docs の ``docs/security.md``・``docs/cli.md`` で再確認した）。

trust 対象は ``.pi/settings.json``・``.pi/mcp.json``・``.pi/extensions``・
``.pi/skills``・``.pi/prompts``・``.pi/themes``・``.pi/SYSTEM.md``・
``.pi/APPEND_SYSTEM.md`` と、project の ``.agents/skills``（cwd と
祖先ディレクトリが対象）である。trust を拒否するとこれらは読み込まれない。
``.pi/settings.json`` による Context7 拡張のプロジェクト単位の無効化
（``.devcontainer/README.md``）も、runner の起動には適用されない。

例外として、project 設定の ``sessionDir`` は session の選択・作成時に
trust の解決より先に参照される。「project 設定を一切読まない」わけではない。

context file の ``AGENTS.override.md``・``AGENTS.md``・``CLAUDE.md`` は
trust と無関係に読み込まれる。止めるには context 読み込みを無効にする
``--no-context-files``（``-nc``）を別途渡す必要があり、adapter は渡さない。
project-local ファイルの有無は、context file を通じて runner が起動する
Pi に影響しうる。

``agent.skill_sources`` は設定した agent だけ、各要素を ``--skill`` で渡す。
雛形（``.devcontainer/agent-runner.toml``）の ``pi_*`` agent は
``skill_sources`` を設定していないので、``--skill`` は渡らない。
trust 拒否時は project のスキル自動検出（``.pi/skills``・project の
``.agents/skills``）がスキップされる。

出力形式
--------

stdout は NDJSON。``{`` で始まらない行（OSC 777 の通知など、launcher が
混ぜる非 JSON 出力）はイベントとしては読まないが、CLI・launcher 自身の
出力として失敗の判定の入力に入れる（「成功・失敗の判定」を参照）。
``{`` で始まるが JSON として読めない行（kill や切断で途中で切れた
イベントの断片）はモデルの本文を含みうるため、判定の入力にも入れない。
確認したイベント系列:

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

認証・承認の判定（``awaiting_authentication`` / ``awaiting_approval``）の
入力は次の 3 つだけ。モデルの本文（assistant の content の text）・
ツールの出力・利用者の入力は照合しない。

- stderr
- ``{`` で始まらない stdout の行（CLI・launcher 自身の出力）
- 終端のエラー文字列。stdout のイベントを順に読み、最後に残った失敗を
  取る。assistant message（イベントの ``message``、または ``messages``
  の最後の assistant）は ``stopReason``（無ければ ``rawStopReason``）が
  正常系ならそれまでの失敗を捨て、それ以外なら ``errorMessage`` を
  終端の失敗にする。``type: error`` のイベントは ``error`` が object
  ならその ``message``、そうでなければイベントの ``message`` を終端の
  失敗にする。``type``・``subtype`` に ``retry`` を含む通知
  （``auto_retry_start``・``auto_retry_end`` など）はそれまでの失敗を
  捨て、``success`` が false なら ``finalError`` を終端の失敗にする。

- ``agent_end`` または ``agent_settled`` が無いか、``agent_end`` に最終 assistant message が無い → ``response_failed``。
  上の入力に認証・承認パターンがあれば ``awaiting_authentication`` / ``awaiting_approval``。
- ``stopReason`` が正常系（stop / endturn / completed 等）→ 最終テキストを
  result_shape に従って payload にする。payload を取り出せないときは
  上の入力の判定を使う。
- interrupt / abort / cancel 系 → ``interrupted``。
- それ以外 → 上の入力に認証・承認パターンがあれば
  ``awaiting_authentication`` / ``awaiting_approval``、無ければ
  ``response_failed``。

最後の ``agent_end`` にある最後の assistant message の本文（文字列の ``content`` または text 部分の連結）を、未完了でも ``response_sink.text`` に入れる。
該当するイベントやメッセージが無ければ ``response_missing`` とする。
メッセージがあっても ``agent_settled`` が無いか、停止理由（``stopReason`` または ``rawStopReason``）が正常系でなければ ``response_not_completed`` とする。
完了条件を満たした場合、JSON の役割ではこの最終テキストから共有の ``json_object`` で結果を取り出す（ ``70bc280b`` 時点）。
抽出の詳細は `JSON 結果の抽出規則 <../json-results.rst>`__ を参照。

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

共有のバックグラウンドのプロセス
--------------------------------

2026-11-18〜19 に Issue #1071 の観測をした（pi 1.5.2）。方法は probe
（``tools.agent_runner.evals.issue_1071_probe``）で runner の CLI を包み、
runner が送った signal と supervisor の子孫を記録する。起動の例は
`「期限と保持」 <../interfaces.rst>`_ にある。依頼は ``roles.inspect``
（``result_shape = "json"``、読み取りだけ）で、``git rev-parse HEAD`` を 1 回
実行させた。試行の前に、その CLI の daemon・共有 server が動いていないことを
確かめた。

観測した起動経路と結果（すべて success、exit 0、stop_confirmed true、
runner の送信 0 件）:

- ``pi_opencode-go_glm5-flash_max``（``pi`` の直接起動）: 6.3 秒
  （glm-5.3-flash）。``node`` の本体だけが観測された。bash ツールは使って
  いた（stdout の ``toolName: bash``）が、その子は観測の間隔より短く終わった。
  CLI の終了後まで残れば runner の送信の記録に出る
- ``pi_opencode-go_deepseek4-flash_high``（``pigod``: ``pi_superagents_exec`` が
  ``bwrap --die-with-parent`` を挟む）: 15.2 秒（deepseek-v4.1-flash）。
  ``bwrap`` → ``node``（2 つ）。すべて自分で終わった
- ``pi_opendesign-go_deepseek4-flash_high``（``piodg``: ``--extension`` を
  足す）: 9.1 秒（deepseek-v4.1-flash）。``bwrap`` → ``node``（5 つ）。すべて
  自分で終わった。runner の外の ``node`` が 1 つ消えたが、この run の runner の
  送信は 0 件なので、ほかのセッションの終了とみられる

launcher の ``piccd``・``pigs``・``pixg``・``pigemf``・``pigt``・``piga``・
``piaq``・``pigema``・``pidid`` は、``pigod`` と同じ形で
``pi_superagents_exec <名前> --provider ... --model ... "$@"`` を呼ぶので、
``pigod`` の観測に含まれる。

listen している socket を持つ子孫は観測されず、共有のバックグラウンドの
プロセスは現れなかった。ヘルプに daemon・共有 server の選択肢は無い
（``--no-mcp`` は組み込みの MCP を止める）。adapter は
``pi --print --mode json --no-session ...`` を使う。

未観測の起動経路は無い。

既知の制限
----------

- 実効の thinking level は launcher が内部で持つ既定値と adapter が付ける
  ``--thinking`` の後者。設定に無い既定値は観測した実値として記録する。
- イベント系列の途中で出力が止まった場合は完走イベント欠落として
  ``response_failed`` に分類する。
