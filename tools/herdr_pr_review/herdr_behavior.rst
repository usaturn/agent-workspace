.. _herdr_behavior:

========================
herdr 実機挙動の確認記録
========================

.. _herdr_behavior_overview:

概要
====

herdr-pr-review（親 Issue #446）の後続の子が ``HerdrClient`` 、状態とエラーの型、解析処理、待機の既定値を決めるために、利用者の herdr セッションで確認した挙動を記録する。
応答は ``tests/fixtures/herdr/`` に fixture として置き、 `fixture と取得コマンドの対応表`_ からたどれる。
fixture のファイル名と内容は固定し、後続の子は書き換えない。
追加の fixture が必要な子は、自分の fixture ディレクトリ（例 ``tests/fixtures/herdr_cli/`` ）に置く。
この文書は観測した事実だけを記録する。
インターフェースの決定は foundation（#448）の ``interfaces.rst`` で行う

.. _herdr_behavior_environment:

確認環境
========

.. list-table:: 確認環境
   :header-rows: 1
   :widths: 1 3

   * - 項目
     - 値
   * - herdr
     - herdr 0.9.1（client / server とも 0.9.1、 ``endpoint_compatible: yes`` ）、protocol 22、 ``herdr api schema --json`` の SHA-256 は ``226d4ecbd128d2e6bc84e4c8ddcec21ba9c7e51a0aafffcf087111ead3f1fa9a``
   * - 確認日時（UTC）
     - 2026-09-26T11:43:24Z から 2026-09-26T11:51:49Z まで
   * - 実行場所
     - 利用者の herdr セッション。runner のペインと同じ workspace に label ``probe446`` のタブを ``--no-focus`` で作り、2×2 の4ペインで確認した
   * - 各ペインの cwd
     - 親リポジトリの toplevel（ ``/workspaces/maatlog`` ）
   * - スロットと起動コマンド
     - r1 ``ccd`` 、r2 ``dev`` 、r3 ``piccd`` 、r4 ``cur`` （起動コマンドは利用者の個人設定であり、実体は親 Issue #446 の「現状の手動手順」のとおり）。4つを1つずつ順に起動した
   * - 送信に使った PR
     - 存在しない PR ``#999999`` 。 ``pr-review`` と ``review-fix-planning`` はどちらもレビュー成果物・worktree・ref を作る前に停止する
   * - 前提との違い
     - ``agent get`` などの AgentInfo に ``interactive_ready`` と ``launch_pending`` のキーが無かった（schema には定義がある）。devin の ``agent_session.value`` が UUID でもパスでもないセッション名だったため、置換規則を1つ加えた。確認の途中で利用者のフォーカスが probe 以外のタブへ移った（ `片付けとフォーカス`_ を参照）

.. _herdr_behavior_summary:

結果の要約
==========

「判定まで」と「idle まで」は ``pane run`` の完了からの経過で、500 ms ごとの ``agent get`` の精度である

.. list-table:: 種別ごとの結果
   :header-rows: 1
   :widths: 1 1 1 1 1 2 2 1

   * - スロット
     - 判定された種別
     - 判定まで
     - idle まで
     - 起動時の画面
     - ``pr-review`` の送信
     - ``review-fix-planning`` の送信
     - 回避手順
   * - r1 ``ccd``
     - ``claude``
     - 0.7 秒
     - 3.9 秒
     - なし
     - 送信 OK・turn 開始・書式どおり・スキル認識
     - 送信 OK・turn 開始・書式どおり・スキル認識
     - 不要
   * - r2 ``dev``
     - ``devin``
     - 0.5 秒
     - 3.8 秒
     - なし
     - 送信 OK・turn 開始・書式どおり・スキル認識
     - 送信 OK・turn 開始・書式どおり・スキル認識
     - 不要
   * - r3 ``piccd``
     - ``pi``
     - 1.1 秒
     - 3.8 秒
     - なし
     - 送信 OK・turn 開始・スキル認識（入力文字列は ``[skill] pr-review`` のブロックに展開して表示される）
     - 送信 OK・turn 開始・スキル認識（ ``[skill] review-fix-planning`` に展開）
     - 不要
   * - r4 ``cur``
     - ``cursor``
     - 0.5 秒
     - 4.2 秒
     - なし
     - 送信 OK・turn 開始・書式どおり・スキル認識
     - 送信 OK・turn 開始・書式どおり・スキル認識
     - 不要

.. _herdr_behavior_items:

項目別の結果
============

.. _herdr_behavior_item1:

種別判定と起動時の状態遷移
--------------------------

4種類とも ``agent get <pane>`` の応答が ``agent_not_found`` → ``agent_status`` が ``unknown`` → ``idle`` の順に変わった。
``blocked`` （信頼確認・ログインなどの画面）は4種類とも出なかった。
Cursor CLI の ``agent`` （起動コマンド ``cur`` ）は ``cursor`` と判定された

.. list-table:: 起動時の状態遷移
   :header-rows: 1
   :widths: 1 1 2 2 1

   * - スロット
     - 種別
     - ``unknown`` になった時刻
     - ``idle`` になった時刻
     - settled
   * - r1 ``ccd``
     - ``claude``
     - 699 ms
     - 3903 ms
     - 5025 ms
   * - r2 ``dev``
     - ``devin``
     - 509 ms
     - 3791 ms
     - 4801 ms
   * - r3 ``piccd``
     - ``pi``
     - 1122 ms
     - 3783 ms
     - 4914 ms
   * - r4 ``cur``
     - ``cursor``
     - 511 ms
     - 4171 ms
     - 5405 ms

AgentInfo（ ``agent get`` の ``result.agent`` ）のキーは ``agent`` ・ ``agent_status`` ・ ``cwd`` ・ ``focused`` ・ ``foreground_cwd`` ・ ``pane_id`` ・ ``revision`` ・ ``state_change_seq`` ・ ``tab_id`` ・ ``terminal_id`` ・ ``terminal_title`` ・ ``terminal_title_stripped`` ・ ``workspace_id`` である。
次のキーは状況によって現れる

- ``agent_session`` : ``agent`` ・ ``kind`` ・ ``source`` ・ ``value`` を持つ。
  claude と cursor は ``kind`` が ``id`` で ``value`` が UUID、devin は ``kind`` が ``id`` で ``value`` がセッション名、pi は ``kind`` が ``path`` で ``value`` がセッションファイルのパスだった。
  起動直後の ``agent wait`` の応答では claude と cursor に無く、後の ``agent get`` では4種類とも有った
- ``name`` : ``agent rename`` で名前を付けた後だけ現れる
- ``screen_detection_skipped`` : pi だけに ``true`` で現れた
- ``tokens`` ・ ``state_labels`` : pi が herdr-agent-task スキルでタスク名を報告した後に現れた（ ``tokens`` は ``{"task": ...}`` 、 ``state_labels`` は状態ごとの表示名）。
  ``state_labels`` は表示用で、 ``agent_status`` とは別の値である

``interactive_ready`` と ``launch_pending`` は、schema に定義があるものの応答には一度も現れなかった。
timeline の sample ではこの2つを ``null`` と記録している。
``null`` は「応答にキーが無い」ことを表す。
対応する fixture は ``startup_timeline_claude.json`` ・ ``startup_timeline_devin.json`` ・ ``startup_timeline_pi.json`` ・ ``startup_timeline_cursor.json`` と ``agent_get_claude.json`` ・ ``agent_get_devin.json`` ・ ``agent_get_pi.json`` ・ ``agent_get_cursor.json`` である

.. _herdr_behavior_item2:

スキル書式の送信
----------------

``herdr agent prompt <name> "<文字列>" --wait --timeout 600000`` で次の文字列を送った

.. list-table:: 送った文字列
   :header-rows: 1
   :widths: 1 2 2

   * - 種別
     - ``pr-review``
     - ``review-fix-planning``
   * - claude
     - ``/pr-review #999999``
     - ``/review-fix-planning #999999``
   * - devin
     - ``/devin:pr-review #999999``
     - ``/devin:review-fix-planning #999999``
   * - pi
     - ``/skill:pr-review #999999``
     - ``/skill:review-fix-planning #999999``
   * - cursor
     - ``/pr-review #999999``
     - ``/review-fix-planning #999999``

判定は次の3段で行った

#. 送信: ``agent prompt`` の終了コードが 0 か
#. turn の開始: ``--wait`` が ``working`` か ``blocked`` を観測したか（ ``agent_prompt_stalled`` でないか）
#. 書式どおり: ``agent read`` の transcript に送った文字列がそのまま現れ、スキルが読み込まれた形跡（ ``gh pr view`` の ``Could not resolve to a PullRequest`` 、 ``#999999-`` に一致するディレクトリが無いという報告など）があるか

8件とも終了コード 0 で、 ``result.type`` は ``agent_prompted`` 、 ``result.agent.agent_status`` は ``done`` だった。
所要時間は 7627 ms（claude の ``review-fix-planning`` ）から 57992 ms（devin の ``pr-review`` ）までである。
補完候補に Enter を取られて送信されない、または ``#999999`` が欠けるといった現象はどの種別でも起きず、回避手順は不要だった。
``pr-review`` は4種類とも ``gh pr view`` の失敗で、 ``review-fix-planning`` は4種類とも ``reviews/`` と ``public/reviews/`` の直下に ``#999999-`` で始まるディレクトリが無いことで停止した

- claude・devin・cursor は、送った文字列をそのまま transcript に表示した
- pi は送った文字列を表示せず、 ``[skill] pr-review`` のブロック（ ``<skill name="pr-review" location="/workspaces/maatlog/.agents/skills/pr-review/SKILL.md">`` ）に展開して表示した。
  引数 ``#999999`` は渡った。
  ``agent_read_pi_pr_review.json`` と ``agent_read_pi_review_fix_planning.json`` （ ``--lines 120`` ）には、このブロックは範囲外で入っていない。
  600 行の読み取りで確認した
- devin は ``.devin/skills/`` に無い ``review-fix-planning`` も、pi は ``.pi/settings.json`` の ``skills`` に無い2つのスキルも認識した。
  pi は ``.agents/skills/`` の ``SKILL.md`` を読み込んでいた。
  devin がどのディレクトリからスキルを見つけたかは transcript からは分からない（手順の中では ``.agents/skills/pr-review/references/`` を読んでいた）
- pi の応答文の口調は利用者の pi の設定によるもので、herdr の挙動とは関係しない

送信の前後で、親リポジトリの ``git worktree list --porcelain`` ・ ``git for-each-ref refs/pr-review/`` ・ ``git status --porcelain`` と ``reviews/`` ・ ``public/reviews/`` 直下の ``#999999*`` を比べ、8回の送信のそれぞれの後と最後の比較のすべてで差分は無かった。
対応する fixture は ``agent_prompt_<kind>_pr_review.json`` ・ ``agent_read_<kind>_pr_review.json`` ・ ``agent_prompt_<kind>_review_fix_planning.json`` ・ ``agent_read_<kind>_review_fix_planning.json`` （kind は claude・devin・pi・cursor）である

.. _herdr_behavior_item3:

待機の戻り方
------------

.. list-table:: 待機の結果
   :header-rows: 1
   :widths: 3 1 3

   * - 呼び方
     - 終了コード
     - 戻り方
   * - ``pane run`` の直後の ``agent wait <pane> --timeout 180000``
     - 1
     - 5〜110 ms で ``agent_not_found`` 。エージェントが判定される前は待たずに失敗する
   * - 初めて種別が判定された直後の ``agent wait <pane> --timeout 180000``
     - 0
     - timeline で ``idle`` になった時刻（ポーリングの精度内）に戻る。 ``result.type`` は ``agent_info`` 、 ``result.agent.agent_status`` は ``idle``
   * - ``idle`` のエージェントへの ``agent wait <name> --timeout 10000``
     - 0
     - 12 ms で戻る。すでに落ち着いた状態なら待たない
   * - ``agent wait <name> --until blocked --timeout 2000``
     - 1
     - 2120 ms で ``timeout`` （message ``timed out waiting for agent status`` ）
   * - ``agent prompt <name> <text> --wait --timeout 600000``
     - 0
     - turn の完了で戻り、 ``agent_status`` は ``done`` （CLI からは seen にならないため ``idle`` ではない）
   * - ``agent prompt <name> "Reply with exactly: probe446-ok" --wait --timeout 1000``
     - 1
     - 1018 ms で ``timeout`` 。ただし文字列は届いており、claude は ``probe446-ok`` と応答した。続く ``agent wait`` は 1626 ms で ``done`` を返した
   * - ``agent prompt <name> /help --wait --timeout 30000`` （claude の ``/help`` は turn を始めないローカルコマンド）
     - 1
     - 5325 ms で ``agent_prompt_stalled`` （message ``agent prompt produced no observed working or blocked state within 5000 ms; current status is done`` ）。 ``agent send-keys <name> esc`` で画面を閉じ、 ``done`` に戻った

``agent_blocked`` は観測していない（ `未確認の項目と後続での扱い`_ ）。
対応する fixture は ``agent_wait_after_launch_<kind>.json`` ・ ``agent_wait_after_detect_<kind>.json`` ・ ``agent_wait_idle.json`` ・ ``error_agent_wait_timeout.json`` ・ ``error_agent_prompt_timeout.json`` ・ ``error_agent_prompt_stalled.json`` ・ ``agent_send_keys_esc.json`` である

.. _herdr_behavior_item4:

エージェント名
--------------

pane ID を指定した ``agent rename <pane> probe446-r<N>-<kind>`` は4件とも終了コード 0 で、 ``result.type`` は ``agent_info`` 、 ``result.agent.name`` に付けた名前が入る。
以降は名前でも pane ID でも同じエージェントを指定できた

.. list-table:: 名前のエラー
   :header-rows: 1
   :widths: 2 1 4

   * - 操作
     - code
     - message
   * - ``agent rename probe446-r4-cursor Probe446-Upper`` （規則違反）
     - ``invalid_agent_name``
     - ``agent name must start with a lowercase letter and contain only lowercase letters, digits, '-' or '_' (1-32 characters)``
   * - ``agent rename probe446-r4-cursor probe446-r1-claude`` （稼働中の名前との重複）
     - ``agent_name_taken``
     - ``agent name probe446-r1-claude is already used; candidates: ...`` 。候補として使用中のエージェントの ``terminal_id`` ・ ``pane_id`` ・ ``workspace_id`` ・ ``tab_id`` ・ ``cwd`` ・ ``status`` を1行に並べる（ ``status`` は ``Idle`` のように先頭が大文字）

``agent list`` の要素では、名前の無いエージェントに ``name`` キーが無い。
対応する fixture は ``agent_rename.json`` ・ ``error_agent_rename_invalid_name.json`` ・ ``error_agent_rename_duplicate.json`` ・ ``agent_list.json`` である

.. _herdr_behavior_item5:

タブ・ペインの操作と一覧の応答
------------------------------

JSON を返すコマンドは stdout に1行の compact JSON（ ``{"id":"cli:<group>:<command>","result":{...}}`` ）を出す。
``pane run`` は成功しても stdout が空で、 ``pane read`` と ``agent read`` は JSON ではなく端末のテキストを返す

.. list-table:: 応答の要点
   :header-rows: 1
   :widths: 2 1 3

   * - コマンド
     - ``result.type``
     - 読むキー
   * - ``tab create``
     - ``tab_created``
     - ``result.tab.tab_id`` 、 ``result.root_pane.pane_id``
   * - ``pane split``
     - ``pane_info``
     - ``result.pane.pane_id``
   * - ``pane layout``
     - ``pane_layout``
     - ``result.layout`` の ``area`` ・ ``panes[].rect`` ・ ``splits`` ・ ``focused_pane_id`` ・ ``zoomed``
   * - ``pane run``
     - なし
     - stdout は空。終了コードだけで判定する
   * - ``pane wait-output``
     - ``output_matched``
     - ``result.matched_line`` 、 ``result.read`` （ ``text`` ・ ``truncated`` など）
   * - ``pane read`` ・ ``agent read``
     - なし
     - stdout が端末のテキスト
   * - ``tab list``
     - ``tab_list``
     - ``result.tabs[]`` （ ``tab_id`` ・ ``label`` ・ ``focused`` ・ ``number`` ・ ``pane_count`` ・ ``agent_status`` ・ ``workspace_id`` ）
   * - ``pane list``
     - ``pane_list``
     - ``result.panes[]``
   * - ``agent list``
     - ``agent_list``
     - ``result.agents[]`` （AgentInfo）
   * - ``agent get`` ・ ``agent rename`` ・ ``agent wait``
     - ``agent_info``
     - ``result.agent`` （AgentInfo）
   * - ``agent prompt``
     - ``agent_prompted``
     - ``result.agent`` （AgentInfo）
   * - ``agent send-keys`` ・ ``tab close``
     - ``ok``
     - ``result`` は ``type`` だけ
   * - ``notification show``
     - ``notification_show``
     - ``result.shown`` （ ``true`` ）、 ``result.reason`` （ ``shown`` ）

2×2 の分割は、root を A として A を right に分割して B、A を down に分割して C、B を down に分割して D を作る。
端末の領域 212×64 に対し、A（0,0）・B（106,0）・C（0,32）・D（106,32）がそれぞれ 106×32 で並んだ。
``splits`` は right 1つと down 2つで、ratio はすべて 0.5 である。
``layout.focused_pane_id`` は新しいタブの中で focus されたペイン（A）を指し、利用者の画面のフォーカスとは別である。
タブとペインはすべて ``--no-focus`` で作り、 ``tab_list.json`` では probe のタブの ``focused`` は false だった。
ただし ``agent_wait_idle.json`` では probe のペイン A の AgentInfo の ``focused`` が true だった（ `片付けとフォーカス`_ を参照）。
pane ID と tab ID は英大文字と数字を含む不透明な値だった（fixture では ``w1:p1`` などに置換している）。
対応する fixture は ``tab_create.json`` ・ ``pane_split_right.json`` ・ ``pane_split_down_left.json`` ・ ``pane_split_down_right.json`` ・ ``pane_layout_2x2.json`` ・ ``pane_run.json`` ・ ``tab_list.json`` ・ ``pane_list.json`` ・ ``agent_list.json`` ・ ``notification_show.json`` ・ ``tab_close.json`` である

.. _herdr_behavior_item6:

起動失敗の観測
--------------

ペイン C で ``env -u COMMANDCODE_API_KEY piccd`` を ``pane run`` で実行し、 ``COMMANDCODE_API_KEY`` が未設定のプロセスとして観測した。
秘密の値は設定も読み取りもしていない

- ``pane wait-output --match "COMMANDCODE_API_KEY is not set" --timeout 30000`` は 110 ms で一致し、 ``matched_line`` は ``[piccd] ERROR: COMMANDCODE_API_KEY is not set.`` だった
- ``pane read`` には piccd のエラー文と鍵の設定の案内が出た後、シェルのプロンプトが戻っていた
- ``agent list`` に probe のタブのエージェントは無かった
- ``agent get`` と ``agent wait --timeout 5000`` はどちらも 4〜6 ms で ``agent_not_found`` を返した。
  起動直後で判定前の状態と同じ応答であり、 ``agent get`` だけでは起動失敗と判定前を区別できない

同じペイン C で続けて ``piccd`` を起動した r3 は正常に起動した（ペインのシェルの環境には鍵が設定されていた。値は読んでいない）。
対応する fixture は ``pane_wait_output_piccd_missing_key.json`` ・ ``pane_read_piccd_missing_key.json`` ・ ``agent_list_after_launch_failure.json`` ・ ``agent_get_after_launch_failure.json`` ・ ``agent_wait_after_launch_failure.json`` である

.. _herdr_behavior_item7:

エラー応答の形式と終了コード
----------------------------

herdr のサーバーが返すエラーは stderr に1行の JSON（ ``{"error":{"code":...,"message":...},"id":...}`` ）を出し、終了コード 1 で終わる。
``id`` は ``cli:<group>:<command>`` の形である。
コマンドの構文エラーは終了コード 2 で終わり、stderr は JSON ではなく ``usage: herdr agent get <target>`` のようなテキストである

.. list-table:: 観測した error code
   :header-rows: 1
   :widths: 2 3 1 3

   * - code
     - 発生したコマンド
     - 終了コード
     - fixture
   * - ``agent_not_found``
     - ``agent get`` ・ ``agent wait`` （存在しない名前、エージェントのいないペイン、判定前のペイン、起動に失敗したペイン）
     - 1
     - ``error_agent_not_found.json`` ・ ``agent_get_shell_pane.json`` ・ ``agent_wait_after_launch_claude.json`` ・ ``agent_get_after_launch_failure.json`` など
   * - ``pane_not_found``
     - ``pane read w1:p999999``
     - 1
     - ``error_pane_not_found.json``
   * - ``invalid_agent_name``
     - ``agent rename``
     - 1
     - ``error_agent_rename_invalid_name.json``
   * - ``agent_name_taken``
     - ``agent rename``
     - 1
     - ``error_agent_rename_duplicate.json``
   * - ``timeout``
     - ``agent wait --until`` ・ ``agent prompt --wait --timeout``
     - 1
     - ``error_agent_wait_timeout.json`` ・ ``error_agent_prompt_timeout.json``
   * - ``agent_prompt_stalled``
     - ``agent prompt --wait``
     - 1
     - ``error_agent_prompt_stalled.json``
   * - （構文エラー）
     - ``agent get`` （引数なし）
     - 2
     - ``error_cli_usage.json``
   * - ``agent_blocked``
     - 未観測
     - -
     - -

.. _herdr_behavior_cleanup:

片付けとフォーカス
------------------

片付けの時点で4つのエージェントは ``done`` か ``idle`` であり、 ``ctrl+c`` は不要だった。
``tab close`` で probe のタブを閉じた後、 ``tab list`` にそのタブが無く、 ``agent list`` に ``probe446-`` の名前が無いことを確認した。
フォーカスされたタブは、準備時と終了時で異なっていた。
途中の ``agent list`` では、準備の後に作られた probe 以外のタブのペインが focused になっていた。
waits の時点の ``agent_wait_idle.json`` では probe のペイン A（ ``w1:p1`` ）の ``focused`` が true で、同じ ``revision`` 3・ ``state_change_seq`` 473 の ``agent_rename.json`` ・ ``agent_get_claude.json`` ・ ``agent_list.json`` では false だった。
probe は focus を移すコマンドを使っていないため、フォーカスの移動は利用者または並行する作業によるものと判断した。
AgentInfo の ``focused`` の意味は schema に説明が無く、waits の時点で利用者が probe のタブを見ていたかは確認していない

.. _herdr_behavior_guidance:

後続への指針
============

設計の決定はせず、観測から言えることだけを書く

- 種別の文字列は ``claude`` ・ ``devin`` ・ ``pi`` ・ ``cursor`` だった。
  この環境では判定まで最大 1.1 秒、 ``idle`` まで最大 4.2 秒だった（1つずつ順に起動した場合）
- ``pane run`` の直後に ``agent wait`` を呼ぶと、判定前は即座に ``agent_not_found`` で失敗する。
  種別が判定された後に呼んだ ``agent wait`` は、 ``idle`` になるまで待って戻った
- 起動失敗は ``agent get`` の応答だけでは判定前と区別できない。
  起動コマンドのエラー文（ ``pane wait-output`` で検出できる）か、一定時間判定されないことが手がかりになる
- ``agent prompt --wait`` の成功時の ``agent_status`` は ``done`` だった。
  herdr スキルの記述では、 ``idle`` と ``done`` はどちらも入力を受け付けられる状態である
- ``timeout`` は文字列が届かなかったことを意味しない。
  ``timeout`` の後に同じ文字列を再送すると二重に送信する可能性がある
- ``agent_prompt_stalled`` は送信から約 5 秒で返る。
  message に現在の状態（ ``current status is done`` ）が入る
- 親 Issue #446 の書式表の4種類は、回避手順なしで送信できた。
  pi は transcript に送った文字列ではなく ``[skill] <スキル名>`` を表示するため、transcript で送信を確かめる場合は種別ごとに照合する文字列が異なる
- AgentInfo は種別や時点によってキーの有無が変わる（ ``agent_session`` 、 ``name`` 、 ``screen_detection_skipped`` 、 ``tokens`` 、 ``state_labels`` ）。
  ``interactive_ready`` と ``launch_pending`` は 0.9.1 では現れなかった
- 構文エラー（終了コード 2）の stderr は JSON ではない。
  ``pane run`` の成功時の stdout は空である
- pane ID と tab ID は英大文字を含む不透明な値であり、数値として扱えない

.. _herdr_behavior_format:

fixture の形式
==============

コマンドの応答は1ファイル1コマンドの envelope（ ``fixture_version`` 1）で保存する。
キーは ``fixture_version`` ・ ``argv`` ・ ``exit_code`` ・ ``elapsed_ms`` ・ ``stdout`` ・ ``stderr`` の6つである。
``stdout`` と ``stderr`` は置換後のテキストをそのまま文字列で持つ。
JSON を返すコマンドでも文字列のままにし、subprocess の出力として再生できるようにする。
一覧の応答だけは、下の置換規則で要素を除いたため、JSON を1行に書き直している。
``error_`` で始まる fixture は終了コードが 0 でない応答である

起動時の状態遷移は timeline（ ``type`` が ``startup_timeline`` ）で保存する。
キーは ``fixture_version`` ・ ``type`` ・ ``slot`` ・ ``launcher`` ・ ``expected_kind`` ・ ``interval_ms`` ・ ``samples`` ・ ``end`` ・ ``waits`` である。
``samples`` は ``herdr agent get <pane>`` を ``interval_ms`` ごとに実行した結果の変化点だけを持ち、 ``t_ms`` は ``pane run`` の完了からの経過ミリ秒である。
sample の ``interactive_ready`` と ``launch_pending`` の ``null`` は、応答にそのキーが無かったことを表す。
``waits`` は同時に実行した ``agent wait`` の開始と終了の時刻で、終了はポーリング間隔の精度である

.. _herdr_behavior_sanitize:

置換規則
========

同じ実行で取得した全ファイルに共通の対応表で、値を完全一致で置換した

.. list-table:: 置換規則
   :header-rows: 1
   :widths: 2 2 3

   * - 対象
     - 置換後
     - 備考
   * - workspace ID
     - ``w1``
     - runner の workspace。単独の語だけを置換する
   * - probe のタブ ID
     - ``w1:t1``
     -
   * - probe のペイン ID
     - ``w1:p1`` 〜 ``w1:p4`` （A〜D の順）
     - 存在しないペインは argv の ``w1:p999999`` をそのまま使う
   * - terminal ID
     - ``term_`` と観測値と同じ桁数の 0 埋め連番（出現順）
     - 4件
   * - エージェントのセッション ID（UUID）
     - ``00000000-0000-4000-8000-00000000000N`` （出現順）
     - 2件（claude・cursor）
   * - エージェントのセッションファイルのパス
     - ``/home/vscode/.probe446/session-N``
     - 1件（pi）
   * - エージェントのセッション名（UUID でもパスでもない値）
     - ``probe446-session-N``
     - 1件（devin）
   * - ISO 8601 の時刻
     - ``2026-01-01T00:00:00Z``
     - transcript 中の時刻も含む。epoch 秒・ミリ秒のフィールドは応答に無かった。transcript 中の時計の表示（ ``20:43:38`` など）と epoch 秒の数字は置換していない
   * - メールアドレス
     - ``user@example.com``
     - 該当なし
   * - TUI に表示された組織名・アカウント名など
     - 固定の文字列
     - シェルのプロンプトに表示されたクラウドのプロジェクト名を1件置換した

一覧の応答（ ``tab list`` ・ ``pane list`` ・ ``agent list`` ）は、probe のタブに属する要素だけを残した。
除いた要素の件数は ``tab_list.json`` が 5、 ``pane_list.json`` が 8、 ``agent_list.json`` が 9、 ``agent_list_after_launch_failure.json`` が 8 である。
``revision`` ・ ``state_change_seq`` ・ ``elapsed_ms`` ・ ``t_ms`` と、 ``/workspaces/maatlog`` ・ ``/home/vscode`` のパスはそのまま残した。
置換後に全ファイルを目視で確認し、 ``gitleaks dir tools/herdr_pr_review/tests/fixtures/herdr`` で ``no leaks found`` （終了コード 0）を確認した

.. _herdr_behavior_fixtures:

fixture と取得コマンドの対応表
==============================

項目の番号は `項目別の結果`_ の順（1 種別判定、2 送信、3 待機、4 名前、5 タブ・ペインの操作と一覧、6 起動失敗、7 エラー）である

.. list-table:: fixture と取得コマンド
   :header-rows: 1
   :widths: 3 5 1 2 1

   * - fixture
     - 取得コマンド（置換後）
     - 終了コード
     - error code
     - 項目
   * - ``agent_get_after_launch_failure.json``
     - ``herdr agent get w1:p3``
     - 1
     - ``agent_not_found``
     - 6, 7
   * - ``agent_get_claude.json``
     - ``herdr agent get probe446-r1-claude``
     - 0
     - -
     - 1, 5
   * - ``agent_get_cursor.json``
     - ``herdr agent get probe446-r4-cursor``
     - 0
     - -
     - 1, 5
   * - ``agent_get_devin.json``
     - ``herdr agent get probe446-r2-devin``
     - 0
     - -
     - 1, 5
   * - ``agent_get_pi.json``
     - ``herdr agent get probe446-r3-pi``
     - 0
     - -
     - 1, 5
   * - ``agent_get_shell_pane.json``
     - ``herdr agent get w1:p1``
     - 1
     - ``agent_not_found``
     - 7
   * - ``agent_list.json``
     - ``herdr agent list``
     - 0
     - -
     - 5
   * - ``agent_list_after_launch_failure.json``
     - ``herdr agent list``
     - 0
     - -
     - 6, 7
   * - ``agent_prompt_claude_pr_review.json``
     - ``herdr agent prompt probe446-r1-claude '/pr-review #999999' --wait --timeout 600000``
     - 0
     - -
     - 2, 5
   * - ``agent_prompt_claude_review_fix_planning.json``
     - ``herdr agent prompt probe446-r1-claude '/review-fix-planning #999999' --wait --timeout 600000``
     - 0
     - -
     - 2, 5
   * - ``agent_prompt_cursor_pr_review.json``
     - ``herdr agent prompt probe446-r4-cursor '/pr-review #999999' --wait --timeout 600000``
     - 0
     - -
     - 2, 5
   * - ``agent_prompt_cursor_review_fix_planning.json``
     - ``herdr agent prompt probe446-r4-cursor '/review-fix-planning #999999' --wait --timeout 600000``
     - 0
     - -
     - 2, 5
   * - ``agent_prompt_devin_pr_review.json``
     - ``herdr agent prompt probe446-r2-devin '/devin:pr-review #999999' --wait --timeout 600000``
     - 0
     - -
     - 2, 5
   * - ``agent_prompt_devin_review_fix_planning.json``
     - ``herdr agent prompt probe446-r2-devin '/devin:review-fix-planning #999999' --wait --timeout 600000``
     - 0
     - -
     - 2, 5
   * - ``agent_prompt_pi_pr_review.json``
     - ``herdr agent prompt probe446-r3-pi '/skill:pr-review #999999' --wait --timeout 600000``
     - 0
     - -
     - 2, 5
   * - ``agent_prompt_pi_review_fix_planning.json``
     - ``herdr agent prompt probe446-r3-pi '/skill:review-fix-planning #999999' --wait --timeout 600000``
     - 0
     - -
     - 2, 5
   * - ``agent_read_claude_pr_review.json``
     - ``herdr agent read probe446-r1-claude --source recent-unwrapped --lines 120``
     - 0
     - -
     - 2, 5
   * - ``agent_read_claude_review_fix_planning.json``
     - ``herdr agent read probe446-r1-claude --source recent-unwrapped --lines 120``
     - 0
     - -
     - 2, 5
   * - ``agent_read_cursor_pr_review.json``
     - ``herdr agent read probe446-r4-cursor --source recent-unwrapped --lines 120``
     - 0
     - -
     - 2, 5
   * - ``agent_read_cursor_review_fix_planning.json``
     - ``herdr agent read probe446-r4-cursor --source recent-unwrapped --lines 120``
     - 0
     - -
     - 2, 5
   * - ``agent_read_devin_pr_review.json``
     - ``herdr agent read probe446-r2-devin --source recent-unwrapped --lines 120``
     - 0
     - -
     - 2, 5
   * - ``agent_read_devin_review_fix_planning.json``
     - ``herdr agent read probe446-r2-devin --source recent-unwrapped --lines 120``
     - 0
     - -
     - 2, 5
   * - ``agent_read_pi_pr_review.json``
     - ``herdr agent read probe446-r3-pi --source recent-unwrapped --lines 120``
     - 0
     - -
     - 2, 5
   * - ``agent_read_pi_review_fix_planning.json``
     - ``herdr agent read probe446-r3-pi --source recent-unwrapped --lines 120``
     - 0
     - -
     - 2, 5
   * - ``agent_rename.json``
     - ``herdr agent rename w1:p1 probe446-r1-claude``
     - 0
     - -
     - 4
   * - ``agent_send_keys_esc.json``
     - ``herdr agent send-keys probe446-r1-claude esc``
     - 0
     - -
     - 2, 3
   * - ``agent_wait_after_detect_claude.json``
     - ``herdr agent wait w1:p1 --timeout 180000``
     - 0
     - -
     - 1, 3
   * - ``agent_wait_after_detect_cursor.json``
     - ``herdr agent wait w1:p4 --timeout 180000``
     - 0
     - -
     - 1, 3
   * - ``agent_wait_after_detect_devin.json``
     - ``herdr agent wait w1:p2 --timeout 180000``
     - 0
     - -
     - 1, 3
   * - ``agent_wait_after_detect_pi.json``
     - ``herdr agent wait w1:p3 --timeout 180000``
     - 0
     - -
     - 1, 3
   * - ``agent_wait_after_launch_claude.json``
     - ``herdr agent wait w1:p1 --timeout 180000``
     - 1
     - ``agent_not_found``
     - 1, 3
   * - ``agent_wait_after_launch_cursor.json``
     - ``herdr agent wait w1:p4 --timeout 180000``
     - 1
     - ``agent_not_found``
     - 1, 3
   * - ``agent_wait_after_launch_devin.json``
     - ``herdr agent wait w1:p2 --timeout 180000``
     - 1
     - ``agent_not_found``
     - 1, 3
   * - ``agent_wait_after_launch_failure.json``
     - ``herdr agent wait w1:p3 --timeout 5000``
     - 1
     - ``agent_not_found``
     - 6, 7
   * - ``agent_wait_after_launch_pi.json``
     - ``herdr agent wait w1:p3 --timeout 180000``
     - 1
     - ``agent_not_found``
     - 1, 3
   * - ``agent_wait_idle.json``
     - ``herdr agent wait probe446-r1-claude --timeout 10000``
     - 0
     - -
     - 3
   * - ``error_agent_not_found.json``
     - ``herdr agent get probe446-missing``
     - 1
     - ``agent_not_found``
     - 7
   * - ``error_agent_prompt_stalled.json``
     - ``herdr agent prompt probe446-r1-claude /help --wait --timeout 30000``
     - 1
     - ``agent_prompt_stalled``
     - 3, 7
   * - ``error_agent_prompt_timeout.json``
     - ``herdr agent prompt probe446-r1-claude 'Reply with exactly: probe446-ok' --wait --timeout 1000``
     - 1
     - ``timeout``
     - 3, 7
   * - ``error_agent_rename_duplicate.json``
     - ``herdr agent rename probe446-r4-cursor probe446-r1-claude``
     - 1
     - ``agent_name_taken``
     - 4, 7
   * - ``error_agent_rename_invalid_name.json``
     - ``herdr agent rename probe446-r4-cursor Probe446-Upper``
     - 1
     - ``invalid_agent_name``
     - 4, 7
   * - ``error_agent_wait_timeout.json``
     - ``herdr agent wait probe446-r1-claude --until blocked --timeout 2000``
     - 1
     - ``timeout``
     - 3, 7
   * - ``error_cli_usage.json``
     - ``herdr agent get``
     - 2
     - -
     - 7
   * - ``error_pane_not_found.json``
     - ``herdr pane read w1:p999999``
     - 1
     - ``pane_not_found``
     - 7
   * - ``notification_show.json``
     - ``herdr notification show probe446 --body 'herdr probe notification test (#447)' --sound none``
     - 0
     - -
     - 5
   * - ``pane_layout_2x2.json``
     - ``herdr pane layout --pane w1:p1``
     - 0
     - -
     - 5
   * - ``pane_list.json``
     - ``herdr pane list --workspace w1``
     - 0
     - -
     - 5
   * - ``pane_read_piccd_missing_key.json``
     - ``herdr pane read w1:p3 --source recent-unwrapped --lines 40``
     - 0
     - -
     - 6
   * - ``pane_run.json``
     - ``herdr pane run w1:p1 ccd``
     - 0
     - -
     - 1, 5
   * - ``pane_split_down_left.json``
     - ``herdr pane split w1:p1 --direction down --cwd /workspaces/maatlog --no-focus``
     - 0
     - -
     - 5
   * - ``pane_split_down_right.json``
     - ``herdr pane split w1:p2 --direction down --cwd /workspaces/maatlog --no-focus``
     - 0
     - -
     - 5
   * - ``pane_split_right.json``
     - ``herdr pane split w1:p1 --direction right --cwd /workspaces/maatlog --no-focus``
     - 0
     - -
     - 5
   * - ``pane_wait_output_piccd_missing_key.json``
     - ``herdr pane wait-output w1:p3 --match 'COMMANDCODE_API_KEY is not set' --timeout 30000``
     - 0
     - -
     - 6
   * - ``startup_timeline_claude.json``
     - ``herdr agent get <pane>`` を 500 ms ごとに実行（timeline）
     - -
     - -
     - 1, 3
   * - ``startup_timeline_cursor.json``
     - ``herdr agent get <pane>`` を 500 ms ごとに実行（timeline）
     - -
     - -
     - 1, 3
   * - ``startup_timeline_devin.json``
     - ``herdr agent get <pane>`` を 500 ms ごとに実行（timeline）
     - -
     - -
     - 1, 3
   * - ``startup_timeline_pi.json``
     - ``herdr agent get <pane>`` を 500 ms ごとに実行（timeline）
     - -
     - -
     - 1, 3
   * - ``tab_close.json``
     - ``herdr tab close w1:t1``
     - 0
     - -
     - 5
   * - ``tab_create.json``
     - ``herdr tab create --workspace w1 --label probe446 --cwd /workspaces/maatlog --no-focus``
     - 0
     - -
     - 5
   * - ``tab_list.json``
     - ``herdr tab list --workspace w1``
     - 0
     - -
     - 5

.. _herdr_behavior_unconfirmed:

未確認の項目と後続での扱い
==========================

.. list-table:: 未確認の項目
   :header-rows: 1
   :widths: 2 3 3

   * - 項目
     - 理由
     - 後続での扱い
   * - ``agent_blocked`` （承認・質問の画面での ``agent prompt`` の拒否）
     - 起動時にも送信後にも ``blocked`` にならなかった。承認画面を意図的に出すには危険な操作の依頼が必要になるため行わなかった
     - foundation は herdr スキルの記述（ ``agent_blocked`` を入力の前に返す）から型を定める。integration の通し確認で自然に起きた場合に確かめる
   * - 起動時の ``blocked`` （信頼確認・ログイン）
     - 4種類とも起動時に出なかった
     - 別の環境・初回起動では出る可能性がある。orchestrator は ``blocked`` を検出したら応答せず利用者に知らせる
   * - 回避手順（追加の Enter など）
     - 4種類とも書式どおりに送信でき、探す必要が無かった
     - ``agent_send_keys_<kind>_workaround.json`` は作っていない。integration の通し確認で送信できない場合に改めて調べる
   * - 同時起動
     - 所要時間の測定と切り分けのため1つずつ起動した
     - integration の通し確認で4つを同時に起動したときの判定時間を確かめる
   * - 実在する PR での完走
     - 副作用と片付けを避けるため存在しない PR ``#999999`` を使った
     - integration の通し確認で行う
