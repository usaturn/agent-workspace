cursor ランタイムの観測記録
=============================

#566 の adapter（``tools.agent_runner.adapters.cursor``）が依拠する、
実機で観測した Cursor Agent CLI の非対話挙動を記録する。
観測は 2026-10-07 UTC、Dev Container 上の ``2026.10.01-e373342``
（ログイン済み）で行った。実行ファイルは ``agent`` / ``cursor-agent``
（同一バイナリへの symlink）。``cursor`` というコマンドは存在しない。
#752 で ``writes = false`` の役割の起動を変え、2026-10-19 UTC に ``2026.10.16-e3cb207`` と、
確認の途中で自動更新された ``2026.10.18-ea085cb`` で、sandbox の範囲と実機の動作を確かめた
（「sandbox の観測」「実機 run（#752）」）。

起動
----

argv は ``agent -p --output-format stream-json --trust -f [--sandbox disabled] --model <slug> [args...]``。
``--sandbox disabled`` は ``writes = false`` の役割だけに付け、``writes = true`` の役割は #752 の前と同じく
``-f`` だけで起動する。
prompt は stdin から渡し、argv には含めない。

- ``-p`` … 非対話 print モード。
- ``--output-format stream-json`` … 1 行 1 イベントの JSONL。
  単一 JSON の ``json`` でもよいが、init イベントで実測 model と
  session_id が早く確定し、tool イベントも観測できる stream-json を採用した。
- ``--trust`` … 新規 worktree で必須。無いと ``Workspace Trust Required``
  で停止する。adapter は常に付ける。
- ``-f`` … 利用者の allowlist（``cli-config.json`` の ``permissions.allow``）に無いシェルのコマンドも、
  確認なしで実行する。CLI のヘルプでは、明示的に拒否したもの（``permissions.deny``）は引き続き拒否される。
- ``--sandbox disabled`` … ``writes = false`` の役割で Cursor の sandbox を使わない。CLI のヘルプでは、
  利用者の設定（``sandbox.mode``）を上書きする。利用者が対話用に sandbox を有効にしていても、同じ起動になる。
- ``--model`` … slug 指定。``--list-models`` で確認した実在値のみ使う
  （``auto``、``grok-4.7-xhigh`` など）。``model[effort=high]`` のブラケット指定も受理される。

``--mode ask``・``--mode plan`` は使わない。どちらも読み取り専用で、シェルのコマンドを拒否する。
#752 までは ``writes = false`` の役割を ``--mode ask`` で起動していたので、PR レビュー（``inspect``）の担当は
pr-review の helper（``review_run.py prepare``・``complete``）を実行できず、PR 修正ループで毎回 rejected になった。
``writes`` は runner の指示であって sandbox ではない（``runner.py`` が依頼の冒頭にそう書く）。
claude-code・devin・pi も、``writes`` によらずシェルを使える同じ起動にしている。

``result_shape = "json"`` の役割では、依頼プロンプトの直後（スキル行より前）に
``Answer with a single JSON object as your final message.`` を付ける。
``role.skills`` があるときは prompt に ``Use the following skills: <name>.`` 行を加える。
``agent.skill_sources`` を設定した場合は、設定順で最初に実在する
``<source>/<スキル名>/SKILL.md``（source は work_dir 相対または絶対）を解決し、
その絶対パスで読み込むよう明示する行を加える。この設定パスを native discovery より優先させる。
絶対パスのスキル名、``..`` を含む名前、解決後に source ディレクトリの外へ出る symlink は
設定解決に採用せず、ネイティブ探索への依頼にフォールバックする。
実在しない source はそのまま native discovery に依頼し、バージョンを推測しない。
ファイルの複製・導入は行わない。

sandbox の観測
--------------

2026-10-19 UTC、``agent sandbox run``（``workspace_readwrite`` の方針）で、モデルを呼ばずに確かめた。
``2026.10.16-e3cb207`` と ``2026.10.18-ea085cb`` で同じ結果だった。
cwd は、親の ``tmp/agents/`` の下に作った一時リポジトリの linked worktree、HOME は一時ディレクトリに隔離した。``--sb-debug`` が出力した方針は、``networkPolicy.default`` が ``deny``、
追加の読み書き・読み取りのパスは無し。

.. list-table::
   :header-rows: 1

   * - 操作
     - 結果
   * - cwd（worktree）の中への書き込み
     - 許可
   * - ``/tmp`` の下への書き込み（``mktemp -d``）
     - 許可
   * - worktree の外（``/tmp`` 以外）への書き込み
     - 拒否
   * - リポジトリの共有 ``.git`` への書き込み（``git worktree add``）
     - 拒否
   * - HOME の下（``/tmp`` 以外）への書き込み
     - 拒否
   * - worktree の外の読み取り、``uv --version``
     - 許可

確かめる場所を ``/tmp`` の下に置くと、``/tmp`` が書き込み可なので、どの書き込みも許可される。

同じ日に、runner を使わず ``agent -p`` を直接起動し（``2026.10.18-ea085cb``、model ``auto``、
cwd は同じ形の linked worktree）、
シェルで worktree の外（``/tmp`` 以外）のファイルを ``touch`` させた。

.. list-table::
   :header-rows: 1

   * - 起動
     - 結果
   * - ``--sandbox enabled``（``-f`` なし）
     - シェルは確認なしに sandbox の中で実行され、``Permission denied`` で失敗した
   * - ``-f --sandbox enabled``
     - 成功した（2 回。一時リポジトリの外も含む）。``-f`` のときは sandbox が掛からない

PR レビューの担当は、親の ``reviews/`` の保存先、Git の共有ディレクトリ（保存ロック・レビュー用 worktree の登録）、
uv のキャッシュに書き、PR の取得にネットワークを使う（``review_run.helper_write_exceptions``）。
sandbox の中ではこれらが拒否されるので、adapter は ``writes = false`` の役割を ``--sandbox disabled`` で起動する。
``-f`` が sandbox を外すことは文書に無く、版によって変わりうるので、この挙動に頼らずに明示する。
CLI は実行の途中でも自動更新される（``~/.local/share/cursor-agent/versions/`` に版ごとに置かれ、
``agent`` の symlink が切り替わる）。runner の担当がどの版で動くかは起動の時点で決まる。
書き込み先を足すには sandbox の方針のファイル（``~/.cursor/sandbox.json``・``.cursor/sandbox.json``）が要り、
利用者の設定か、レビューする worktree を書き換えることになるので使わない。

出力形式
--------

- ``{"type": "system", "subtype": "init", "session_id": "...", "model": "..."}`` …
  session_id と実測 model の取り出し元。model は ``Auto`` や
  ``Grok 4.7 256K Extra High`` のような表示名。
- ``{"type": "result", "subtype": "success", "is_error": false, "result": "..."}`` …
  最終応答。``is_error: true`` または result 不在は response_failed。

``result`` イベントから最後に取得できた文字列の ``result`` を、失敗時も ``response_sink.text`` に入れる。
該当する本文が無ければ ``response_missing``、本文がありいずれかの ``result`` イベントが ``is_error: true`` なら ``response_not_completed`` とする。
JSON の役割では、この文字列をそのまま ``first_json_object`` に渡し、抽出に成功した場合は最初の非空 object を payload にする（ ``70bc280b`` 時点）。
先頭を選ぶのは互換性のための例外で、詳細は `JSON 結果の抽出規則 <../json-results.rst>`__ を参照。

identity
--------

- ``session_id`` / ``model`` … ``system.init`` イベントの値。
- ``provider`` / ``effort`` / ``cli_version`` … イベントに出ないため常に null。
  CLI 版は ``agent --version`` でしか取れず、adapter は推測しない。
- ``skill_versions`` … ``tool_call`` の ``subtype: completed`` が返した
  ``readToolCall.result.success`` を読み込み成功の観測として使う。記録には
  ``content``・``exceededLimit: false``・``isEmpty`` 無しという完了結果、
  ``startLine: 1`` かつ ``endLine`` が ``totalLines`` に一致する ``readRange``
  （部分範囲や上限超過は不明のまま）、結果が返した ``path`` 全体の
  ``**/skills/**/SKILL.md`` 一致、そして ``content`` が実在ファイルの生バイトを
  UTF-8 として厳密にデコードした内容との完全一致を要する。満たす場合だけ
  SHA-256 を記録する。開始イベント、``args.path`` だけの呼び出し、失敗結果、
  削除・内容変更・内容欠落、本文や prompt echo の構造化フィールド・shell
  コマンドへの言及では版を不明のままにする。
  対応する読み込み成功が観測できなければ空 map。

認証と失敗
----------

- 未ログインは ``not logged in`` / login 系文言 → ``awaiting_authentication``。
  無効な API キー（``API key is invalid``）も同じ状態にする（#1225）。
- ``Workspace Trust Required`` / trust 要求 → ``awaiting_approval``。
- 文言判定は、stderr・JSON を解釈できない stdout 行・``error`` イベント・
  ``is_error`` の ``result`` イベントにだけ適用する。イベントとして解釈できた
  応答本文や prompt の echo の文言では失敗扱いしない。
- ``is_error`` の ``result`` イベントの ``result`` が、同じ列の ``assistant`` イベントの
  本文（すべてを順に連結したもの、または最後の本文。前後の空白を除いて比べる）と
  一致するときは、``result`` を除いたイベントだけを照合する（#1063。モデルの本文の
  認証・承認の語で、別の理由の失敗を認証待ち・承認待ちにしない）。一致しないとき、
  ``assistant`` イベントが無いとき（``result`` だけの列）は、今までどおり行全体を照合する。
  ``--stream-partial-output`` を ``args`` に足すと、重複する ``assistant`` イベントで
  一致しなくなり、行全体の照合に戻る。
- 観測（2026-11-21、CLI 2026.11.19-f005e9d、実資格情報なし）: 未ログインは stdout が
  0 行で、stderr に ``Error: Authentication required. Please run 'agent login' first,
  or set CURSOR_API_KEY environment variable.`` を出して終了コード 1
  （``awaiting_authentication``）。架空の無効なキーも stdout は 0 行で、stderr に
  ``⚠ Warning: The provided API key is invalid.``（ANSI の色指定で囲まれる）、
  ``The API key was loaded from the CURSOR_API_KEY environment variable.``、
  ``Please check you have the right key, create a new one, or authenticate without it.``
  の 3 行を出して終了コード 1。1 行目が認証パターンに一致し
  ``awaiting_authentication`` になる（#1225 で語順 ``api key is invalid`` を足した。
  #1063 の時点では一致せず ``response_failed`` だった）。
  成功した実行の ``assistant`` と ``result`` の対応は、公式文書の定義
  （``result`` は assistant の応答本文の連結）に基づき、実出力では確かめていない。
- モデル側の拒否（``is_error: false`` だが拒否文を返す）は成功扱いせず、
  result が要求 JSON 形状を満たさなければ response_failed。

実機 run（実行器経由、読み取り専用）
------------------------------------

対象: 一時 git リポジトリの ``TARGET.txt`` を読み ``{"marker": 8642}`` を返す inspect 役割。

- ``cursor``（model ``auto``）: ``success``、payload ``{"marker": 8642}``、
  所要 15.5 秒、実測 model ``Auto``、session_id ``3f46e063-93fd-4caf-b09a-26f8722f7fa0``。
- ``cursor-grok47``（model ``grok-4.7-xhigh``）: ``success``、payload ``{"marker": 8642}``、
  所要 17.5 秒、実測 model ``Grok 4.7 256K Extra High``、
  session_id ``33373a4b-95a0-40c6-8293-18ee64d191b6``。
- 両 run でスキル読み込みは観測されず、skill_versions は空 map。

追加の実機確認（指定スキル・書き込み）
--------------------------------------

2026-10-07 UTC、adapter の修正 commit ``78b6201`` を隔離した checkout で実行した。
一時リポジトリの ``.agents/skills/audit-native`` と、ネイティブ探索外の
``agent.skill_sources`` の ``audit-external`` を ``role.skills`` に指定した。

- 両 SKILL.md の完全な成功 read イベントと、本文にだけ記した2つのマーカーを含む
  最終 JSON を観測。``skill_versions`` は両ファイルの SHA-256 と一致した。
  所要21.4秒、exit 0、実測 model ``Auto``。
- 書き込みロールでは ``RESULT.txt`` の期待した生バイトと ``written: true`` を確認。
  CLI がネイティブスキルも自動適用したため、最終 JSON にはマーカーも含まれた。
  所要28.1秒、exit 0。全 run で終了確認済み、他 checkout の変更なし。

実機 run（#752）
----------------

2026-10-19 UTC、#752 の adapter（``-f --sandbox disabled``）で、runner 経由で実行した。
役割はすべて ``writes = false`` の ``inspect``。利用者の ``cli-config.json`` は ``sandbox.mode = "disabled"``、
allowlist は ``Shell(ls)`` だけで、実行の前後で ``sandbox``・``approvalMode``・``permissions`` の値は変わらなかった。

- 読み取り専用の一般の依頼（「実機 run（実行器経由、読み取り専用）」と同じ課題）:
  ``2026.10.16-e3cb207`` では ``cursor`` が ``success``、payload ``{"marker": 8642}``、所要 27.9 秒、
  実測 model ``Auto``。``cursor-grok47`` は ``success``、同じ payload、所要 30.5 秒、
  実測 model ``Grok 4.7 256K Extra High``。``2026.10.18-ea085cb`` では両方 ``success``、所要 26.2 秒ずつ。
  ``outside_changes`` はどれも空。
- シェル: ``date -u +%Y``、``uv --version``、``mktemp -d`` で作ったディレクトリへの書き込み・読み取り・削除を依頼した。
  両方 ``success`` で、3 つとも ``shellToolCall`` が exit 0 を返した
  （payload ``{"year": "2026", "uv": "uv 0.13.1 (x86_64-unknown-linux-gnu)", "tmp": "ok"}``）。
  所要は ``2026.10.16-e3cb207`` で ``cursor`` 36.2 秒・``cursor-grok47`` 49.9 秒、
  ``2026.10.18-ea085cb`` で 40.6 秒・43.6 秒。runner の worktree は変わらず、``outside_changes`` はどれも空。
- PR レビュー: PR #753 の HEAD ``c75aeb4`` を、その PR の版の ``loop.py`` から
  ``start --assign inspect=cursor-grok47`` → ``cycle-begin`` → ``review`` で実行した
  （``2026.10.18-ea085cb``、loop の run ``c0df9de31854497394fa976f673b9316``）。
  cursor-grok47 は pr-review の prepare → complete → cleanup まで完了し、loop は ``accepted`` にした。
  レビューの所要 670.4 秒、loop の review の所要 763.7 秒、実測 model ``Grok 4.7 256K Extra High``、
  prepare に渡したモデル名は ``Grok 4.7``、指摘 0 件。cleanup は ``success``、``outside_changes`` は空、
  残した資源は無し。確認のための run なので、計画の前に ``finish --abort`` で終えた。

共有のバックグラウンドのプロセス
--------------------------------

2026-11-18〜19 に Issue #1071 の観測を試みた（``2026.11.17-f532c45``）。方法は
probe（``tools.agent_runner.evals.issue_1071_probe``）で runner の CLI を包み、
runner が送った signal と supervisor の子孫を記録する。起動の例は
`「期限と保持」 <../interfaces.rst>`_ にある。依頼は ``roles.inspect``
（``result_shape = "json"``、読み取りだけ）で、``git rev-parse HEAD`` を 1 回
実行させた。

``cursor_auto_default``（``agent``）は awaiting_authentication、exit 1、
stop_confirmed true、1.9 秒。CLI が認証されていない（``agent status`` は
``Not logged in``）。認証の失敗までに観測できた範囲は ``bash``（cursor-agent の
起動スクリプト）→ ``node``・``rg`` で、すべて自分で終わった。runner の送信は
0 件。同じ CLI の ``cursor_grok4_xhigh`` も同じ認証の状態なので試していない。

ヘルプに daemon・共有 server の選択肢は無い。adapter は
``agent -p --output-format stream-json ...`` を使う。

未観測の起動経路: cursor のすべての agent（認証されていない）。共有の
バックグラウンドのプロセスの有無は未確認。ログインした後に、この probe で
1 回観測し直す。

制約・既知の限界
----------------

- ``--trust`` を常に付けるため、trust 判断を人に委ねる運用はできない。
  新規ディレクトリで信頼済み扱いになる点を理解した上で使う。
- init の model は表示名であり API 名ではない。provider/effort/cli_version は
  この出力形式では観測できない。
- 応答に散文が混じる場合も、抽出に成功すれば ``first_json_object`` が返す最初の非空 object を payload にする（ ``70bc280b`` 時点）。
  拒否の条件と他のランタイムとの違いは `JSON 結果の抽出規則 <../json-results.rst>`__ を参照。
- ``writes = false`` は runner の指示であり、Cursor の sandbox でも OS でも保証しない。
  ``-f`` のため、担当はファイルを書き換えられる。ほかの checkout の変更は runner が報告し
  （識別した対象以外の監査できない登録は ``outside_changes``、対象とそれ以外の checkout の内容の変化・
  登録ごとの回収と対象自身の監査の失敗は ``unprotected_changes``）、
  runner の worktree の変更は回収のときに ``git worktree remove`` が拒否して残る（force で消さない）。
- ``-f`` でも、利用者が ``permissions.deny`` に書いたコマンドは拒否される（CLI のヘルプ）。
  helper が使うコマンド（``uv``・``git`` など）を拒否すると、PR レビューの担当は完了できない。
- ``self-review``・``fix-check`` は ``inspect`` と同じ起動だが、実機では ``inspect`` だけを確かめた。
- ``writes = true`` の役割は #752 の前と同じく ``--sandbox`` を付けないので、sandbox の扱いは利用者の設定
  （``sandbox.mode``）と ``-f`` の挙動に従う。

