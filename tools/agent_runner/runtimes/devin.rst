devin ランタイム（Devin CLI）
===============================

``runtime = "devin"`` の adapter（``tools.agent_runner.adapters.devin``）の
観測記録。実機は Devin CLI 3000.11.3 で確認した。

起動
----

``devin -p`` は stdin からプロンプトを読まない（stdin だけ渡すと
「needs a prompt」で失敗する）。そのため ``prepare`` は attempt 領域に
``prompt.txt`` を書き、``--prompt-file`` でパスを渡す。argv にプロンプト
本文は含めない。

.. code-block:: bash

   devin -p --prompt-file <attempt>/prompt.txt \
     --export <attempt>/export.json \
     --model <agent.model> --permission-mode dangerous \
     --respect-workspace-trust false --process-model in-process \
     <agent.args...>

``--respect-workspace-trust false`` は、信頼設定の無い worktree で
対話確認を出さずに実行するために必須。stdin としては空を渡す。
``result_shape = "json"`` の役割では、依頼プロンプトの末尾に
``Answer with a single JSON object as your final message.`` を付けてから
``prompt.txt`` に書く。

``--process-model daemon`` は、``devin`` コマンドが共有するバックグラウンドの
daemon の中で agent を動かす。daemon が無ければ、それを必要とした Devin が
自分で起動する。runner の Devin が、daemon が無く自分で起動したときは、
daemon は runner の Devin の子孫として観測される。既にある daemon に接続した
場合は子孫にならない。runner は担当の CLI の本体が終わった後、観測した子孫を
SIGTERM → SIGKILL で止めるため、担当の終了時に runner の後片付けが、担当が
起動した daemon を止める（``tools/agent_runner/process.py`` の ``_Tree``・
``_stop``。Issue #1071）。その daemon に相乗りしていたほかの Devin（別の
runner の担当、利用者が対話で起動した ``devin``）は出力なしで終わる。相乗りして
いた runner の Devin は終了コード 1 で終わって ``response_failed`` になる
（Issue #1062 の症状。PR #1061・#1056 と Issue #1012 の run で観測）。
Issue #1062 では「先に起動した別セッションの Devin が終わると daemon が止まる」
と説明していたが、実際に daemon を止めていたのは runner の後片付けだった。
daemon を起動した Devin が普通に終わっただけでは daemon は止まらない
（PR #1070 の観測）。

``--process-model in-process`` はこのコマンドの中で agent を動かし、daemon を
起動も利用もしない。runner の Devin が daemon を使わなければ、後片付けが止める
daemon は無く、ほかの daemon の停止にも巻き込まれない。対話で起動する
``devin`` の設定は変えない。``--process-model`` を付けないときの daemon の
利用有無は 2026-11-17 と 2026-11-18 の観測の間で変わった。adapter は
PR #1070 から常に ``in-process`` を明示するので、既定に依存しない
（「共有のバックグラウンドのプロセス」の節）。

``command``・``args`` に ``--process-model``・``--cloud`` を書かない。
``--process-model`` を書くと、adapter が付ける値と重複して CLI が起動を拒否する
（終了コード 2）。runner の devin はローカルの agent を前提にし、``--cloud`` は
使わない。

出力形式
--------

stdout
  最終回答のテキストのみ（本文）。
``<attempt>/export.json``
  ATIF-v1.7 の transcript。``schema_version``、``session_id``、
  ``agent``（``name`` / ``version`` / ``model_name`` / ``tool_definitions``）、
  ``steps``（``source`` が ``system`` / ``user`` / ``agent`` の
  ``message`` 列と ``tool_calls``）を持つ。

成功・失敗の判定
----------------

- stdout が非空白、かつ export が parse でき、かつ最後の
  ``source == "agent"`` step に非空白の ``message`` がある → stdout を
  result_shape に従って payload にする。
- 上記のどれかが欠ける → ``response_failed``。stderr に認証・承認の
  パターン（not logged in、workspace trust など）があれば
  ``awaiting_authentication`` / ``awaiting_approval`` を優先する。
- export が無い・壊れている場合も同じ経路で失敗に分類する。

stdout が空でなければ、export が無い場合も stdout の本文を ``response_sink.text`` に入れる。
stdout が空か読めなければ ``response_missing`` とする。
本文があり、export が無いか読めない、または最後の agent step に有効な ``message`` が無ければ ``response_not_completed`` とする。
完了条件を満たした場合、JSON の役割では stdout の本文から共有の ``json_object`` で結果を取り出す（ ``70bc280b`` 時点）。
抽出の詳細は `JSON 結果の抽出規則 <../json-results.rst>`__ を参照。

export.json の保持と redact
---------------------------

- ``<attempt>/export.json`` を receipt と同じ管理対象の保持物として扱う。
  ``Attempt`` に専用の path 項目は設けず、receipt_path と同じ attempt 領域の
  固定パスから導く。
- 停止確認後は receipt と同様に ``redact_file`` で、SECRET / TOKEN /
  CREDENTIAL / PASSWORD / API_KEY を含む名前の環境値（runner が観測したもの）
  を ``[REDACTED]`` に置き換えてから ``collect`` に読ませる。
- export ファイルが存在しない場合は redact 失敗とみなさず、
  ``response_failed`` など既定の収集判定にそのまま従う。
- symlink・特殊ファイル・置き換え失敗など安全に redact できない場合は
  ``export.json`` を ``sensitive_paths`` に報告し、その export を収集せず、
  成功に分類しない。
- 停止未確認の場合は export を読み書きせず、receipt とともに
  ``sensitive_paths`` に報告する。fallback も開始しない。
- 通常の動作は変えない: 秘密を含まない export は内容がそのまま残り、
  実測 identity の解析も従来どおり行う。

identity の取り出し
-------------------

- ``model``: export の ``agent.model_name``。
- ``session_id``: export の ``session_id``。
- ``cli_version``: export の ``agent.version``。
- ``skill_versions``: export の ``tool_calls`` 内に現れた ``SKILL.md``
  パス（関数名に skill を含む呼び出しの引数も含む）を実ファイルへ解決して
  ``sha256:<hex>`` で記録する。
- export が得られない場合、設定の値から推測せず全項目を null / 空 map にする。

実機完走の観測
--------------

run_workflow 経由（雛形 ``workflows.review`` の inspect を
``--assign inspect=devin-swe`` で単一実行、対象は読み取り専用の指示を
受けた detached worktree）で完走した。

- agent: ``devin-swe``（command ``devin``、設定 model ``swe-2-max``）
- 実測 model: ``SWE-2 Max``、cli_version ``3000.11.3``
- session_id: ``frill-slug``
- 結果: success（exit_code 0、stop_confirmed true、elapsed 約 15.7 秒）
- payload: 依頼した JSON object が返った。認証・承認待ちは発生しなかった。

in-process の観測（3000.13.4）
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

2026-11-17 に Devin CLI 3000.13.4 で、``--process-model in-process`` を付けた
``devin -p --prompt-file ... --export ... --model swe-2-medium
--permission-mode dangerous --respect-workspace-trust false`` を実行した。

- 終了コード: 0
- stdout: 依頼した JSON object が返った。
- export: ``session_id`` は ``vaulted-canary``、``agent.version`` は
  ``3000.13.4``、``agent.model_name`` は ``SWE-2 Medium``。最後の step の
  ``source`` は ``agent``。
- ``collect`` の成功判定と識別情報の取り出しは、この export でもそのまま動いた。

同じ日に、daemon を使う別の Devin と並行させた代表例を実行した。

- A（別セッションの代わり）: ``devin -p ... --process-model=daemon`` を
  11:45:31Z に起動した。daemon は無かったので A が起動した
  （pid 1054812、session ``freckle-ball``）。A は 11:45:41Z に終了コード 0 で
  終わった。``--process-model daemon`` と空白で区切ると、``daemon`` が
  サブコマンドとして解釈され、``devin daemon`` のヘルプを出して終わる。
  daemon を明示するときは ``=`` でつなぐ（adapter の ``in-process`` は
  サブコマンド名ではないので影響しない）
- B（runner の担当）: daemon の起動を確かめた後の 11:45:32Z に、
  feature worktree の runner（``python -m tools.agent_runner run``、
  ``result_shape = "json"`` の inspect）で起動した。A の終了の後も続き、
  11:46:25Z に ``success``（exit_code 0、stop_confirmed true、約 50 秒）で
  終わった。identity は model ``SWE-2 Medium``、session_id
  ``endurable-duckling``、cli_version ``3000.13.4``
- daemon のログ（``devin daemon ... listening`` を含む
  ``devin_20261117-204531_1054812.log``）に出たセッションは A だけで、
  B の session は B 自身のプロセスのログ（``..._1055272.log``）にだけ出た
- A の終了で daemon は止まらなかった（B の終了後もセッション 0 件で
  動いていた）ため、B の実行中の ``devin daemon shutting down`` は
  観測できなかった。巻き込まれないことは、B が daemon を使っていない
  ことで判定した。A の daemon は runner の外で起動した A の子孫であり、
  runner の担当（B）の子孫ではないので、runner の後片付けの対象ではない。
  これは「起動」の節の原因の訂正と矛盾しない（daemon を起動した Devin が
  普通に終わっただけでは daemon は止まらない）

共有のバックグラウンドのプロセス
--------------------------------

2026-11-18〜19 に Issue #1071 の観測をした。方法は probe
（``tools.agent_runner.evals.issue_1071_probe``）で runner の CLI を包み、
runner が送った signal と supervisor の子孫を記録する。この方法での観測は
陽性対照と今の adapter の節に限る。起動の例は
`「期限と保持」 <../interfaces.rst>`_ にある。依頼は ``roles.inspect``
（``result_shape = "json"``、読み取りだけ）で、``git rev-parse HEAD`` を 1 回
実行させた。観測の間隔は 10ms、``--linger`` は 3 秒。各試行の直前に
``devin daemon status`` で daemon が動いていないことを確かめた。

Issue #1071 の再現（2026-11-17、1 回中 1 回）
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

修正前の adapter（``092fd9c``、``--process-model`` なし）、Devin CLI 3000.13.4。
probe ではなく、Issue #1062 の調査の timeline・poll と devin のログで観測した。

- runner の Devin（B、session ``acute-hero``、success、約 5 秒）が 12:20:31Z に
  daemon（pid 1125007）を起動した
- ``--process-model=daemon`` の ``devin -p``（C、session ``jungle-bearskin``）が
  12:20:32Z に相乗りした
- B の後片付けの 12:20:36.027Z に ``devin daemon shutting down``。C は stdout が
  空、stderr が ``Error: Operation canceled by user`` で終わった（Issue #1062 の
  コメントの事例と同じ）
- データ源: ``~/.local/share/devin/cli/logs/devin_20261117-122031_1125007.log``、
  ``tmp/agents/issue-1062-rootcause._4waewf7/`` の timeline・poll

陽性対照（2026-11-18、修正前の adapter ``092fd9c``）
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

- A（``--process-model`` なし、CLI 3000.14.30821）: ``devin -p`` は子に
  ``devin acp --process-model=in-process`` を起動し、daemon を使わなかった。
  runner の送信 0 件。success、stop_confirmed true、5.4 秒
- B（A と同じで、CLI だけ Issue の基準値の版の 3000.13.4 の実行ファイル）:
  A と同じ
- C（A の agent の args に ``--process-model=daemon`` を足し、#1062 の起動の形を
  明示。CLI 3000.14.30821）: ``devin daemon``（setsid で自分の session を作る。
  共有の socket ``~/.local/share/devin/cli/daemon/daemon.sock`` を listen）が
  runner の Devin の子孫として観測された。CLI の本体の終了後に runner が
  SIGTERM を送り（送信の結果 ok）、daemon は止まった。run の後
  ``devin daemon status`` は ``no devin daemon is running``。success、
  stop_confirmed true、5.3 秒。2026-11-18T20:00:00Z〜20:00:15Z

C は「runner の後片付けが共有の daemon を止める」既知の陽性を記録できた。
共有の根拠は ``devin --help`` の「daemon: In the background daemon, shared by
``devin`` commands and started if needed」と、``devin daemon --help`` の
「Manage the background agent daemon that ``acp`` clients share」。

A・B は daemon を使わなかった。2026-11-17 の再現（同じ 3000.13.4・同じ修正前の
adapter）では、``devin -p`` の子の ``devin acp`` が daemon（pid 1125007）を
起動して中継していた（``~/.local/share/devin/cli/logs/devin_20261117-122031_1124907.log``
の ``devin acp: relaying to daemon``）。2026-11-18 は同じ版でも daemon を
使わなかった。Devin の設定ファイル（``~/.config/devin/config.json``）・
``app_state.json``・ログの unleash flags に差は無く、``--process-model`` を
付けないときの既定が変わった原因は手元では確かめられない。今の adapter は
``--process-model in-process`` を明示するので、CLI の既定がどちらでも daemon を
起動・利用しない。

今の adapter（2026-11-18〜19、CLI 3000.14.30821）
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

``devin_swe2_medium``（command ``devin``）。success、exit 0、stop_confirmed true、
7.9 秒（session ``small-akubra``、SWE-2 Medium）。runner の送信 0 件。
``devin -p --process-model in-process`` → ``devin acp --process-model=in-process``
（同じ session）→ シェル。すべて CLI の本体の終了までに自分で終わった。
setsid した子孫なし。listen なし。

SWE-2 Flash Max（2026-11-23、CLI 3000.14.30821）
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

雛形 ``.devcontainer/agent-runner.toml`` の写しに ``after_run`` の無い
``workflows.audit`` を足し、``--template`` で渡した。
``run --workflow audit --assign inspect=devin_swe2-flash_max`` を 1 回実行した。
``inspect``（``result_shape = "json"``）への依頼は読み取りだけで、
``git rev-parse HEAD`` を 1 回実行し、``{"head": "<SHA>"}`` だけを返す内容である。

- agent: ``devin_swe2-flash_max``（command ``devin``、設定 model ``swe-2-flash-max``）
- 実測 model: ``SWE-2 Flash Max``（export の ``agent.model_name``）
- session_id: ``maroon-gear``
- 結果: run と試行の state はともに ``success``（``exit_code`` 0、
  ``stop_confirmed`` true、約 10.9 秒）

SWE-2.1 Max / High / Medium（2026-11-26、CLI 3000.15.14）
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Devin CLI は ``devin 3000.15.14 (cfa79668e1a5)``。
``devin models list --format json`` で、``family_uid`` が ``swe-2-1`` の
``swe-2-1-max``（SWE-2.1 Max）、``swe-2-1-high``（SWE-2.1 High）、
``swe-2-1-medium``（SWE-2.1 Medium）を確認した。

変更後の ``.devcontainer/agent-runner.toml`` の写しに ``after_run`` の無い
``workflows.audit`` を足し、``--template`` で渡した。``with_keys.py`` 経由で
各 agent を ``inspect`` に単独で割り当て、``run --workflow audit`` を各 1 回、
計 3 回実行した。読み取り専用の短い依頼で、``git rev-parse HEAD`` を 1 回
実行し、``{"head": "<SHA>"}`` だけを返すようにした。検証時だけ ``PATH`` の先頭に
一時ラッパーを置き、実際に渡された ``--model`` の UID を記録した。ラッパーは
引数を変更せずに実機の ``devin`` を ``exec`` した。

各実行で、設定したモデルの UID と実測した ``--model`` の UID は一致し、
``export.json`` の ``agent.version`` は ``3000.15.14`` だった。

- ``devin_swe2_max``: UID ``swe-2-1-max``、``agent.model_name`` は
  ``SWE-2.1 Max``、``session_id`` は ``goldenrod-trunk``、約 19.6 秒。
- ``devin_swe2_high``: UID ``swe-2-1-high``、``agent.model_name`` は
  ``SWE-2.1 High``、``session_id`` は ``future-epoch``、約 8.2 秒。
- ``devin_swe2_medium``: UID ``swe-2-1-medium``、``agent.model_name`` は
  ``SWE-2.1 Medium``、``session_id`` は ``atlantic-woodpecker``、約 10.9 秒。

3 回とも ``result.json`` の ``state`` / ``results[].state`` /
``results[].attempts[].state`` はすべて ``success`` で、``exit_code`` は 0、
``stop_confirmed`` は true だった。

``export.json`` に推論レベルを示す独立した項目はなく、``identity.effort`` は
``null`` で、``receipt.json`` は生成されなかった。推論レベルは
``devin models list --format json`` の UID と表示名の対応を、実測した
``--model`` の UID と ``agent.model_name`` に照らして確認した。

ヘルプの選択肢と判定
~~~~~~~~~~~~~~~~~~~~

ヘルプには ``--process-model <daemon|in-process>``（daemon は「shared by
``devin`` commands and started if needed」）と ``devin daemon start/stop/status``
（「that ``acp`` clients share」）がある。adapter は ``--process-model in-process``
を明示する（PR #1070）。

今の adapter・既定の設定では、担当の子孫として共有のバックグラウンドのプロセスが
起動されることは無く、該当しない。対策は ``--process-model in-process``
（PR #1070 で実装済み）。runner の Devin が daemon を起動も利用もしないので、
後片付けが止める daemon が無く、ほかの daemon の停止にも巻き込まれない。
devin のほかの agent も同じ ``command`` で起動するので、未観測の起動経路は無い。

既知の制限
----------

- stdin はプロンプト輸送に使えないため、attempt 領域の ``prompt.txt`` に
  書き出す。prompt 内容は資格情報を含めないこと。
- ATIF の ``tool_calls`` は export の実構造に依存する。形式が変われば
  skill_versions の観測は空になる。
- CLI の version を stdout に出す経路は無く、cli_version は export 由来。
