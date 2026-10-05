.. _herdr_pr_review_interfaces:

====================================
herdr-pr-review 共通インターフェース
====================================

.. _herdr_pr_review_interfaces_overview:

概要
====

``tools/herdr_pr_review`` の後続の子（herdr-cli #449、orchestrator #450、integration #451）が共有する型・関数の署名と失敗時の意味を定める。
各担当はこの文書と foundation（#448）のモジュールを読めば、兄弟の子の実装を待たずに fake で実装と試験を進められる。
型と関数の実体は各モジュールにあり、この文書はそれらの署名と意味の定義元である

.. _herdr_pr_review_interfaces_scope:

目的と境界
==========

herdr-pr-review は、herdr のタブに pr-review のエージェント群を起動し、全レビュアーの完了後に review-fix-planning を起動するツールである。
この文書では、herdr が起動と状態を判定する AI エージェントの1体を「エージェント」と呼ぶ。
1つのペインで1体のエージェントを動かす枠を「スロット」と呼び、herdr が判定したエージェントの種類を表す値（ ``claude`` など）を「種別」と呼ぶ。
ツールは親リポジトリ ``usaturn/maatlog-poc`` 限定であり、公開リポジトリ ``usaturn/maatlog`` へは同期しない

次の境界を型と関数で固定する

- 起動コマンドはコードに持たない。
  利用者の個人設定だけに書き、個人設定が無ければ何も起動せずに停止する
- herdr が種別を判定できないペインには、上書き欄があっても指示を送らない
- ``prompt_agent`` が ``timeout`` になった送信は届いた可能性があるものとして扱い、同じ文字列を再送しない
- 同じ PR のタブまたはエージェントがすでにあれば、何も作らずに停止する
- 通常の検証（ ``./scripts/ci/verify-devenv.sh`` と CI の ``devenv`` job）は fake だけを使い、実際の herdr もエージェントも起動しない
- herdr の型の根拠は ``herdr_behavior.rst`` と ``tests/fixtures/herdr/`` の観測（herdr 0.9.1、protocol 22）である。
  未観測の挙動は `未確認の事項`_ に分けて書く

.. _herdr_pr_review_interfaces_modules:

モジュールと所有者
==================

後続の子は ``tools.herdr_pr_review.*`` を絶対形（ ``from tools.herdr_pr_review.models import ...`` ）で直接 import する。
共通の ``conftest.py`` や登録用の registry は作らない

.. list-table:: モジュールと所有者
   :header-rows: 1
   :widths: 2 1 5

   * - ファイル
     - 所有者
     - 持つもの
   * - ``models.py``
     - foundation（#448）
     - 基底 ``StrictModel`` 、例外の基底 ``HerdrPrReviewError`` と ``RunConflictError`` 、 ``Repository`` 、 ``PullRequestTarget`` 、 ``AgentEntry`` ・ ``ReviewConfig`` ・ ``SkillSyntax`` と定数、 ``contains_control_character`` 、 ``Clock`` ・ ``SystemClock`` 、結果型（ ``SlotRole`` ・ ``SlotStatus`` ・ ``SlotResult`` ・ ``RunStatus`` ・ ``RunResult`` ）
   * - ``herdr.py``
     - foundation（#448）
     - ``AgentStatus`` と状態の集合、 ``SplitDirection`` 、 ``HerdrErrorCode`` ・ ``HerdrError`` 、応答の型（ ``AgentInfo`` ・ ``TabInfo`` ・ ``PaneInfo`` ・ ``CreatedTab`` ）、 ``AGENT_NAME_PATTERN`` 、 ``CommandResult`` ・ ``CommandRunner`` 、 ``HerdrClient`` Protocol
   * - ``config.py``
     - foundation（#448）
     - 個人設定の場所の解決、個人設定と書式表の読み込み、 ``ConfigError`` ・ ``ConfigNotFoundError`` と定数
   * - ``instructions.py``
     - foundation（#448）
     - ``parse_target`` 、命名（タブ名・エージェント名・接頭辞）、スキルの args、 ``build_instruction`` 、 ``TargetError`` ・ ``NamingError`` ・ ``InstructionError``
   * - ``fake_herdr.py``
     - foundation（#448）が作成。以後の編集は `変更手順`_ に従う
     - ``FakeClock`` ・ ``ScheduledClock`` 、筋書きの型（ ``StatusStep`` ・ ``AgentScript`` ・ ``LaunchFailure`` ）、 ``FakeCall`` 、 ``FakeScenarioError`` 、 ``FakeHerdr``
   * - ``skill_syntax.toml``
     - foundation（#448）
     - 種別ごとのスキル呼び出しの書式表
   * - ``interfaces.rst``
     - foundation（#448）
     - この文書
   * - ``herdr_behavior.rst`` ・ ``tests/fixtures/herdr/``
     - probe（#447）
     - herdr の実機挙動の記録と応答の fixture。後続の子は読み取りだけ行う
   * - ``herdr_cli.py``
     - herdr-cli（#449）
     - ``CliHerdrClient`` （ ``HerdrClient`` の実装）
   * - ``orchestrator.py`` ・ ``artifacts.py``
     - orchestrator（#450）
     - ``run_review`` と成果物の検出。公開名は `orchestrator の公開名`_ を参照
   * - ``cli.py`` ・ ``__main__.py``
     - integration（#451）
     - 利用者が実行する入口。 ``HERDR_ENV`` の確認と ``HERDR_WORKSPACE_ID`` の取得を含む

.. _herdr_pr_review_interfaces_types:

共通型
======

本ツールが生成・検証する型は ``models.StrictModel`` を基底にする。
``StrictModel`` は未知のフィールドと NaN・inf を拒否し、生成後は変更できない（ ``extra="forbid"`` 、 ``frozen=True`` 、 ``allow_inf_nan=False`` ）。
pyright strict が別モジュールの ``_`` 始まりの名前の import を拒否するため、基底を公開名にしている。
herdr の応答に由来する型だけは未知のキーを保持する（ `herdr の型`_ を参照）

.. _herdr_pr_review_interfaces_errors:

例外
----

すべての例外は ``models.HerdrPrReviewError`` （ ``Exception`` の派生）を基底にする。
integration の CLI はこの基底でまとめて捕捉できる

.. list-table:: 例外
   :header-rows: 1
   :widths: 2 1 4 2

   * - 例外
     - 定義
     - 送出する場面
     - 保持する属性
   * - ``ConfigError``
     - ``config.py``
     - 個人設定・書式表のファイルが読めない（UTF-8 でない場合を含む）、TOML として不正、モデルの検証に失敗
     - ``path: Path``
   * - ``ConfigNotFoundError`` （ ``ConfigError`` の派生）
     - ``config.py``
     - 個人設定のファイルが無い
     - ``path: Path``
   * - ``TargetError``
     - ``instructions.py``
     - PR の指定を解釈できない、対象外のリポジトリ
     - ``spec: str``
   * - ``NamingError``
     - ``instructions.py``
     - 生成した名前が herdr の名前規則に合わない
     - ``name: str``
   * - ``InstructionError``
     - ``instructions.py``
     - 種別が ``unknown`` ・空、書式表に無い種別、スキル名や args が不正
     - ``command: str`` ・ ``kind: str`` ・ ``skill: str``
   * - ``HerdrError``
     - ``herdr.py``
     - herdr の操作の失敗（ ``HerdrClient`` の全メソッド）
     - ``code: str`` ・ ``message: str`` ・ ``argv: tuple[str, ...]`` ・ ``exit_code: int | None``
   * - ``RunConflictError``
     - ``models.py``
     - 同じ名前のタブまたはエージェントがすでにある（orchestrator が何も作らずに送出する）
     - ``tab_label: str | None`` ・ ``agent_names: tuple[str, ...]``
   * - ``ArtifactError``
     - ``artifacts.py``
     - レビュー成果物の場所（親の main worktree の ``reviews/<owner>/<repo>/`` ）のディレクトリ・ファイルを読めない。 ``run_review`` が送出する時点は `ArtifactError`_ を参照
     - ``path: Path``

``RunConflictError`` は ``tab_label`` と ``agent_names`` の両方が空なら ``ValueError`` を送出する。
利用者に見せる例外メッセージは日本語であり、pydantic の組み込みメッセージは英語のまま使う

.. _herdr_pr_review_interfaces_target:

PR の指定の型
-------------

``Repository`` は ``StrEnum`` で、 ``PARENT = "usaturn/maatlog-poc"`` と ``PUBLIC = "usaturn/maatlog"`` の2値だけを持つ。
``PullRequestTarget(repository: Repository, number: int)`` の ``number`` は1以上の整数であり、文字列からの変換を受け付けない（strict）

.. _herdr_pr_review_interfaces_constants:

定数
----

.. list-table:: 共通の定数
   :header-rows: 1
   :widths: 3 1 2 4

   * - 名前
     - 定義
     - 値
     - 意味
   * - ``MAX_REVIEWERS``
     - ``models.py``
     - ``8``
     - レビュアーの上限件数
   * - ``DEFAULT_DETECT_TIMEOUT_SECONDS`` ・ ``MAX_DETECT_TIMEOUT_SECONDS``
     - ``models.py``
     - ``120`` ・ ``3600``
     - 検出待ちの既定値と上限（秒）
   * - ``DEFAULT_REVIEW_TIMEOUT_SECONDS`` ・ ``MAX_REVIEW_TIMEOUT_SECONDS``
     - ``models.py``
     - ``3600`` ・ ``86400``
     - レビュー待ちの既定値と上限（秒）
   * - ``KIND_PATTERN``
     - ``models.py``
     - ``^[a-z][a-z0-9_-]*$``
     - 書式表のキーにできる種別の文字列規則
   * - ``UNKNOWN_KIND``
     - ``models.py``
     - ``"unknown"``
     - herdr が種別を判定できないときの値。書式表のキーにできない
   * - ``AGENT_NAME_PATTERN``
     - ``herdr.py``
     - ``^[a-z][a-z0-9_-]{0,31}$``
     - herdr のエージェント名の規則。probe の ``invalid_agent_name`` の message と一致する
   * - ``SETTLED_STATUSES``
     - ``herdr.py``
     - ``idle`` ・ ``done`` ・ ``blocked``
     - ``agent wait`` の既定の待ち条件
   * - ``INPUT_READY_STATUSES``
     - ``herdr.py``
     - ``idle`` ・ ``done``
     - 入力を受け付ける状態
   * - ``PR_REVIEW_SKILL`` ・ ``REVIEW_FIX_PLANNING_SKILL``
     - ``instructions.py``
     - ``"pr-review"`` ・ ``"review-fix-planning"``
     - 送信するスキル名
   * - ``PUBLIC_PULL_URL_PREFIX``
     - ``instructions.py``
     - ``"https://github.com/usaturn/maatlog/pull/"``
     - 公開側の PR の URL の前半

``contains_control_character(value: str) -> bool`` は、改行・タブを含む制御文字（Unicode の Cc）を含むかを返す。
起動コマンド・指示・args の検証はこの関数を使う

.. _herdr_pr_review_interfaces_config:

個人設定と書式表
================

.. _herdr_pr_review_interfaces_config_file:

個人設定
--------

利用者は起動コマンドを個人設定の TOML に書く。
次は例であり、例の起動コマンドは利用者の個人設定の値である ::

    reviewers = ["ccd", "dev", "piccd", { command = "cur", instruction = "/{skill} {args}" }]
    planner = "ccd"
    detect_timeout_seconds = 120
    review_timeout_seconds = 3600

    [loop]
    max_iterations = 3
    hold_action = "skip"

.. list-table:: 個人設定のキー（ ``ReviewConfig`` ）
   :header-rows: 1
   :widths: 2 3 1 1 4

   * - キー
     - 型
     - 必須
     - 既定値
     - 検証
   * - ``reviewers``
     - 配列。要素は文字列（起動コマンド）または ``{ command, instruction }`` の table
     - 必須
     - なし
     - 1〜8件。順序がペインの並び順。前後と連続する空白の違いを除いて同じ起動コマンドのレビュアーを2人以上置けない（ ``instruction`` の違いは問わない）。同じモデルのレビューは同じ ``<モデル名>.md`` に保存され、後から保存する側が pr-review に拒否されるためである。起動コマンドが違っても同じモデルになる組み合わせは検出しない。planner はレビュアーと同じ起動コマンドでよい
   * - ``planner``
     - 文字列または ``{ command, instruction }`` の table
     - 必須
     - なし
     - レビュアーと同じ
   * - ``detect_timeout_seconds``
     - 整数
     - 任意
     - ``120``
     - 1〜3600。起動コマンドの実行から、エージェントが検出されて入力を受け付けるまでの上限
   * - ``review_timeout_seconds``
     - 整数
     - 任意
     - ``3600``
     - 1〜86400。レビュー指示の送信から完了までの上限
   * - ``loop.max_iterations``
     - 整数
     - 任意
     - ``3``
     - ``--loop`` の実装開始回数上限。1以上の厳格な整数
   * - ``loop.hold_action``
     - ``skip`` または ``fix``
     - 任意
     - ``skip``
     - ``--loop`` での Hold 指摘の扱い

``[loop]`` が無い場合も既定値が使われる。
``herdr-pr-review <PR> --loop`` だけが自動修正を有効にし、 ``--max-iterations`` / ``--hold-action`` は loop 専用である。
設定優先順位は CLI 引数、個人設定、組み込み値。
通常モードと単独 review/planning の挙動・承認規則は変えない

配列の要素は ``AgentEntry(command: str, instruction: str | None = None)`` になる。
次の規則で検証する

- 文字列だけの要素は ``{ command = <文字列> }`` と同じに扱う。
  ``[[reviewers]]`` の配列 table でも書ける
- ``command`` と ``instruction`` は、空白だけの文字列と制御文字を拒否する。
  ``agent prompt`` は本文の後に Enter を送るため、改行を含む指示は途中で送信されてしまう
- 上書き欄 ``instruction`` の置換欄は ``{skill}`` と ``{args}`` だけである。
  ``{args}`` を必須とし、 ``{skill}`` は任意とする。
  ほかの ``{`` と ``}`` を含む値は拒否する（リテラルの波括弧は書けない）
- 未知のキー（ ``reviewer`` などの綴り間違いを含む）は拒否する。
  秒の値は整数だけを受け付け、小数・真偽値・文字列を拒否する

.. _herdr_pr_review_interfaces_config_location:

個人設定の場所と読み込み
------------------------

.. code-block:: python

    resolve_config_path(env: Mapping[str, str], *, home: Path) -> Path
    load_config(path: Path) -> ReviewConfig
    load_skill_syntax(path: Path = DEFAULT_SKILL_SYNTAX_PATH) -> SkillSyntax

``resolve_config_path`` は次の順に場所を決める。
環境変数とホームディレクトリは引数で受け取り、プロセスの環境を読まない

#. ``env["HERDR_PR_REVIEW_CONFIG"]`` が空でなければ、そのパスを返す。
   値が ``~`` または ``~/`` で始まる場合は ``~`` を引数の ``home`` に置き換える。
   ``~user`` は展開せず、相対パスは呼び出し側の cwd 基準のまま返す
#. ``env["XDG_CONFIG_HOME"]`` が絶対パスなら ``<XDG_CONFIG_HOME>/herdr-pr-review/config.toml`` を返す。
   相対パスや空の値は XDG Base Directory の仕様どおり無視する
#. それ以外は ``<home>/.config/herdr-pr-review/config.toml`` を返す

``Path.expanduser()`` はプロセスの ``HOME`` を読むため使わない。
試験の結果が実行環境に左右されないようにするためである

``load_config`` はファイルが無ければ ``ConfigNotFoundError`` を送出する。
メッセージは解決したパス、雛形の場所 ``.devcontainer/herdr-pr-review.toml`` （定数 ``CONFIG_TEMPLATE_PATH`` ）、場所を変える環境変数 ``HERDR_PR_REVIEW_CONFIG`` （定数 ``CONFIG_ENV_VAR`` ）を含む。
雛形はリポジトリの ``.devcontainer/herdr-pr-review.toml`` にあり、 ``install_beforehand.bash`` は個人設定が無いときだけ既定の場所へコピーする（integration #451）。
起動コマンドの既定値はコードに持たず、設定が無い状態では何も起動しない

TOML として不正な場合、UTF-8 として読めない場合、ディレクトリなどで読めない場合は ``ConfigError`` を送出する。
モデルの検証に失敗した場合も ``ConfigError`` を送出する。
pydantic の ``ValidationError`` を包むときは ``loc`` と ``msg`` だけを並べ、入力値を含めない。
上書き欄の未知の置換欄も、中身を示さずに置換欄の規則だけを示す。
起動コマンドに環境変数の代入などが書かれていても、その値をエラー表示へ転記しないためである

.. _herdr_pr_review_interfaces_skill_syntax:

書式表
------

``skill_syntax.toml`` は、herdr が判定した種別ごとのスキル呼び出しの書式を持つ ::

    [skill_syntax]
    claude = "/{skill} {args}"
    devin = "/devin:{skill} {args}"
    pi = "/skill:{skill} {args}"
    cursor = "/{skill} {args}"

4種類とも probe の判定値（ ``herdr_behavior.rst`` の結果の要約）が想定と一致し、回避手順なしで送信できた。
``load_skill_syntax`` は ``SkillSyntax(formats: dict[str, str])`` を返し、次を検証する

- TOML の最上位は ``skill_syntax`` の table だけを許す。
  ほかのキーは ``ConfigError`` にする
- キーは ``KIND_PATTERN`` に合う種別で、 ``unknown`` を拒否する
- 値は ``{skill}`` と ``{args}`` の両方を必須とし、ほかの波括弧と制御文字を拒否する
- 1件以上ある

既定の ``DEFAULT_SKILL_SYNTAX_PATH`` はパッケージ内の ``skill_syntax.toml`` の正規化した絶対パスである。
種別を追加するときは、herdr が実際に判定する値をキーにして ``skill_syntax.toml`` だけを変える

.. _herdr_pr_review_interfaces_instructions:

PR の指定・命名・指示の組み立て
===============================

``instructions.py`` の関数はすべて純粋関数であり、herdr もファイルも読まない

.. code-block:: python

    parse_target(spec: str) -> PullRequestTarget
    tab_label(target: PullRequestTarget) -> str
    agent_name_prefix(target: PullRequestTarget) -> str
    reviewer_agent_name(target: PullRequestTarget, position: int, kind: str) -> str
    planner_agent_name(target: PullRequestTarget, kind: str) -> str
    pr_review_args(target: PullRequestTarget) -> str
    pull_request_url(target: PullRequestTarget) -> str
    review_fix_planning_args(target: PullRequestTarget, *, review_dir: PurePosixPath | None = None) -> str
    build_instruction(entry: AgentEntry, *, kind: str, skill: str, args: str, syntax: SkillSyntax) -> str

.. _herdr_pr_review_interfaces_parse_target:

PR の指定
---------

``parse_target`` は前後の空白を除いてから次のように解釈する

.. list-table:: PR の指定の形式
   :header-rows: 1
   :widths: 3 2

   * - 入力
     - 解釈
   * - ``445`` 、 ``#445``
     - ``usaturn/maatlog-poc`` の 445
   * - ``<owner>/<repo>#<番号>``
     - 記載どおりのリポジトリ
   * - ``https://github.com/<owner>/<repo>/pull/<番号>`` と、その後ろに続く ``/files`` などのパス・ ``?`` のクエリ・ ``#`` の fragment
     - 記載どおりのリポジトリ

- 番号は ``[1-9][0-9]*`` とし、先頭の 0 を受け付けない
- owner と repo は大文字小文字を区別せずに比べ、 ``usaturn/maatlog-poc`` と ``usaturn/maatlog`` だけを受け付ける。
  それ以外は受け付けるリポジトリを示す ``TargetError`` になる
- ``http://`` 、 ``www.github.com`` 、 ``/issues/`` の URL は解釈できない指定として ``TargetError`` になる

.. _herdr_pr_review_interfaces_naming:

命名
----

.. list-table:: タブ名とエージェント名
   :header-rows: 1
   :widths: 3 2 2

   * - 関数
     - 親の PR（445）
     - 公開側の PR（12）
   * - ``tab_label(target)``
     - ``pr#445``
     - ``pub#12``
   * - ``agent_name_prefix(target)``
     - ``pr445-``
     - ``pub12-``
   * - ``reviewer_agent_name(target, position, kind)``
     - ``pr445-r1-claude``
     - ``pub12-r3-pi``
   * - ``planner_agent_name(target, kind)``
     - ``pr445-plan-claude``
     - ``pub12-plan-devin``

- ``position`` は1始まりの並び順であり、0以下は ``ValueError`` になる
- 生成した名前が ``AGENT_NAME_PATTERN`` に合わなければ、名前と規則を示す ``NamingError`` になる。
  種別に大文字や記号が含まれる場合と、番号が長く32文字を超える場合が該当する
- エージェント名には判定後の種別が入るため、起動前には完全な名前が分からない。
  orchestrator は ``agent_name_prefix`` で始まる名前を ``list_agents()`` から探し、同じ PR のエージェントが稼働中かを調べる

.. _herdr_pr_review_interfaces_args:

スキルの args
-------------

- ``pr_review_args`` は、親の PR なら ``#<番号>`` 、公開側の PR なら ``https://github.com/usaturn/maatlog/pull/<番号>`` を返す
- ``pull_request_url`` は ``https://github.com/<owner>/<repo>/pull/<番号>`` を返す
- ``review_fix_planning_args`` は通常 ``pull_request_url`` を返す（Issue #483。番号だけだと review-fix-planning は親の ``origin`` の PR として解決する）。
  ``review_dir`` を渡した場合は、その文字列（親の toplevel からの相対パス）を返す
- ``review_dir`` は相対パスで、 ``..`` を含まず、 ``.`` だけでなく、空白と制御文字を含まないこと。
  違反は orchestrator の誤りであり、利用者の入力の誤りではないため ``ValueError`` になる
- 対象のリポジトリの ``reviews/<owner>/<repo>/`` に ``#<番号>-`` のディレクトリが2件以上あるかの判定は orchestrator（ ``artifacts.py`` ）が行う。
  別のリポジトリの同じ番号のディレクトリは数えない

.. _herdr_pr_review_interfaces_build_instruction:

指示の組み立て
--------------

``build_instruction`` は次の順に処理する

#. ``kind`` が空または ``unknown`` なら ``InstructionError`` にする。
   上書き欄があっても送らない。
   判定できないペインはシェルなどが前面にある可能性があり、任意の文字列を送ると誤って実行されうるためである
#. ``skill`` が ``^[a-z][a-z0-9-]*$`` に合わない場合と、 ``args`` が空または制御文字を含む場合は ``InstructionError`` にする
#. ``entry.instruction`` があればそれを書式にし、書式表を引かない
#. 無ければ ``syntax.formats[kind]`` を書式にする。
   書式表に無い種別は ``InstructionError`` にする
#. 書式の ``{skill}`` と ``{args}`` を置換した文字列を返す。
   args に含まれる ``{skill}`` などの文字列は再び置換しない

``InstructionError`` のメッセージは、起動コマンド・判定された種別・スキル名を含む

.. _herdr_pr_review_interfaces_herdr:

HerdrClient
===========

.. _herdr_pr_review_interfaces_herdr_types:

herdr の型
----------

- ``AgentStatus`` は ``StrEnum`` で、 ``idle`` ・ ``working`` ・ ``blocked`` ・ ``done`` ・ ``unknown`` の5値を持つ
- ``SplitDirection`` は ``StrEnum`` で、probe の 2×2 で使った ``right`` と ``down`` の2値だけを持つ
- 応答の型は herdr.py 内の基底 ``_FromHerdr`` （ ``extra="allow"`` 、 ``frozen=True`` ）を継承する。
  AgentInfo は種別や時点でキーの有無が変わる（ ``agent_session`` ・ ``screen_detection_skipped`` ・ ``tokens`` など）ため、未知のキーを ``model_extra`` に保持して解析を失敗させない
- フィールド名は herdr の JSON のキー名をそのまま使う。
  ``AgentInfo.agent`` が種別である

.. list-table:: 応答の型
   :header-rows: 1
   :widths: 1 4 3

   * - 型
     - 宣言するフィールド
     - 出典
   * - ``AgentInfo``
     - ``agent: str`` 、 ``agent_status: AgentStatus`` 、 ``pane_id: str`` 、 ``tab_id: str`` 、 ``workspace_id: str`` 、 ``name: str | None = None`` 、 ``cwd: str | None = None``
     - ``agent get`` ・ ``agent wait`` ・ ``agent rename`` ・ ``agent prompt`` の ``result.agent`` 、 ``agent list`` の ``result.agents[]``
   * - ``AgentExplanation``
     - ``agent: str`` 、 ``state: AgentStatus`` 、 ``matched_rule: MatchedRule | None`` 、 ``visible_idle: bool`` 、 ``screen_detection_skipped: bool`` 、 ``skip_state_update: bool`` 、 ``fallback_reason: str | None``
     - ``agent explain --json`` の出力。成功時は ``result`` で包まれていない JSON を返す。3つの真偽値は型の変換を許さず、宣言したキーが欠けた応答も拒否する
   * - ``MatchedRule``
     - ``id: str`` 、 ``state: AgentStatus`` 、 ``region: str``
     - ``AgentExplanation.matched_rule`` 。検出規則のその他のキーは保持する
   * - ``TabInfo``
     - ``tab_id: str`` 、 ``workspace_id: str`` 、 ``label: str | None = None``
     - ``tab create`` の ``result.tab`` 、 ``tab list`` の ``result.tabs[]``
   * - ``PaneInfo``
     - ``pane_id: str`` 、 ``tab_id: str`` 、 ``workspace_id: str``
     - ``tab create`` の ``result.root_pane`` 、 ``pane split`` の ``result.pane``
   * - ``CreatedTab``
     - ``tab: TabInfo`` 、 ``root_pane: PaneInfo``
     - ``tab create`` の ``result``

.. _herdr_pr_review_interfaces_herdr_errors:

herdr のエラー
--------------

``HerdrError(code: str, message: str, *, argv: Sequence[str] = (), exit_code: int | None = None)`` は ``code`` を ``str`` のまま保持する。
列挙に無い code（herdr の新しい版のエラー）もそのまま通し、 ``str(error)`` は ``"<code>: <message>"`` になる。
既知の値は ``HerdrErrorCode`` の10値である

.. list-table:: HerdrErrorCode
   :header-rows: 1
   :widths: 2 1 1 4

   * - code
     - 作る側
     - 観測
     - 意味
   * - ``agent_not_found``
     - herdr
     - 観測済み
     - 判定前のペイン、起動に失敗したペイン、存在しない名前。3つを区別できない
   * - ``pane_not_found``
     - herdr
     - 観測済み
     - 存在しないペイン
   * - ``invalid_agent_name``
     - herdr
     - 観測済み
     - エージェント名が ``AGENT_NAME_PATTERN`` に合わない
   * - ``agent_name_taken``
     - herdr
     - 観測済み
     - 稼働中のエージェントの名前と重複する
   * - ``timeout``
     - herdr・クライアント
     - 観測済み
     - 待機の上限を超えた。
       クライアントは、herdr のプロセスが上限時間内に終了しない場合にも ``exit_code`` を ``None`` にして作る。
       どちらも操作が行われたか分からない
   * - ``agent_prompt_stalled``
     - herdr
     - 観測済み
     - 送信後 5 秒以内に ``working`` か ``blocked`` が観測されなかった
   * - ``agent_blocked``
     - herdr
     - 未観測
     - 承認・質問の画面で止まっているエージェントへの送信。herdr スキルの記述から定めた
   * - ``cli_usage``
     - クライアント
     - 対象外
     - herdr が終了コード 2 の構文エラーで終了した。
       または、起動コマンド・指示が ``-`` で始まるため、herdr を実行せずに拒否した（ ``exit_code`` は ``None`` ）
   * - ``invalid_response``
     - クライアント
     - 対象外
     - stdout が JSON でない、または型に合わない。
       ``wait_agent`` ・ ``prompt_agent`` の戻りの状態が待ち条件に無い場合と、 ``rename_agent`` の戻りの名前が指定と違う場合を含む
   * - ``execution_failed``
     - クライアント
     - 対象外
     - herdr を実行できない、または JSON のエラーを伴わずに 0 以外で終了した

.. _herdr_pr_review_interfaces_runner:

コマンドの実行口
----------------

``CommandResult(argv: tuple[str, ...], exit_code: int, stdout: str, stderr: str)`` は herdr の1回の実行結果であり、probe の fixture の envelope と同じ4項目を持つ。
``CommandRunner`` は herdr を実行する差し替え口であり、herdr-cli は fixture を再生する runner で ``CliHerdrClient`` を試験する

.. code-block:: python

    CommandRunner.__call__(argv: Sequence[str], *, timeout_s: float | None) -> CommandResult

.. _herdr_pr_review_interfaces_methods:

メソッド
--------

タブの作成と一覧は、クライアントの構築時に決めた1つの workspace を対象にする。
エージェントの名前は herdr のサーバー全体で一意なので、エージェントの一覧は workspace で絞らない

.. code-block:: python

    HerdrClient.create_tab(*, label: str, cwd: Path) -> CreatedTab
    HerdrClient.list_tabs() -> tuple[TabInfo, ...]
    HerdrClient.split_pane(pane_id: str, *, direction: SplitDirection, cwd: Path) -> PaneInfo
    HerdrClient.run_in_pane(pane_id: str, command: str) -> None
    HerdrClient.read_pane(pane_id: str, *, lines: int) -> str
    HerdrClient.list_agents() -> tuple[AgentInfo, ...]
    HerdrClient.get_agent(target: str, *, timeout_s: float | None = None) -> AgentInfo
    HerdrClient.explain_agent(target: str, *, timeout_s: float | None = None) -> AgentExplanation
    HerdrClient.wait_agent(target: str, *, timeout_ms: int, until: AgentStatus | None = None) -> AgentInfo
    HerdrClient.rename_agent(target: str, name: str) -> AgentInfo
    HerdrClient.prompt_agent(target: str, text: str, *, timeout_ms: int) -> AgentInfo
    HerdrClient.notify(title: str, *, body: str) -> None

.. list-table:: メソッドと herdr のコマンド
   :header-rows: 1
   :widths: 2 4 4

   * - メソッド
     - 対応する herdr のコマンド（herdr-cli の実装の目安）
     - 意味と失敗
   * - ``create_tab``
     - ``tab create --workspace <ws> --label <label> --cwd <cwd> --no-focus``
     - 利用者のフォーカスを移さずにタブを作る
   * - ``list_tabs``
     - ``tab list --workspace <ws>``
     - 構築時の workspace のタブを返す
   * - ``split_pane``
     - ``pane split <pane> --direction <d> --cwd <cwd> --no-focus``
     - フォーカスを移さずにペインを分割する。無いペインは ``pane_not_found``
   * - ``run_in_pane``
     - ``pane run <pane> <command>``
     - コマンドと Enter を送る。成功時の stdout は空
   * - ``read_pane``
     - ``pane read <pane> --source recent-unwrapped --lines <n>``
     - 端末のテキスト（JSON ではない）を返す。起動失敗の通知に末尾を添えるために使う
   * - ``list_agents``
     - ``agent list``
     - 稼働中の全エージェントを返す。名前の無い要素は ``name`` が ``None``
   * - ``get_agent``
     - ``agent get <target>``
     - ``target`` は pane ID または名前。判定前・起動失敗・不在はどれも ``agent_not_found``
   * - ``explain_agent``
     - ``agent explain <target> --json``
     - 画面の検出規則と代わりの判定の理由を返す。取得失敗や不正な応答を入力可能の根拠にしない
   * - ``wait_agent``
     - ``agent wait <target> --timeout <ms> [--until <status>]``
     - ``until`` が無ければ ``SETTLED_STATUSES`` のどれかになるまで待つ。すでにその状態なら待たずに返る。判定前は待たずに ``agent_not_found`` 、上限を超えたら ``timeout``
   * - ``rename_agent``
     - ``agent rename <target> <name>``
     - 規則違反は ``invalid_agent_name`` 、稼働中の名前との重複は ``agent_name_taken``
   * - ``prompt_agent``
     - ``agent prompt <target> <text> --wait --timeout <ms>``
     - `送信の意味`_ を参照
   * - ``notify``
     - ``notification show <title> --body <body>``
     - 利用者に通知する。音の指定は herdr-cli が決める

すべてのメソッドは、呼び出し側の誤りを ``ValueError`` で、それ以外の失敗を ``HerdrError`` で表し、ほかの例外を送出しない。
herdr-cli は、 ``body`` 以外の値が空・空白だけ・制御文字を含む場合と、 ``-`` で始まる ID・名前・label・title、相対パスの ``cwd`` 、1 未満の ``timeout_ms`` ・ ``lines`` を ``ValueError`` にする。
``body`` は空の値と改行などの制御文字を受け付け、argv に渡せない NUL を含む場合だけ ``ValueError`` にする。
``FakeHerdr`` が検査するのは ``timeout_ms`` ・ ``lines`` ・ ``timeout_s`` だけである。
herdr-cli は subprocess・JSON・pydantic の例外を ``execution_failed`` ・ ``invalid_response`` などへ変換する

``get_agent`` と ``explain_agent`` の ``timeout_s`` は、省略時には実クライアントの既定の上限を使う。
指定時は正の有限値だけを受け付け、既定の上限と指定値の小さい方を呼び出しの上限にする。
起動待ちの各呼び出しには残り時間を渡し、期限と同時または期限後に返った準備完了を受理しない

.. _herdr_pr_review_interfaces_startup_readiness:

起動時の入力欄確認
------------------

通常レビューと loop の reviewer・planner・executor は、 ``phase_runtime.py`` の共通起動処理を使う。
Claude では ``idle`` ・ ``done`` だけでは入力可能と判断せず、次の条件をすべて確認する

- ``agent explain`` の種別が ``claude`` 、状態が ``idle`` である
- ``matched_rule`` は ``live_prompt_box`` で、規則の状態が ``idle`` 、対象領域が ``prompt_box_body`` である
- ``visible_idle`` が真、 ``screen_detection_skipped`` と ``skip_state_update`` が偽、 ``fallback_reason`` が ``None`` である
- 画面の観測前後で、種別・ペイン・タブ・workspace・名前が一致する。
  応答に含まれる ``terminal_id`` と ``agent_session`` も一致し、観測後の状態が ``idle`` ・ ``done`` である

端末タイトルだけの idle、代わりの idle、画面検出の省略、不正な応答は入力欄の確認として扱わない。
既存の ``detect_timeout_seconds`` まで確認できなければ、指示を送らず起動失敗にする。
失敗理由に最後の状態と入力欄を確認できなかった理由を残し、既存の画面保存も維持する。
Pi・Cursor・Devin など、Claude 以外の入力準備判定は変更しない

この確認は最初の送信の前に行うものであり、送信が stalled になった後の再送を許可しない。
期限内に遅れて届いた current receipt を受理する既存の方針も変更しない

.. _herdr_pr_review_interfaces_prompt:

送信の意味
----------

``prompt_agent`` は常に ``--wait --timeout`` で送信し、次のように振る舞う

- 送信後 5 秒以内に ``working`` か ``blocked`` が観測されなければ ``agent_prompt_stalled`` になる。
  message には現在の状態が入る
- 承認・質問の画面で止まっているエージェントには、送信前に ``agent_blocked`` になる（未観測）
- 活動が観測された後、 ``SETTLED_STATUSES`` のどれかに落ち着いたら、その時点の ``AgentInfo`` を返す（probe では ``done`` ）
- ``timeout_ms`` を超えたら ``timeout`` になる。
  **文字列は届いている可能性があり、turn が進行中の場合もある** ため、呼び出し側は同じ文字列を再送しない
- ``timeout_ms`` を 5000 以下にすると、stalled と timeout を区別できない

``--wait`` を付けない送信は、応答の形式が未観測のため Protocol に含めない。
orchestrator が複数のレビュアーへ順に送るときは、短い ``timeout_ms`` （例 15000）で送る。
``timeout`` を「turn の開始を確認した」として扱い、完了は ``get_agent`` ・ ``wait_agent`` と成果物で判定できる

.. _herdr_pr_review_interfaces_fake:

fake
====

``fake_herdr.py`` は ``HerdrClient`` を満たす ``FakeHerdr`` と、待機で進む ``FakeClock`` を持つ。
orchestrator と integration の試験は、実際の herdr の代わりにこれらを使う

.. code-block:: python

    FakeHerdr(clock: FakeClock, launches: Mapping[str, Sequence[AgentScript | LaunchFailure]], *, workspace_id: str = "w1", existing_tabs: Sequence[TabInfo] = (), existing_agents: Sequence[AgentInfo] = ())

.. _herdr_pr_review_interfaces_fake_clock:

FakeClock
---------

``FakeClock()`` は ``Clock`` を満たし、引数を取らない

- ``monotonic()`` は 0.0 から始まり、 ``sleep(seconds)`` と ``advance(seconds)`` で進む。
  負の値は ``ValueError`` になる
- ``advance_to(instant)`` は ``monotonic()`` の値をちょうど ``instant`` にする。
  過去の値なら何もしない。
  fake が筋書きの時刻へ進めるときに、浮動小数点の誤差を出さないためである

.. _herdr_pr_review_interfaces_fake_scheduled_clock:

ScheduledClock
--------------

``ScheduledClock()`` は ``FakeClock`` の派生であり、引数を取らない。
成果物の書き込みのように、エージェントの外で時間に沿って起きる変化を試験で再現する

- ``schedule(instant: float, action: Callable[[], None]) -> None`` は、 ``monotonic()`` が ``instant`` 以上になった進め方（ ``sleep`` ・ ``advance`` ・ ``advance_to`` ）の直後に ``action`` を実行する。
  負の ``instant`` は ``ValueError`` になる
- 予定は時刻の順に実行し、同じ時刻の予定は登録順に実行する。
  すでに過ぎた時刻の予定は、次に時計が進んだときに実行する
- ``FakeHerdr`` に渡すと、 ``FakeHerdr`` が待機で時計を進めたときにも予定を実行する

.. _herdr_pr_review_interfaces_fake_script:

筋書き
------

:``StatusStep``:
    ``StatusStep(after_s: float, status: AgentStatus)`` は、基準時刻から ``after_s`` 秒後（0以上）に ``status`` になることを表す
:``AgentScript``:
    ``AgentScript(kind: str, startup=..., after_prompt=..., output: str = "", input_ready_after_s: float = 0)`` は、起動に成功するエージェントの筋書きである。
    ``startup`` は起動からの経過、 ``after_prompt`` は最後の送信からの経過を表し、各 tuple の ``after_s`` は昇順である。
    ``startup`` の既定は ``(1.0, unknown)`` ・ ``(4.0, idle)`` で、probe の判定まで最大 1.1 秒・idle まで最大 4.2 秒に合わせた。
    ``after_prompt`` の既定は ``(0.5, working)`` ・ ``(30.0, done)`` であり、 ``startup`` は1件以上必要である。
    ``input_ready_after_s`` は起動から入力欄が見えるまでの経過秒数（0以上）である。
    Claude が ``idle`` ・ ``done`` で、この秒数を過ぎたときだけ ``explain_agent`` が ``live_prompt_box`` を返す
:``LaunchFailure``:
    ``LaunchFailure(output: str)`` は、起動に失敗してエージェントとして検出されない筋書きである。
    ``output`` は ``read_pane`` が返す端末の出力になる
:``FakeCall``:
    ``FakeCall(method: str, args: tuple[str, ...])`` は受けた呼び出しの記録であり、引数は文字列にして持つ
:``FakeScenarioError``:
    ``AssertionError`` の派生であり、筋書きに無い操作（テストの書き誤り）と、操作してはいけない対象への操作を表す

.. _herdr_pr_review_interfaces_fake_behavior:

状態と時間の進め方
------------------

- ``launches`` は起動コマンドの文字列ごとの筋書きの列である。
  ``run_in_pane`` のたびに先頭から1件ずつ使い、筋書きが足りない起動は ``FakeScenarioError`` になる
- ID は ``w1:t1`` ・ ``w1:p1`` のように作成順の連番で作り、 ``existing_*`` の ID と重ならないように採番する
- 状態は、起動の時刻からの ``startup`` と、最後の送信の時刻からの ``after_prompt`` で決まる。
  現在時刻に対応する最後の step の状態になり、 ``startup`` の最初の step より前は未検出（ ``agent_not_found`` ）である。
  送信のたびに ``after_prompt`` を送信の時刻から始め直す
- ``wait_agent`` と ``prompt_agent`` は、待つべき時刻まで ``FakeClock`` を進めてから返る。
  上限を超える場合は上限まで進めて ``timeout`` になる。
  ``get_agent`` と ``list_agents`` は時刻を進めない
- ``prompt_agent`` は、現在 ``blocked`` なら送信を記録せずに ``agent_blocked`` になる。
  それ以外は送信を記録し、 ``after_prompt`` のうち送信から 5 秒以内の ``working`` ・ ``blocked`` を活動とみなす。
  活動が無ければ 5 秒進めて ``agent_prompt_stalled`` になり、 ``timeout_ms`` が 5000 以下なら上限まで進めて ``timeout`` になる。
  活動の後は ``SETTLED_STATUSES`` のどれかになる時刻まで進めて返す
- ``rename_agent`` は、規則違反を ``invalid_agent_name`` 、ほかの稼働中の名前（ ``existing_agents`` を含む）との重複を ``agent_name_taken`` にする
- ``read_pane`` は筋書きの ``output`` の末尾 ``lines`` 行を返し、起動していないペインでは空文字列を返す
- ``existing_tabs`` と ``existing_agents`` は読み取り専用の既存の状態である。
  ``existing_agents`` は ``get_agent`` ・ ``list_agents`` に現れるが、 ``wait_agent`` ・ ``rename_agent`` ・ ``prompt_agent`` の対象にすると ``FakeScenarioError`` になる。
  自分が起動していないエージェントを操作しない規則を、試験で検出するためである
- 起動中・稼働中のエージェントがいるペインへの ``run_in_pane`` も ``FakeScenarioError`` になる。
  ``LaunchFailure`` の後の再実行は許す
- 記録は ``calls`` ・ ``prompts`` ・ ``notifications`` ・ ``remaining_launches()`` で読める。
  ``prompts`` は送信先と本文の組であり、 ``timeout`` ・stalled になった送信も含む

fake は逐次の呼び出しを前提にし、スレッド安全にしない。
orchestrator は待機を ``Clock`` で表し、試験では fake と同じ ``FakeClock`` を渡す。
次は、起動・検出・送信を fake で試す例である

.. code-block:: python

    clock = FakeClock()
    fake = FakeHerdr(clock, {"launch-a": [AgentScript(kind="claude")]})
    pane = fake.create_tab(label="pr#445", cwd=Path("/workspaces/maatlog")).root_pane.pane_id
    fake.run_in_pane(pane, "launch-a")
    clock.advance(1.0)  # 1.0 秒より前の wait_agent は判定前なので agent_not_found になる
    info = fake.wait_agent(pane, timeout_ms=120_000)  # idle になる 4.0 秒まで進む
    fake.prompt_agent(info.pane_id, "/pr-review #445", timeout_ms=600_000)  # done になる 34.0 秒まで進む

.. _herdr_pr_review_interfaces_children:

後続の構築署名と結果型
======================

次の署名を固定する。
本体は各担当の子が実装し、foundation はファイルを作らない

.. code-block:: python

    CliHerdrClient(*, workspace_id: str, executable: str = "herdr", runner: CommandRunner | None = None)   # herdr_cli.py（#449）
    run_review(target: PullRequestTarget, config: ReviewConfig, syntax: SkillSyntax, herdr: HerdrClient, *, repo_root: Path, clock: Clock) -> RunResult   # orchestrator.py（#450）

- ``CliHerdrClient`` は ``HerdrClient`` を満たす。
  ``runner`` が ``None`` なら subprocess で herdr を実行する既定の runner を使う。
  ``HERDR_ENV`` の確認と ``workspace_id`` の取得（ ``HERDR_WORKSPACE_ID`` ）は integration（#451）が行う
- ``run_review`` は、同じ名前のタブ（ ``tab_label(target)`` ）または ``agent_name_prefix(target)`` で始まる名前のエージェントがすでにあれば、何も作らずに ``RunConflictError`` を送出する
- 送出する例外と時点は `run_review の例外`_ に示す。
  スロットごとの失敗は ``RunResult`` に記録し、例外にしない
- 各ペインの cwd は ``repo_root`` （親リポジトリの toplevel）である

``Clock`` は ``models.py`` の Protocol であり、 ``monotonic() -> float`` と ``sleep(seconds: float) -> None`` を持つ。
実装は実時間の ``SystemClock`` （ ``models.py`` ）と ``FakeClock`` （ ``fake_herdr.py`` ）である

.. list-table:: 結果型（ ``models.py`` ）
   :header-rows: 1
   :widths: 1 5

   * - 型
     - フィールドと不変条件
   * - ``SlotRole``
     - ``StrEnum`` 。 ``reviewer`` ・ ``planner``
   * - ``SlotStatus``
     - ``StrEnum`` 。 ``completed`` （レビュアーは herdr の状態と成果物で完了を確認、planner は指示を送り turn の開始を確認）、 ``launch_failed`` （ペインを作れない、起動コマンドを実行できない、または検出待ちの上限までにエージェントが検出されない・入力を受け付ける状態にならない）、 ``kind_unresolved`` （ ``unknown`` または書式表に無い種別）、 ``prompt_failed`` （stalled・blocked による拒否などの送信の失敗）、 ``blocked`` （上限時間まで ``blocked`` のまま）、 ``timed_out`` （レビュー待ちの上限を超えた）
   * - ``SlotResult``
     - ``role`` 、 ``position: int | None`` （レビュアーは1以上、planner は ``None`` ）、 ``command: str`` （空でない）、 ``status`` 、 ``pane_id: str | None = None`` 、 ``agent_name: str | None = None`` 、 ``kind: str | None = None`` 、 ``artifact: Path | None = None`` 、 ``detail: str = ""`` 。レビュアーの ``completed`` は ``artifact`` を必須とし、planner の ``artifact`` は常に ``None``
   * - ``RunStatus``
     - ``StrEnum`` 。 ``planning_started`` ・ ``review_failed`` ・ ``planning_failed``
   * - ``RunResult``
     - ``target: PullRequestTarget`` 、 ``tab_id: str`` （空でない）、 ``status: RunStatus`` 、 ``reviewers: tuple[SlotResult, ...]`` （1件以上、すべて ``reviewer`` 、 ``position`` は1からの連番）、 ``planner: SlotResult | None`` （ ``planner`` の役割）。 ``planning_started`` は全レビュアーと planner が ``completed`` 。 ``review_failed`` は ``completed`` でないレビュアーが1件以上で planner が ``None`` （planning を自動では起動しない）。 ``planning_failed`` は全レビュアーが ``completed`` で planner が ``completed`` 以外

.. _herdr_pr_review_interfaces_orchestrator:

orchestrator の公開名
=====================

integration（#451）が import するものと、利用者の目に触れるものだけを載せる。
待機の定数（ ``STARTUP_POLL_INTERVAL_SECONDS`` など）、 ``grid_shape`` 、 ``artifacts.py`` の補助関数とモジュール定数は、内部の調整値と実装である。
これらは ``orchestrator.py`` ・ ``pane_layout.py`` ・ ``artifacts.py`` のコードと docstring を定義元とし、変更のたびに `変更手順`_ を経なくてよいように、この文書には載せない

.. _herdr_pr_review_interfaces_run_review_errors:

run_review の例外
-----------------

``run_review`` はスロットごとの失敗を ``RunResult`` に記録し、次の場合だけ例外を送出する

.. list-table:: run_review が送出する例外
   :header-rows: 1
   :widths: 2 5 3

   * - 例外
     - 送出する時点
     - herdr に作ったもの
   * - ``ValueError``
     - ``repo_root`` が絶対パスでない（呼び出し側の誤り）
     - なし（herdr を呼ぶ前）
   * - ``RunConflictError``
     - 同じ名前のタブまたはエージェントがすでにある
     - なし
   * - ``ArtifactError``
     - 事前確認で ``reviews/<owner>/<repo>/`` を読めない
     - なし
   * - ``HerdrError``
     - 事前確認の ``list_tabs`` ・ ``list_agents`` の失敗
     - なし
   * - ``HerdrError``
     - タブとレビュアーのペインの作成（ ``create_tab`` ・ ``split_pane`` ）の失敗
     - 作成済みのタブ・ペインが残る

``ArtifactError`` と ``RunConflictError`` は何も作る前にだけ送出する。
integration はどちらも、何も作らずに止まったエラーとして扱える

planner のペインを作れない場合は例外にせず、planner は ``launch_failed`` （ ``pane_id`` は ``None`` ）、 ``RunStatus`` は ``planning_failed`` になる。
作ったタブとレビュアーのペインは残る

.. _herdr_pr_review_interfaces_loop_cli:

PR 修正ループ CLI
-----------------

``cli.run(argv, *, env, cwd, home, make_client, clock)`` は、次の明示的な opt-in 引数を受け付ける::

    herdr-pr-review <PR> --loop [--max-iterations N] [--hold-action skip|fix]

``--max-iterations`` は厳格な正の整数で、review round ではなく実装開始回数を数える。
最後の push 後も review と plan を行い、Fix が残れば上限で停止する。
上限に達していても Fix が無い検証済み plan は finalization に進む。
必須 finalization が完了して初めて正常終了する。
``--loop`` が無い状態で loop 専用引数を指定した場合は Herdr 作成前に拒否する。
``--loop`` を省いた既存経路とその終了コードは変えない

CLI は ``ReviewConfig`` と skill syntax を各 phase の起動に再利用し、親の canonical main checkout を使う ``LoopStore``、検証済みの対象 repository を root とする ``GitPrAdapter``、信頼済み CLI source checkout を使う ``HerdrLoopPhases`` を構築する。
``GitPrAdapter`` には ``review_timeout_seconds`` を検証 timeout として、CLI が作成する ``LoopStore.session_dir`` 配下の ``logs/`` を永続ログ directory として渡す。
``LoopStore.finish()`` は summary のログをこの ``logs/`` の下だけから探す。
executor 起動には planner 固有の instruction override を流用しない

loop の全 worker のタブ・ペインは、通常 review と同じ親の canonical main checkout を cwd として作成し、その cwd を資源作成の記録にも保存する。
公開側 PR でも起動 cwd は親の main checkout とする。
信頼済み CLI source checkout は helper command の ``--directory`` / ``--project`` と worker request の ``source_root`` にだけ使い、agent の起動 cwd には使わない。
対象 repository は ``main_root`` または ``main_root/public``、executor の編集先は request の ``worktree`` として分離する

``agent_prompt_stalled`` は配達失敗の確証ではないため、プロンプトは再送しない。
遅れて始まる worker や活動状態の観測を逃した worker でも、元の phase deadline までに有効な current receipt と入力可能状態を確認できれば成功する。
receipt が無ければ、従来どおりその deadline で失敗する

終了 summary は有効設定と指定元、停止理由、実装開始数と round 数、最後の round に残る finding ID・元分類から最終分類・理由（nativeFix / HoldFix / HoldSkip / Skip の区別）、累積分類数、最後にレビューした HEAD と実際に観測した HEAD、検証 command/result/log、Spec/session/ledger/lock path、残存資源、finalization 各段階と per-Issue 結果、確定 merge SHA、previous run ID と復旧コマンドを表示する。
終了値は有効 Fix が 0 で必須 finalization も完了した場合が 0、最後の review 後に上限到達が 5、loop failure が 6、中断が 130。
通常 CLI の既存終了値は変わらない

Private loop worker は ``LOOP_CONTEXT_V1`` と owner-bound controller request を受け取る。
``python -m tools.herdr_pr_review.loop_worker request-inspect`` は worker が作業する前に current ledger request と owner token を検証する。
reviewer/planner/executor は version-1 JSON を stdin で ``input-write`` に一度だけ渡し、helper が書き込み先を request の incoming path のみに限定する。
既存の入力は上書きしない。
reviewer/planner/executor の成果はそれぞれ ``review-complete`` / ``plan-complete`` / ``implementation-complete`` で保存し、executor は pre-commit 結果だけを渡す。
成果を作らずに停止する worker は ``fail --reason`` で request に紐づく ``WorkerFailure`` を記録する。
controller はその枠を期限を待たずに失敗扱いにし、planner・executor のフェーズは直ちに停止し、review フェーズはほかの reviewer の完了か期限を待ってから停止する。
planner 向けの ``request-inspect`` は当該 round の ``manifest_path`` を返す。
関連検証、Git/PR/Issue の公開操作と finalization/recovery は controller だけが行う。
worker は commit/push/merge、PR/Issue comment、Issue state 更新や復旧を行わない。
通常 review/planning も merge・Issue 更新の権限を持たない

ledger の最初のイベント ``run_started`` には有効設定と指定元を記録する。
review フェーズが失敗すると、manifest の ``failure_detail`` （slot ごとの理由を 1 行にまとめたもの。入力一覧の hash には含めない）を付けて ``review_failed`` で停止する。
ledger のイベント detail は制御文字を含まない 1 行に正規化する。
owner record には controller の ``pid`` と ``session_dir`` を記録し、ledger 作成前の事前確認で失敗した場合は owner record を残さない

.. _herdr_pr_review_interfaces_finalization:

Loop finalization と復旧
-------------------------

明示起動した ``--loop`` のみ、完了した最終 review と検証済み plan、Hold policy 適用後の有効 Fix が 0、変更されていない要求先 PR を条件に自動 finalization を行う。
初回から修正不要の場合と修正後の最終レビューで共通である。
review 失敗、不正 plan、残る Hold-as-Fix、上限停止、中断、stale HEAD では finalization を行わない。
通常モード、単独 planning、private worker に merge・Issue 更新の権限を追加しない。

Controller は target lease を保持したまま次を行う。

#. target、レビュー済み HEAD、最終分類/理由、成功した修正/push 履歴と hash-bound review/plan 証跡を durable checkpoint に保存する。
   理由の原文は checkpoint に保持し、helper 予約 marker の引用はコメント表示時だけエスケープする。所有 marker の検証は緩めない。
   既存の controller 所有 PR コメントに ``actionable=0``、レビュー済み SHA、修正の有無、スキップした指摘の元分類・元の理由・policy 理由と pending の merge/Issue 更新を示す。初回コメント失敗なら merge しない
#. GitHub の明示的な closing/link 関係と premerge Issue snapshot を取得・保存する。
   pagination と repository/番号/URL を検証し、cross-repository の明示リンクも個別の identity で扱う。単なる ``#N`` 言及は採用せず、リンク取得失敗を「関連なし」にしない
#. 修正しなかった場合も exact reviewed HEAD の隔離 worktree で必須検証を行う。
   親は ``./scripts/ci/verify-devenv.sh``、公開側は PR 全差分から選ぶ ``./scripts/ci/verify.sh <profile>``。HEAD/fingerprint は検証前後と merge 直前に照合する。
   path だけで static-only を証明できない公開側 Python 変更は保守的に quick を使う
#. merge 直前に repository/PR、head repository/branch、レビュー済み SHA と base branch、OPEN・non-draft・既知の mergeability・保護条件を再確認する。
   公開 CI は同じ SHA の check が存在し green が必須。全 check が completed で conclusion が success/skipped/neutral のいずれか、かつ success が少なくとも1件必要である。pending/missing/failing、別 SHA、success がない結果は deferred。
   親の課金都合の CI waiver は親の check 結果だけで、公開 CI、ローカル検証、他の merge 制限を免除しない。
   base branch はレビュー開始時・merge 直前・merge 確認後・復旧時に同一であることを要求する。base commit の通常の前進は拒否しない。
   expected head SHA で保護した通常 merge commit を使い、admin/bypass/force は使わない。受付だけで成功とせず、remote の MERGED と merge SHA を確認して保存する
#. merge 確認後だけ各関連 Issue の進捗を upsert する。
   PR URL、レビュー済み HEAD、merged range、残作業の評価を記載し、認証済み author + target 固有 marker で所有を確認する。他人のコメントを変更しない。
   全 task/acceptance checkbox が checked、残作業/post-merge audit がなく open child/sub-Issue がない場合だけ close する。
   closing 関係だけでは完了の証明にならず、空・曖昧な要件は自分から close しない。既に CLOSED の Issue はそのままにし、残作業があれば完了と断言しない。複数・関連 Issue なしも結果を持つ。
   GitHub 側の自動 close は妨げず、更新後に観測した state を要件完了の評価と分けて保存する。確認済みコメントの後で state 取得が失敗した場合は comment=succeeded、state/close=unknown を保存し、復旧で照合する
#. 最終 PR コメントと summary/append-only ledger に実際の結果を記録する。
   merge 後のコメント/Issue 更新失敗は部分完了である。応答不明は remote state/所有 marker で照合し、blind retry はしない。
   必須段階が未完了・保留・不明なら merge 済みでも終了値 6。要件不足で Issue を OPEN に保つ評価は正常結果であり、必須段階の失敗と区別する

型・公開署名
~~~~~~~~~~~~

``loop_finalize_models.py`` は frozen/strict な ``IssueReference``、``IssueSnapshot``、``IssueUpdateReceipt``、``IssueCompletionAssessment``、``MergeReadiness``、``FinalizationFixRecord``、``FinalizationRequest``、``IssueFinalizationResult``、``FinalizationResult`` を持つ。
``FinalizationStepStatus`` は ``not_started`` / ``pending`` / ``succeeded`` / ``deferred`` / ``failed`` / ``unknown``。
``FinalizationResult`` は initial comment、verification、readiness、links、merge、final comment と各 Issue の comment/close の結果を分け、確認済み merge SHA、exact verification argv/results/fingerprint、retained worktrees を保持する。
``FinalizationRequest.fix_history`` は成功した round/commit/nativeFix/HoldFix の履歴である。

.. code-block:: python

    # loop_finalize.py: controller が lease 内で checkpoint callback を渡す
    finalize_loop(
        request: FinalizationRequest,
        *,
        github: FinalizationGitHubPort,
        git: GitPrPort,
        checkpoint: Callable[[FinalizationRequest, FinalizationResult], None],
        context: LoopContext,
        previous: FinalizationResult | None = None,
        on_allocated: Callable[[Path], None] | None = None,
    ) -> FinalizationResult
    finalization_succeeded(result: FinalizationResult) -> bool

    # loop.py
    run_loop(*, target, settings, phases, git, store, github, clock=None) -> LoopSummary
    resume_finalization(*, run_id: str, target: PullRequestTarget,
                        git: GitPrPort, github: FinalizationGitHubPort,
                        store: FinalizationRecoveryStorePort) -> LoopSummary

    # GitPrPort / GitPrAdapter
    finalization_commands(snapshot: PullRequestSnapshot) -> tuple[tuple[str, ...], ...]
    assert_verification_head(worktree: Path, snapshot: PullRequestSnapshot) -> None

    # GitHubFinalizationAdapter: controller は SHA と完全な snapshot の両方を渡す
    merge(target, *, expected_head_sha: str,
          expected_snapshot: PullRequestSnapshot | None = None) -> str
    update_issue(reference: IssueReference, *, body: str, close: bool) -> IssueUpdateReceipt
    GitHubFinalizationError(detail, *, status=FAILED, comment_confirmed: bool = False)

    # LoopStore
    load_saved_run(run_id: str) -> LoopRunRecord
    load_finalization(run_id: str, target: PullRequestTarget) -> FinalizationRecoveryEvidence
    acquire_recovery(target: PullRequestTarget, run_id: str) -> RecoveryLoopLease
    # RecoveryLoopLease: 有効な新 checkpoint の保存後だけ owner を切り替える
    activate(run_id: str) -> None

``github`` は ``run_loop`` の必須 port である。
``FinalizationRecoveryEvidence`` は ``record``、検証済み lineage の元 workflow を示す ``workflow_record``、``request``、``previous``、``settings`` を持つ。
``GitHubFinalizationError.status=UNKNOWN`` の不確定 write だけが inline merge reconciliation を許可し、DEFERRED/FAILED の preflight 拒否を外部 merge で成功に読み替えない。
``IssueUpdateReceipt`` は所有コメントの確認と Issue identity、更新後の観測 state を返す。close 要求時は closure 応答を検証し、close しない場合もコメント upsert 後に Issue を読み直す。CLOSED は観測結果であって全要件完了の宣言ではない。
``comment_confirmed`` は Issue comment 成功後の close/state 取得失敗でも確認済み進捗を残す。
checkpoint の永続化失敗後は次の remote effect を行わない。

schema version は 1 のまま、``LoopSummary.finalization`` と ``previous_run_id`` を optional/default 付きで追加する。
``LoopEvent`` は review manifest/validated plan/effective settings、finalization request/result、previous run ID を保存し、``finalization_started`` / ``finalization_checkpoint`` / ``finalization_recovery`` を追加する。
``PullRequestSnapshot.base_branch`` は GitHub の明示値を保存する。旧 schema-v1 読み取り用の既定値は ``None`` で、欠落値を ``main`` と推測せず、merge・復旧の許可には使わない。
旧 schema-v1 ledger は読み取れても、新しい durable finalization 証跡が無ければ復旧の許可にはならない。

Finalization-only recovery CLI
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

owner/resource の確認を復旧より先に行う（``.devcontainer/README.md`` の「owner record の復旧」）。
launcher ではなく direct CLI を使う::

    herdr-pr-review OWNER/REPO#PR --loop --resume-finalization RUN_ID

``OWNER/REPO`` は保存した ``usaturn/maatlog-poc`` または ``usaturn/maatlog``、``PR`` はその PR 番号。
``RUN_ID`` は保存済み run ID であり path ではない。owner record が残る場合は、その ``session_dir`` にある ledger の run ID を使う。
``--loop`` なし、invalid RUN_ID、``--max-iterations`` / ``--hold-action`` の併用は使用誤り 2。
既存の Herdr 環境・個人設定・source/target checkout 検証は維持するが、Herdr client/phase driver/worker resource は作らない。

同じ PR lease の下で actual hash-bound review/plan、zero-Fix 分類、target/HEAD/base branch、verification receipt と premerge Issue snapshot/lineage を検証する。
対象不一致・変更 HEAD・不足/未対応証跡は拒否する。旧 terminal ledger/summary は変更せず、``previous_run_id`` で関連付けた新 run に独自の ledger/summary を作る。
MERGED 後も remote merge/Issue state と所有 marker を照合して未完了段階だけを実行する。
merge を成功と照合できるのは、同一 target/HEAD/base branch と durable verification に加え、保存済み merge 状態が succeeded/pending/unknown の場合だけである。not_started/failed/deferred は外部 merge を見ても成功へ読み替えず、Issue 更新の権限にしない。
確定済み merge・完了済み Issue 更新・review・implementation・push は繰り返さない。一般的な workflow resume ではない。
復旧 lineage の各 checkpoint は、検証済みの元の premerge Issue reference/snapshot 集合を維持する。
中断された復旧を再度復旧しても、元 workflow の summary または phase events から round・実装開始数・分類集計・修正履歴を復元する。

復旧 lease の取得では同じ PR の process lock を保持し、有効な prior evidence、同一 target/session、確実に停止した PID を照合する。bootstrap 中は既存 owner を変更せず、旧 owner が無い場合も新 owner をまだ作らない。
lock 内で remote identity を確認し、新 ledger、``finalization_recovery``、元 request/result と ``previous_run_id`` を持つ初回 ``finalization_started`` を順に永続化する。
``load_finalization`` が検証できる新 checkpoint を確立した後だけ ``activate(run_id)`` で元 owner の内容を再照合し、新 token/PID/session へ一括で切り替える。remote 副作用はその後に実行する。
切替前の保存失敗・中断・強制終了では旧 run、切替後では新 run を復旧に使える。新 owner が旧資源の保護を引き継ぐため、適合する旧 owner を事前に手動削除する必要はない。
PID 再利用・権限不足・稼働中・token/session 不一致は拒否する。確認不能な lease を奪わず、準備中の lease の解放で旧 owner を削除しない。
旧 run の retained worktree は自動採用/削除せず、remote 復旧成功後も summary に残る。
旧・新 session の資源記録と現在の所有を照合し、未反映変更を保全して所有 worktree/pane/tab だけ手動回収する。
新 owner を旧 token で削除せず、record を消す前に新 PID/session/token でも確認する。lock file と旧 ledger/summary は削除/変更しない。

.. _herdr_pr_review_interfaces_artifact_error:

ArtifactError
-------------

``ArtifactError(path: Path, message: str)`` は ``artifacts.py`` で定義し、 ``HerdrPrReviewError`` の派生である。
``path`` 属性に、読めなかったディレクトリまたはファイルを持つ。
存在しないディレクトリは空として扱い、送出しない

- 事前確認では、対象の root（親の main worktree の ``reviews/<owner>/<repo>/`` 。 ``<owner>/<repo>`` は PR のリポジトリ）の直下と ``#<番号>-`` のディレクトリを読む。
  後の段階が読む範囲と同じである
- 完了待ちで読めない間は、書き込みの記録を止めて待機を続ける。
  読めるようになった後に読めない間の書き込みを検出し、読めない間に帰属の候補になったレビュアーも候補に含める。
  通知は、連続して読めない区間ごとに1回である
- レビュー待ちの上限まで読めなければ、そのレビュアーは ``timed_out`` になり、 ``detail`` に成果物の場所を読めなかったことが入る。
  ``blocked`` と、stalled のまま活動を確認できない ``prompt_failed`` は、読めない場合も変わらない
- planner の段階で読めなければ、planner はペインを作らずに ``prompt_failed`` になり、 ``RunStatus`` は ``planning_failed`` になる

.. _herdr_pr_review_interfaces_notification:

通知
----

通知のタイトルは ``f"{NOTIFICATION_TITLE_PREFIX} {tab_label(target)}"`` である。
``NOTIFICATION_TITLE_PREFIX`` は ``orchestrator.py`` の ``"herdr-pr-review"`` であり、例は ``herdr-pr-review pr#445`` である。
本文の文言は ``orchestrator.py`` を定義元とし、この文書では固定しない

.. _herdr_pr_review_interfaces_unconfirmed:

未確認の事項
============

次の挙動は herdr 0.9.1 で観測していない。
型と意味は herdr スキルの記述と観測済みの挙動から定めたため、integration（#451）の通し確認で確かめる

- ``agent prompt`` の ``--wait`` なしの応答は未観測である。
  このため Protocol は常に ``--wait`` を使う。
  orchestrator が別の送信方法を必要とする場合は、この文書の変更として扱う
- ``agent_blocked`` は未観測であり、herdr スキルの記述から型を定めた
- ``agent wait --until`` の ``blocked`` 以外の値は未観測である。
  herdr-cli の fixture の再生では確かめられない

.. _herdr_pr_review_interfaces_comparison:

比較
====

foundation の設計で選んだ方式と、採らなかった代替案を比べる

.. list-table:: 設計の選択
   :header-rows: 1
   :widths: 1 2 3

   * - 論点
     - 採用
     - 代替案と不採用の理由
   * - 上書き欄の置換
     - ``{args}`` 必須・ ``{skill}`` 任意
     - 置換なしでは PR 番号を固定で書くことになり、別の PR をレビューさせてしまう。 ``str.format`` は属性参照（ ``{args.__class__}`` ）を受け付けてしまう
   * - ``unknown`` と上書き欄
     - 上書き欄があっても停止
     - 上書き欄を優先して送ると、判定できないペインへ任意の文字列を送ることになり、シェルに入力される危険がある
   * - 送信の待ち方
     - ``prompt_agent`` は常に ``--wait --timeout``
     - ``--wait`` なしの送信を別メソッドにすると、応答の形式が未観測で herdr-cli が fixture で試験できない
   * - 応答の型のフィールド名
     - herdr の JSON キー名（ ``agent`` ・ ``agent_status`` ）
     - ``kind`` ・ ``status`` に改名すると、pydantic の alias と pyright strict の組み合わせで構築側の引数名がずれる
   * - エラー code の型
     - ``str`` と既知の値の ``StrEnum``
     - ``StrEnum`` だけでは herdr の新しい版の code で解析が失敗する
   * - workspace の指定
     - クライアントの構築時
     - メソッドの引数にすると orchestrator が環境変数を読むことになり、責務が integration と重なる
   * - fake の時間
     - ``FakeClock`` を fake と orchestrator で共有し、待機で進める
     - 実時間の sleep は試験が遅く不安定になる。呼び出し回数で進めると上限時間の試験ができない
   * - 設定の単位
     - 秒の整数（ ``_seconds`` ）
     - 分では検出待ちの 120 秒を表せない。単位の混在は読み違いを招く
   * - レビュアーの上限
     - 8
     - 上限なしでは誤記で多数のペインを作る。4 では個人設定で数を変える要件に反する

.. _herdr_pr_review_interfaces_change:

変更手順
========

共有の型・署名・意味は後続の子が並行して依存するため、次の手順で変更する

#. 後続の子の着手後に署名・型・意味の変更が必要になった場合は、その子の担当者が親 Issue #446 の coordinator へ影響範囲とともに報告する
#. coordinator が影響を調整する。
   兄弟の子は同じファイルを並行して編集しない
#. ``fake_herdr.py`` は、orchestrator（#450）と、そのマージ後の integration（#451）が既存の API を変えずに追加だけ行う
#. 種別を追加するときは ``skill_syntax.toml`` だけを変える。
   キーは herdr が実際に判定する値にする

.. _herdr_pr_review_interfaces_summary:

まとめ
======

起動コマンドは個人設定だけに置き、判定できないペインへは何も送らず、timeout の送信を再送しない。
後続の子はこの文書の署名と ``HerdrClient`` の意味に従い、兄弟の子のファイルを編集せずに ``FakeHerdr`` と ``FakeClock`` で実装と試験を進められる

.. _herdr_pr_review_interfaces_references:

関連資料
========

- `親 Issue #446 <https://github.com/usaturn/maatlog-poc/issues/446>`__
- `probe Issue #447 <https://github.com/usaturn/maatlog-poc/issues/447>`__
- `foundation Issue #448 <https://github.com/usaturn/maatlog-poc/issues/448>`__
- `herdr-cli Issue #449 <https://github.com/usaturn/maatlog-poc/issues/449>`__
- `orchestrator Issue #450 <https://github.com/usaturn/maatlog-poc/issues/450>`__
- `integration Issue #451 <https://github.com/usaturn/maatlog-poc/issues/451>`__

以上
