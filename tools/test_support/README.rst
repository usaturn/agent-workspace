.. _test_support:

==========================================
test_support: 実環境の形をした共有 fixture
==========================================

.. _test_support_overview:

概要
====

``tools/test_support`` は、実親リポジトリの形をした入力を共有するテスト補助パッケージである。
ワークスペースと、一覧（ ``projects.toml`` ）に登録した ``projects/<name>`` の clone、そこから作る ``.venv`` の無い新規 worktree を、ローカルの bare remote だけで再現する。
段階 2（Issue #628）より前の ``public`` submodule を持つ親の形も、移行のテストと汎用の submodule のテストのために残している。
ネットワーク・実 PR・実 herdr は使わない。

.. _test_support_provides:

提供物
======

``tools.test_support.repos``
    ``create_workspace`` は、今の実環境の形（ワークスペースと ``projects/<name>`` の clone）をローカルの bare remote 経由の clone として作り、 ``Workspace`` （ ``root`` ・ ``origin`` ・ ``registry`` ・ ``projects`` ）を返す。
    ワークスペースは ``.gitignore`` （ ``/projects/`` ・ ``/.claude/worktrees/`` ）と ``projects.toml`` （各プロジェクトは既定の ``path`` 、 ``repo`` は ``usaturn/<name>`` ）を tracked に持つ。
    各 checkout は実 checkout と同じく ``origin/main`` の detached HEAD で、ローカルの ``main`` ブランチを持たない。origin は GitHub の URL で、fetch・push は ``insteadOf`` でローカルの bare remote に向く（ ``tools.workspace`` の ``which`` で登録先を判定できる）。
    ブランチが必要なテストは ``git -C <root> switch -c <branch> origin/main`` で自分で作る。
    プロジェクトの clone はルートに ``pyproject.toml`` と ``uv.lock`` を tracked に持つ。内容は最小の placeholder で、clone で ``uv`` を実行する用途には使えない。

    ``create_parent_repo`` は、段階 2 より前の形（ ``public`` submodule。 ``git ls-files -s public`` が mode ``160000`` の gitlink）の親 repository を作る。
    submodule は初期化済みで、gitlink の commit を checkout した状態（ ``SubmoduleState.PINNED`` 。 ``git submodule status`` の先頭が空白）で作る。
    旧 ``public/`` の移行のテストと、汎用の submodule の扱いのテストに使う。

    ``create_owned_worktree`` は ``git worktree add --detach`` で ``.venv`` を持たない worktree を作る。

``tools.test_support.pi``
    ``install_pi_superagents`` は、 ``pi install npm:@teelicht/pi-superagents`` と同じ配置（agent dir の ``settings.json`` の ``packages`` と ``npm/node_modules/@teelicht/pi-superagents/`` ）を一時の agent dir に作り、同梱の ``default-config.json`` のパスを返す。
    ランチャーの起動前の tier の確認は、Pi の SDK で親 Pi が読み込む pi-superagents を探し、その同梱の tier も確かめる（Issue #764）。見つからなければ起動しないので、ランチャーを一時 HOME で起動するテストはこれを使う。
    同梱の tier（ ``model_tiers`` ）を省くと空になり、確かめる tier を足さない。
    ``write_pi_sdk_package`` は、CLI は偽のまま、SDK だけを PATH の実物の Pi の再 export にした Pi のパッケージ（ ``package.json`` と ``sdk.mjs`` ）を書く。 ``overrides`` の export は再 export より優先されるので、Pi の更新で SDK の一部が変わった場合を作れる。

``tools.test_support.agy``
    ``write_agy_cli(directory, scenario="success")`` は、実 agy 1.5.8 の観測に沿う stream-json を返す Python CLI を一時ディレクトリに書き、そのパスを返す。
    ``agent.command = [sys.executable, str(path)]`` で実プロセスとして起動し、一時 HOME とローカル repository の fixture を組み合わせる。実 agy・Google 認証・ネットワークは使わない。
    stdin の 1 件の user.content を実際に読み、最終 result.response で返す。途中の agent_response、tool の ACTIVE / DONE、ACTIVE から ERROR へ終わる tool、初出が ERROR の tool、その後の応答を含む。
    隣の ``scenario.json`` には scenario に加え、観測モデルを変える ``observed_model``、text 応答の ``result_shape``、指示されたファイルを読む ``skill_paths`` を渡せる。
    ``skill_paths`` は絶対パスまたは CLI の cwd 相対で、解決した絶対パスが入力の指示に含まれるファイルだけを読み、内容を結果へ返す。
    ``authentication`` は init の無い ERROR、``incomplete`` は未完了 tool、``malformed`` は破損行、``response_before_input`` / ``mixed_conversation`` / ``changed_step_type`` は stream の整合性違反を再現する。
    ``tool_error_without_response`` は tool の ERROR より後の DONE agent_response だけを除き、終端 SUCCESS を残す。
    ``receipt`` は runner の request.json から現在の ID を読み、正常 stream と異なる payload の success receipt を置く。余分な receipt が成功や payload を上書きする誤りの検証に使う。

``tools.test_support.plugin``
    pytest fixture ``outside_runner`` ・ ``outside_codex`` 。
    ``outside_runner`` は、テストの中だけ ``AGENT_RUNNER_DEPTH`` を外す。
    runner の担当（ ``AGENT_RUNNER_DEPTH`` が 1 以上）が関連テストを実行しても、偽の adapter・偽の CLI だけを起動するテストが ``nested_invocation`` で落ちないようにする。
    本物の担当を起動しうるテストには使わない。
    ``outside_codex`` は、テストの中だけ ``CODEX_THREAD_ID`` と ``CODEX_HOME`` を外す（Issue #761）。
    Codex から検証入口を実行しても、明示したモデル名で pr-review の helper を呼ぶテストが、実セッションのモデル名との不一致（ ``explicit model does not match Codex runtime model`` ）で落ちないようにする。
    Codex のモデル解決そのものを確かめるテストは、テストの本文か、テストが引数で要求する fixture の中で合成の ``CODEX_HOME`` と ``CODEX_THREAD_ID`` を設定し直す（または環境を辞書で渡す）ので、この fixture を使うモジュールでも通る（pytest は ``usefixtures`` の fixture を、引数で要求する fixture より先に準備する）。
    どの fixture も autouse ではない。test module で読み込んだプラグインの fixture はテスト一式から見えるため、autouse にすると読み込んだ後に収集したモジュールにも効く。

``tools.test_support.isolation``
    テスト全体の起動時に効く pytest plugin。 ``tools/devenv/pyproject.toml`` の ``addopts`` で ``-p`` 指定して読み、 ``pytest_configure`` で ``REVIEW_EVAL_CONFIG`` を空文字（収集を明示的に無効）にする（Issue #835）。
    利用者の設定（ ``~/.config/agent-workspace/review-eval.toml`` ）の有無・値にかかわらず上書きし、テストに読ませない。
    収集の仮想記録（判断の記録・finalize の結果）は review_dir を持たないので、利用者の実設定が有効で fixture の repo が sources に入っていると、テストの記録が実の私有の保存先へ書かれうるためである。
    autouse の fixture ではなく起動時に 1 回だけ設定するので、fixture を使わないテストと子プロセスにも効く。
    収集を有効にして確かめるテストは、テストの中で ``monkeypatch.setenv("REVIEW_EVAL_CONFIG", <一時の設定>)`` で上書きする（終わると空文字に戻る）。

``tools.test_support.review_eval``
    ``write_collection_config`` は、収集の設定（ ``review-eval.toml`` ）を一時ディレクトリに書く。承認済み（ ``enabled = true`` ）で、秘密検査には ``FAKE_SCANNER`` （検出なしの空のレポートを書く偽の scanner）を使う。
    ``write_projects_toml`` は、 ``[workspace]`` と ``[projects.<repo名>]`` を持つ ``projects.toml`` を書く。
    ``make_observation`` は最小の observation を作り、 ``put_revisions_worker`` は spawn したプロセスから保存先へ書くための worker である。

.. _test_support_usage:

利用方法
========

fixture 経由
------------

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
