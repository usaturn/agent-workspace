claude-code ランタイム（Claude Code）
======================================

``runtime = "claude-code"`` の adapter（``tools.agent_runner.adapters.claude_code``）の
観測記録。実機は Claude Code 2.1.291 で確認した。

起動
----

``prepare`` は次の argv を組み立て、プロンプトは stdin へ渡す。argv に含めない。

.. code-block:: bash

   claude -p --output-format stream-json --verbose \
     --model <agent.model> [--effort <agent.effort>] \
     --dangerously-skip-permissions <agent.args...>

``-p`` は stdin からプロンプトを読み、応答し終わると終了する非対話モード。
``--dangerously-skip-permissions`` を常に付け、承認プロンプトを出さない。
``agent.effort`` は設定時だけ ``--effort`` に変換する。
``result_shape = "json"`` の役割では、依頼プロンプトの末尾に
``Answer with a single JSON object as your final message.`` を付けてから
stdin へ渡す。

出力形式
--------

``--output-format stream-json --verbose`` で stdout は NDJSON になる。
主なイベント:

``system`` / ``subtype=init``
  ``claude_code_version``、``model``、``session_id``、tools、slash_commands を持つ。
``assistant``
  ``message.model`` と content block（``type=text`` の本文、``type=tool_use`` の
  ツール呼び出し）を持つ。
``result``
  ``subtype``（success / error_*）、``is_error``、``result``（最終テキスト）、
  ``num_turns``、``permission_denials`` を持つ。

各行は独立した JSON object。JSON として解釈できない行は無視する。

成功・失敗の判定
----------------

上から順に判定する。

- ``result`` イベントが無い → ``response_failed``（下の「認証・承認の判定の入力」に
  認証・承認パターンがあれば ``awaiting_authentication`` / ``awaiting_approval``）。
- ``subtype == "success"`` かつ ``is_error`` が偽で、最終テキストを
  result_shape に従って payload にできる → ``success``。
  json は共有の ``json_object`` で最後の object を取り出す（ ``70bc280b`` 時点）。
  抽出の詳細は `JSON 結果の抽出規則 <../json-results.rst>`__ を参照。
  text は非空白文字列。拒否の履歴（``permission_denials``）があっても、
  完了した成果は捨てない。
- ``result.permission_denials`` が非空 → ``awaiting_approval``。
- ``subtype == "success"`` かつ ``is_error`` が偽だが payload を解釈できない
  → ``response_failed``。
- ``subtype`` が interrupt / abort / cancel 系 → ``interrupted``。
- それ以外の ``is_error`` / 非 success subtype → 下の「認証・承認の判定の入力」の
  認証・承認パターンを優先し、無ければ ``response_failed``。

最後の ``result`` イベントの ``result`` が文字列なら、失敗時も ``response_sink.text`` に入れる。
イベントが無いか ``result`` が文字列でなければ ``response_missing`` とする。
本文があり、``is_error`` が真か ``subtype`` が ``success`` でなければ ``response_not_completed`` とする。

認証・承認の判定の入力
~~~~~~~~~~~~~~~~~~~~~~

認証・承認パターンは、CLI が作った文字列にだけ当てる。モデルの本文だと確かめられた
文字列は入力にしない（#1063。レビュー対象のコードや説明に認証・承認の語があるだけで、
別の理由の失敗が認証待ち・承認待ちになるのを防ぐ）。

assistant イベントの出所は次のとおり分ける。

- CLI が作った: イベントの ``is_api_error_message`` が真、``error`` が空でない文字列、
  または ``message.model`` が ``"<synthetic>"``。
- モデルが書いた: 上に当たらず、``message.model`` が ``"<synthetic>"`` 以外の文字列。
- 見分けられない: どちらにも当たらない（手がかりのフィールドが無い版の出力）。

入力にするもの:

- stderr。
- 最後の assistant イベントが CLI が作ったものなら、その ``error``・``api_error_type``・
  ``api_error_status`` と本文。
- ``result`` イベントがあれば、その ``api_error_type``・``api_error_status``。
- ``result`` イベントが無いとき: 最後の、本文のある assistant の本文。ただし
  モデルが書いたものは入力にしない。
- ``result`` イベントがあるとき: ``result.result``。ただし、最後の、本文のある
  assistant がモデルが書いたもので、``result.result`` がその本文と一致する
  （前後の空白を除いて比べる）ときは入力にしない。

見分けられない入力（assistant イベントも ``api_error_*`` も無い ``result`` だけの列を含む）は、
今までどおり文言で判定する。``terminal_reason`` は判定に使わない。

観測（2026-11-21、claude_code_version 2.1.330、実資格情報なし）: 無効なキーでは、
assistant イベントが ``message.model: "<synthetic>"``・``error: "authentication_failed"``・
``is_api_error_message: true``・``api_error_status: 401``・
``api_error_type: "authentication_error"`` を持ち、本文は
``Invalid API key · Fix external API key``。続く ``result`` は ``is_error: true``・
``terminal_reason: "api_error"`` と同じ ``api_error_*`` を持ち、``result`` は合成メッセージの
本文の写し。ローカルの模擬 API サーバーで、モデルの応答と tool_use の後の要求に
400・401 を返した場合も、CLI は合成メッセージを最後の assistant として出し、
``result`` はその写しだった（401 は 10 回の ``system``/``api_retry`` の後）。

拒否の記録
----------

``permission_denials`` の要素は
``{tool_name: string, tool_use_id: string, tool_input: object}`` の形
（CLI のスキーマ定義）。最後の ``result`` イベントの ``permission_denials`` が
list のとき、各要素の ``tool_name`` だけを ``AdapterOutcome.denied_tools`` に
並べる。要素が object でない・``tool_name`` が文字列でないときは ``"unknown"``
を入れ、件数は拒否の件数と一致させる。list でなければ空。
``tool_input`` は記録しない（コマンド本文などに秘密情報が混ざりうるため）。
``denied_tools`` は参考の記録で、runner の state 判定や fallback の判断には
使わない。判定が失敗でも、観測した拒否は残す。

identity の取り出し
-------------------

- ``model``: init イベントの ``model`` を基に、後続の assistant イベントの
  ``message.model`` で上書きした実測値。
- ``session_id``: init イベントの ``session_id``。
- ``cli_version``: init イベントの ``claude_code_version``。
- ``skill_versions``: assistant イベントの tool_use で ``name == "Skill"`` の
  ``input.skill`` に現れた名前だけを、``SKILL.md`` の実ファイルへ解決して
  ``sha256:<hex>`` で記録する。init の slash_commands 一覧は「利用可能」で
  あり読み込みの証拠にしない。読み込みが無ければ空 map。

実機完走の観測
--------------

run_workflow 経由（雛形 ``workflows.review`` の inspect を
``--assign inspect=claude-opus`` で単一実行、対象は読み取り専用の指示を
受けた detached worktree）で完走した。

- agent: ``claude-opus``（command ``claude``、設定 model ``opus``）
- 実測 model: ``claude-opus-5-5``、cli_version ``2.1.291``
- session_id: ``f8fe5007-68c0-433a-a8f4-fa6f73bb3d37``
- 結果: success（exit_code 0、stop_confirmed true、elapsed 約 8.8 秒）
- payload: 依頼した JSON object（repository / top_level_entries /
  readme_first_line）が返った。認証・承認待ちは発生しなかった。

共有のバックグラウンドのプロセス
--------------------------------

2026-11-18〜19 に Issue #1071 の観測をした（Claude Code 2.1.327）。方法は probe
（``tools.agent_runner.evals.issue_1071_probe``）で runner の CLI を包み、
runner が送った signal と supervisor の子孫を記録する。起動の例は
`「期限と保持」 <../interfaces.rst>`_ にある。依頼は ``roles.inspect``
（``result_shape = "json"``、読み取りだけ）で、``git rev-parse HEAD`` を 1 回
実行させた。試行の前に、その CLI の daemon・共有 server が動いていないことを
確かめた。

観測した起動経路と結果:

- ``claude-code_sonnet_xhigh``（``claude`` の直接起動）: success、exit 0、
  stop_confirmed true、6.5 秒（claude-sonnet-5-5）。CLI の本体は自分の PID 名の
  unix socket（``/tmp/cc-socks/<pid>.sock``）を listen し、CLI とともに終わった。
  Bash ツールのシェルは setsid（``sh`` → ``bash``）で、すぐ終わった。開始時に
  いた runner の外の claude（対話のセッション 6 つ）は終了時もすべて生きていた
- ``claude-code_opendesign-go_deepseek4-flash_high``（``claude-opendesign-go-exec``:
  relay を親にして claude を起動）: success、exit 0、stop_confirmed true、
  16.1 秒（deepseek-v4.1-flash）。relay（``claude-opendesign-go-relay.py``）が
  起動ごとに TCP の port を 1 つ listen し、claude の親になる。relay も claude も
  自分で終わった。runner の外の claude 6 つは終了時も生きていた
- ``claude-ollama-exec``・``claude-alibaba-exec``・``claude-fireworks-exec`` は、
  最後に ``exec`` で claude に置き換わるだけなので、``claude`` の直接起動と同じ
  プロセスの形になる

runner の送信はどの試行も 0 件。listen している socket を持つ子孫（CLI の本体の
PID 名の socket、relay の起動ごとの TCP の port）は、起動した CLI の本体かその
親であり、自分の PID 名・起動ごとの port で、CLI とともに終わった。runner の
送信は受けていない（担当専用）。runner の外の claude が終了時も生きていたことも、
巻き込まれていない根拠になる。

ヘルプには ``--bg``（バックグラウンドのセッション）と ``claude agents``・
``attach``・``stop`` などがある。adapter は ``claude -p ...`` を使い、``--bg`` を
使わない。観測でもバックグラウンドのセッションを起動しなかった。

未観測の起動経路は無い。

既知の制限
----------

- ``provider`` は設定項目として保持するが、この CLI には渡さない。
- tool_use が走らない実行では skill_versions は空になる。
- 途中経過の assistant テキストは payload に使わず、最終 ``result`` の
  テキストだけを採用する。
