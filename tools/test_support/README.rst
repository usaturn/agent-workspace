.. _test_support:

==========================================
test_support: 実環境の形をした共有 fixture
==========================================

.. _test_support_overview:

概要
====

``tools/test_support`` は、実親リポジトリの形をした入力を共有するテスト補助パッケージである。
ワークスペースと、一覧（ ``projects.toml`` ）に登録した ``projects/<name>`` の clone、レビュー修正ループ（Issue #486）で「実装に都合のよい fixture」が見落とした条件── ``.venv`` の無い新規 worktree、そこで失敗する ``uv run``、改行・タブ・CRLF・非 ASCII を含む複数行の自由記述──を、ローカルの bare remote とオフライン指定だけで再現する。
段階 2（Issue #628）より前の ``public`` submodule を持つ親の形も、移行のテストと汎用の submodule のテストのために残している。
ネットワーク・実 PR・実 herdr は使わない。

.. _test_support_provides:

提供物
======

``tools.test_support.repos``
    ``create_workspace`` は、今の実環境の形（ワークスペースと ``projects/<name>`` の clone）をローカルの bare remote 経由の clone として作り、 ``Workspace`` （ ``root`` ・ ``origin`` ・ ``registry`` ・ ``projects`` ）を返す。
    ワークスペースは ``.gitignore`` （ ``/projects/`` ・ ``/.claude/worktrees/`` ）・ ``projects.toml`` （各プロジェクトは既定の ``path`` 、 ``repo`` は ``usaturn/<name>`` ）・実物を写した ``tools/devenv/pyproject.toml`` と ``uv.lock`` を tracked に持つ。
    各 checkout は実 checkout と同じく ``origin/main`` の detached HEAD で、ローカルの ``main`` ブランチを持たない。origin は GitHub の URL で、fetch は ``insteadOf`` でローカルの bare remote に向く（ ``tools.workspace`` の ``which`` で登録先を判定できる）。
    ブランチが必要なテストは ``git -C <root> switch -c <branch> origin/main`` で自分で作る。
    プロジェクトの clone はルートに ``pyproject.toml`` と ``uv.lock`` を tracked に持つ。内容は最小の placeholder で、clone で ``uv`` を実行する用途には使えない。

    ``create_parent_repo`` は、段階 2 より前の形（ ``public`` submodule。 ``git ls-files -s public`` が mode ``160000`` の gitlink）の親 repository を作る。
    submodule の状態は ``SubmoduleState.DIVERGED`` （ ``git submodule status`` が ``+`` ）、 ``PINNED`` （空白）、 ``UNINITIALIZED`` （ ``-`` ）から選ぶ。
    旧 ``public/`` の移行のテストと、汎用の submodule の扱いのテストに使う。

    ``create_owned_worktree`` は ``git worktree add --detach`` で ``.venv`` を持たない worktree を作る。

``tools.test_support.texts``
    ``FINDING_CONTENT`` と ``FINDING_REASON`` は、改行・タブ・CRLF・非 ASCII 文字を含み、識別子として解釈できない（ ``str.isidentifier()`` が ``False`` ）自由記述のサンプル。

``tools.test_support.uv``
    ``offline_uv_env`` は ``UV_OFFLINE=1`` ・隔離した ``UV_CACHE_DIR`` ・ ``UV_PYTHON=<テスト実行中の interpreter>`` を立てた環境変数を返す。
    呼び出し元の ``UV_`` で始まる変数は渡さない。たとえば ``UV_PROJECT_ENVIRONMENT`` が残ると、 uv が worktree の ``.venv`` ではなく外側の venv を使い、 venv 無し worktree での失敗を再現できない。
    テストを動かしている venv の ``bin`` と、親ディレクトリに ``pyvenv.cfg`` がある別の venv の ``bin`` は ``PATH`` から除く。残っていると、 ``uv run`` が spawn するコマンドが漏れた venv から解決され、 venv 無し worktree での失敗を再現できない。
    ``run_uv_offline`` はその環境で ``uv`` を起動し、 ``CompletedProcess`` を返す。

``tools.test_support.pi``
    ``install_pi_superagents`` は、 ``pi install npm:@teelicht/pi-superagents`` と同じ配置（agent dir の ``settings.json`` の ``packages`` と ``npm/node_modules/@teelicht/pi-superagents/`` ）を一時の agent dir に作り、同梱の ``default-config.json`` のパスを返す。
    ランチャーの起動前の tier の確認は、Pi の SDK で親 Pi が読み込む pi-superagents を探し、その同梱の tier も確かめる（Issue #764）。見つからなければ起動しないので、ランチャーを一時 HOME で起動するテストはこれを使う。
    同梱の tier（ ``model_tiers`` ）を省くと空になり、確かめる tier を足さない。
    ``write_pi_sdk_package`` は、CLI は偽のまま、SDK だけを PATH の実物の Pi の再 export にした Pi のパッケージ（ ``package.json`` と ``sdk.mjs`` ）を書く。 ``overrides`` の export は再 export より優先されるので、Pi の更新で SDK の一部が変わった場合を作れる。

``tools.test_support.plugin``
    pytest fixture ``workspace_factory`` ・ ``workspace`` （ ``projects/maatlog`` の clone を持つ）・ ``owned_worktree`` ・ ``outside_runner`` ・ ``outside_codex`` 。
    ``outside_runner`` は、テストの中だけ ``AGENT_RUNNER_DEPTH`` を外す。
    runner の担当（ ``AGENT_RUNNER_DEPTH=1`` ）が関連テストを実行しても、偽の adapter・偽の CLI だけを起動するテストが ``nested_invocation`` で落ちないようにする。
    本物の担当を起動しうるテストには使わない。
    ``outside_codex`` は、テストの中だけ ``CODEX_THREAD_ID`` と ``CODEX_HOME`` を外す（Issue #761）。
    Codex から検証入口を実行しても、明示したモデル名で pr-review の helper を呼ぶテストが、実セッションのモデル名との不一致（ ``explicit model does not match Codex runtime model`` ）で落ちないようにする。
    Codex のモデル解決そのものを確かめるテストは、テストの本文か、テストが引数で要求する fixture の中で合成の ``CODEX_HOME`` と ``CODEX_THREAD_ID`` を設定し直す（または環境を辞書で渡す）ので、この fixture を使うモジュールでも通る（pytest は ``usefixtures`` の fixture を、引数で要求する fixture より先に準備する）。
    どの fixture も autouse ではない。test module で読み込んだプラグインの fixture はテスト一式から見えるため、autouse にすると読み込んだ後に収集したモジュールにも効く。

.. _test_support_usage:

利用方法
========

fixture 経由
------------

test module の先頭でプラグインを宣言する ::

    pytest_plugins = ("tools.test_support.plugin",)


    def test_something(workspace: Workspace, owned_worktree: Path) -> None:
        clone = workspace.projects["maatlog"].path  # 登録された clone

プロジェクトの指定や複数個の構築には ``workspace_factory`` を使う ::

    def test_two_projects(workspace_factory: Callable[..., Workspace]) -> None:
        built = workspace_factory(projects=("maatlog", "wabun"))

偽の担当だけを起動する test module は、モジュール単位で ``outside_runner`` を使う。
モジュールに後から足したテストにも効く ::

    pytest_plugins = ("tools.test_support.plugin",)
    pytestmark = pytest.mark.usefixtures("outside_runner")

外側が Codex のときに落ちる test module は、同じくモジュール単位で ``outside_codex`` を使う ::

    pytest_plugins = ("tools.test_support.plugin",)
    pytestmark = pytest.mark.usefixtures("outside_codex")

``outside_runner`` も使うモジュールは、同じ ``usefixtures`` に並べる ::

    pytestmark = pytest.mark.usefixtures("outside_runner", "outside_codex")

直接呼び出し
------------

::

    workspace = create_workspace(tmp_path / "repo")
    worktree = create_owned_worktree(workspace.root, tmp_path / "owned")
    result = run_uv_offline(
        ["run", "--project", "tools/devenv", "--no-sync", "pytest"],
        cwd=worktree,
        cache_dir=tmp_path / "uv-cache",
    )

``create_workspace`` と ``create_parent_repo`` は ``tools/devenv/pyproject.toml`` と ``tools/devenv/uv.lock`` を実 checkout からコピーしてコミットするため、このパッケージは親リポジトリ（ ``usaturn/maatlog-poc`` ）の checkout 内でのみ動く。
