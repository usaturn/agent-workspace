====================================================================
Private 開発用親リポジトリと Public 配布リポジトリの同期設計
====================================================================

:作成日: 2026-08-11
:対象: ``/workspaces/maatlog``
:親リポジトリ: ``https://github.com/usaturn/maatlog-poc.git`` （private）
:公開リポジトリ: ``https://github.com/usaturn/maatlog.git`` （public・空リポジトリとして作成済み）
:状態: ユーザー承認済み

目的
====

現在は MaatLog 本体を親リポジトリで管理し、個人開発環境を private な
``devenv`` サブモジュールで管理している。本設計では責務を反転し、個人開発環境を
親リポジトリへ取り込み、個人開発環境を含まない独立した公開用リポジトリを親配下の
``public/`` に置く。

到達目標は次のとおりである。

* private な親リポジトリを、共有コードと個人開発環境を含む唯一の正本にする
* ``usaturn/maatlog`` を新しい初期コミットから始まる単独利用可能な公開リポジトリにする
* 親から公開側への export と、公開側から親への import を安全に行えるようにする
* ``devenv`` を移行期間中はロールバック用に残し、安全確認後に削除できるようにする
* 親 CI で公開候補を先行検査し、公開後に発生する問題を可能な限り減らす

前提と制約
==========

* 共有ファイルの正本は常に private な親リポジトリである
* 公開側で受けた変更も、親へ import してレビューした後に正本へする
* ``public/`` のチェックアウトでは日常開発を行わない
* エージェントは親を作業ルートとして起動し、``public/`` に個人設定のリンクを作らない
* 同期はローカルの明示コマンドで行う
* CI は検査だけを行い、commit、push、PR 作成、merge、公開を自動実行しない
* ローカル ``main`` ブランチは作らず、正は ``origin/main`` とする
* 初回移行では既存 ``devenv`` の gitlink と ``.gitmodules`` エントリを削除しない
* ``usaturn/maatlog`` の過去履歴は親から移植せず、秘密情報を含まない新規履歴を作る

現状
====

親 ``origin/main`` は MaatLog 本体、テスト、ドキュメント、CI、``devenv`` gitlink を
追跡している。個人開発環境の実体は ``usaturn/maatlog-devenv`` にあり、親ルートの
``.agents``、``.claude``、``.codex``、``.devcontainer``、``.mcp.json``、
``CLAUDE.md``、``opencode.json`` は ``devenv`` 内への無視された相対シンボリック
リンクである。

既存の ``.gitmodules`` は ``devenv`` に ``ignore = all`` を設定している。これは
private 開発環境を公開親に載せる旧構成には適していたが、新構成では親自体を private
にし、public な子リポジトリを配下へ置く。

決定事項
========

.. list-table::
   :header-rows: 1
   :widths: 28 72

   * - 項目
     - 決定
   * - 正本
     - private 親。公開側の変更は import 後に親で確定する
   * - 公開リポジトリの配置
     - ``public/`` サブモジュール
   * - 公開 remote
     - ``https://github.com/usaturn/maatlog.git``
   * - 公開履歴
     - 新しい初期コミットから開始する
   * - 同期境界
     - 親が持つ明示的 allowlist
   * - ``.github/`` と ``.gitignore``
     - 親と公開側で別管理し、同期しない
   * - ``uv.lock``
     - 親と公開側の両方で追跡し、共有ファイルとして同期する
   * - ライセンス
     - MIT License、``Copyright (c) 2026 usaturn``。両側で同一内容を追跡する
   * - 個人エージェント設定
     - 親だけで追跡し、``public/`` へリンクもコピーもしない
   * - 旧 ``devenv``
     - 初回移行では固定して残す。安全性ゲート通過後の別 PR で削除可能にする

公開側をサブモジュールにする理由
==================================

採用: public サブモジュール
------------------------------

``public/`` の gitlink を「親が最後に確認した公開コミット」として使う。Git 標準の
clone、fetch、gitlink 差分により、同期基点を独自状態ファイルなしで記録できる。
親が private、子が public なので、公開リポジトリを単独 clone する第三者に private
認証を要求しない。

``public`` サブモジュールには ``ignore = all`` を設定しない。dirty 状態と gitlink
更新を親から検出する必要があるためである。

却下: ignore した独立 clone
-----------------------------

``public/`` 全体を ignore すると、取得、remote 検証、最後に同期した SHA の保存を
独自スクリプトと状態ファイルで再実装する必要がある。Git の gitlink と同等の機能を
不完全に複製するため採用しない。

却下: Git subtree
-----------------

subtree は親履歴に正本と生成コピーを二重に保存する。親専有・公開専有ファイルを
分ける allowlist 変換や、独立した ``.github/`` の双方向運用とも相性が悪いため採用
しない。

目標アーキテクチャ
==================

.. code-block:: text

   maatlog/                              private 開発用親・共有内容の正本
   ├── src/ tests/ docs/                 共有内容の正本
   ├── README*.rst pyproject.toml
   ├── uv.lock LICENSE                   共有内容の正本
   ├── scripts/ci/verify.sh              共通品質検査の入口
   ├── .agents/ .claude/ .codex/         親専有の個人開発環境
   ├── .devcontainer/ .mcp.json
   ├── CLAUDE.md opencode.json
   ├── .github/ .gitignore               親専有
   ├── sync/public-files.toml            親専有の同期契約
   ├── tools/public_sync/                親専有の同期ツールとテスト
   ├── devenv/                           移行期間だけ残す frozen submodule
   └── public/                           usaturn/maatlog submodule
       ├── src/ tests/ docs/             親から複製した共有内容
       ├── README*.rst pyproject.toml
       ├── uv.lock LICENSE
       ├── scripts/ci/verify.sh
       ├── .github/ .gitignore           公開側専有
       └── .git                          submodule の管理情報

``devenv`` 削除後も ``public/`` と同期ツールの配置・契約は変わらない。

ファイル所有権
==============

共有 allowlist
--------------

初期 allowlist は次のパスだけを共有する。

* ``src/``
* ``tests/``
* ``docs/``
* ``README.rst``
* ``README.ja.rst``
* ``pyproject.toml``
* ``uv.lock``
* ``LICENSE``
* ``scripts/ci/verify.sh``

allowlist 内は追加、更新、削除を正確に同期する。新しい共有パスは
``sync/public-files.toml`` のレビュー済み変更なしには公開しない。

親専有
------

以下は親だけで管理し、export しない。

* 個人開発環境とエージェント設定
* 親の ``.github/`` と ``.gitignore``
* ``.gitmodules``、``sync/``、``tools/public_sync/``
* ``.superpowers/``、``docs_draft/``、``reviews/``、キャッシュ、build 成果物
* ``devenv/`` と ``public/`` の gitlink

公開専有
--------

公開側の ``.github/``、``.gitignore``、公開リポジトリ固有の community・release
設定は公開側だけで管理する。export で上書きせず、親へ import しない。

未分類パス
----------

共有・親専有・公開専有のいずれにも分類されない変更は自動処理しない。同期ツールは
remote 状態を判定する前に、親 Git index の全追跡 path と ``P0..P1`` の public 差分 path の
両方をマニフェストで検査する。いずれかに未分類 path があれば、exact path list を理由にして
停止し、人が所有区分を決めてマニフェストを更新するまで先へ進まない。

同期状態モデル
==============

記号を次のように定める。

* ``P0``: 親の ``public`` gitlink が示す、最後に確認済みの公開コミット
* ``P1``: fetch 後の公開 ``origin/main``
* ``D``: 現在の親にある共有ファイル

``D`` の snapshot は共有 root の filesystem 全走査で作らない。親 Git index の
``git ls-files -s -z --cached --`` で列挙された追跡済み regular file だけを対象にし、各 path の
worktree 内容（bytes と executable mode）を読む。ignored/untracked path は含めず、symlink、gitlink、
欠落 file、その他の special file は unsafe とする。

gitlink は「完全一致する公開ツリー」を常に意味するのではなく、「ここまでの公開履歴を
親が確認した」という基点である。共有内容の一致は別途比較する。

.. list-table::
   :header-rows: 1
   :widths: 24 38 38

   * - 状態
     - 条件
     - 次操作
   * - synchronized
     - ``P0 = P1`` かつ ``D`` と ``P1`` の共有内容が一致
     - なし
   * - export required
     - ``P0 = P1`` だが ``D`` が異なる
     - export
   * - import required
     - ``P1`` が ``P0`` より fast-forward している
     - import または公開専有変更だけなら ack
   * - unsafe/diverged
     - non-fast-forward、remote 不一致、未分類変更、競合
     - 自動処理を停止して調査

同期ツール
==========

親専有の Python package ``tools/public_sync/`` を置き、すべて ``uv`` 経由で実行する。
外部向けインターフェースは次の四操作に固定する。

.. code-block:: bash

   uv run python -m tools.public_sync status
   uv run python -m tools.public_sync import
   uv run python -m tools.public_sync export
   uv run python -m tools.public_sync ack

``status``
----------

remote、HEAD、gitlink、``origin/main``、allowlist の差分を読み取り専用で調べ、前節の
状態と必要な次操作を表示する。CI でも使用する。

``import``
----------

公開側の共有変更を親の隔離 worktree・topic branch へ三方向マージする。commit や
push は行わない。

``export``
----------

親の共有内容から公開用の隔離 worktree・topic branch を生成する。``public/`` の
通常チェックアウトは読み取り専用の同期基点として扱い、直接開発しない。commit や
push は行わない。

``ack``
-------

公開専有変更だけが進んだ場合、または export PR が merge 済みの場合に、検証後の
``origin/main`` へサブモジュールを detached で進め、親の gitlink 更新を準備する。
共有変更が未 import の場合は拒否する。
成功後の gitlink は親 topic branch で commit するまで staged のままである。この間は
dirty preflight により ``status`` と ``export`` が停止するため、先に gitlink を commit
してから再実行する。

``import`` と ``export`` の operation は隔離 worktree を生成し、生成結果を Gitleaks で
検査するだけである。``prepare_import`` と ``prepare_export`` は
``./scripts/ci/verify.sh full`` を実行しない。CLI の ``next_action`` が人に完全 verifier の
実行を指示し、人または Phase 3 の parent CI が生成 worktree でその品質 gate を実行する。

公開側からの import
====================

1. 親、``public/``、既存一時 worktree の状態を preflight する
2. 公開 ``origin/main`` を fetch し、``P0`` が ``P1`` の祖先であることを確認する
3. ``P0..P1`` の変更を共有・公開専有・未分類へ分ける
4. 共有ファイルごとに ``P0``、現在の親 ``D``、``P1`` を比較する
5. 親だけの変更は維持し、公開だけの変更は import する
6. 双方の非競合テキスト変更は三方向マージする
7. 結果を親の隔離 worktree・topic branch に出力する
8. 生成した共有結果を Gitleaks で検査する
9. 人または CI が生成 worktree で ``./scripts/ci/verify.sh full`` を実行する
10. 人が差分を確認し、親への PR として取り込む
11. import 結果に ``P1`` への gitlink 更新を含める
12. merge 結果が ``P1`` と異なる場合は ``export required`` として公開側へ戻す

競合規則は次のとおりである。

.. list-table::
   :header-rows: 1
   :widths: 30 30 40

   * - 親
     - 公開
     - 動作
   * - 未変更
     - 変更
     - 公開変更を採用
   * - 変更
     - 未変更
     - 親変更を維持
   * - 同じ結果へ変更
     - 同じ結果へ変更
     - その結果を採用
   * - 別箇所のテキスト変更
     - 別箇所のテキスト変更
     - 三方向マージし、検証へ進む
   * - 同一箇所の変更
     - 異なる変更
     - 競合として停止
   * - 削除
     - 変更、またはその逆
     - 競合として停止
   * - 異なる binary 変更
     - 異なる binary 変更
     - 競合として停止

親からの export
================

1. 親の共有ファイルに未 commit 変更がないことを確認する
2. ``public/`` の remote、detached HEAD、gitlink を確認する
3. 公開 ``origin/main`` を fetch する
4. ``P1`` が ``P0`` より進んでいたら停止し、先に import または ack を要求する
5. ``P0`` から公開用の隔離 worktree・topic branch を作る
6. allowlist 内を親から複製し、allowlist 内の削除も反映する
7. 公開専有ファイルを変更していないことを確認する
8. 生成した公開 worktree を Gitleaks で検査する
9. 人または CI が生成 worktree で ``./scripts/ci/verify.sh full`` を実行する
10. commit-ready な差分を人へ提示する
11. 人が commit、push、公開側 PR、merge を行う
12. merge 後に ``ack`` で親の gitlink 更新を準備する

公開側が未 import の状態では export できないため、公開変更を親から上書きすることは
ない。

安全性と失敗時の動作
====================

同期処理は fail-closed とし、次の場合に停止する。

* remote URL が ``https://github.com/usaturn/maatlog.git`` と一致しない
* ``P0`` から ``P1`` が fast-forward でない
* 対象 worktree が dirty、または想定外の branch・HEAD 状態である
* 未分類パスがある
* 共有領域にシンボリックリンク、別 gitlink、socket、device 等の特殊ファイルがある
* パストラバーサルやリポジトリルート外参照を検出した
* 三方向マージで曖昧な競合が生じた
* 秘密情報検査または品質検査が失敗した

allowlist を第一防衛線とし、生成した公開 worktree と import 用の shared-only 一時ツリーを
Gitleaks でも検査する。Gitleaks は ``.devcontainer/install_beforehand.bash`` で version
``8.30.1`` と archive SHA-256
``551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb`` を固定する。
installer は ``GITLEAKS_VERSION`` と ``GITLEAKS_ARCHIVE_SHA256`` の exact assignment を1つずつ持ち、
parent CI の named install step も同名の値を1つずつ持つ。親専有 cross-file contract test は両 file
から値を抽出し、相互一致と上記 approved pair への一致を検証する。public 単独 checkout はこの
親専有 test/tool を import しない。
``devcontainer-lock.json`` に Gitleaks feature があるとは扱わない。upgrade では version、
checksum、cross-file contract test を同じ change で明示更新する。

失敗時はユーザーの既存 worktree を reset・削除しない。競合を含む隔離 worktree は
調査用に残し、そのパスと復旧方法を表示する。同期ツールは commit、push、PR 作成、
merge を行わない。

CI 設計
========

親と公開側の ``.github/`` は別管理する。共通する品質検査は共有ファイル
``scripts/ci/verify.sh`` に集約し、両側の独立した workflow から呼び出す。
同期 operation はこの full verifier を呼ばない。成功 response の ``next_action`` は人へ
生成 worktree での実行を求め、Phase 3 の parent CI ``public-candidate`` job が同じ責務を持つ。

親 CI
-----

親 CI は公開 CI の上位互換として次を実行する。

``quality`` matrix の各 run は checkout 後、共有 verifier 前に ``public`` submodule だけを初期化する。
full profile の repository contract が親 gitlink と checkout を比較できる状態にし、旧 ``devenv`` は
どの job でも初期化しない。

* ``uv.lock`` の整合性と lock 済み依存環境の再現
* unit、integration、acceptance test
* Ruff format、Ruff lint、Pyright strict
* wheel、sdist build
* 配布物への private ファイル混入検査
* clean 環境への配布物 install と distribution test
* 対応依存バージョンの minimum・latest 検査
* ``tools/public_sync`` の unit・integration test
* 公開 ``origin/main`` に未 import の変更がないことの検査
* 親の最新内容から一時生成した公開候補ツリーで、公開 CI 相当の全検査
* allowlist・危険パス・Gitleaks による公開漏えい検査
* 旧 ``devenv`` を使わない設定の静的検査と smoke test

親に未 export の正当な変更があること自体は CI failure にしない。最新の公開候補を
生成して検査し、結果を ``export required`` として報告する。一方、公開側に未 import
の変更があれば上書き防止のため failure にする。

公開 CI
-------

公開 CI は private 親や ``devenv`` に依存せず、単独 clone から共通検証入口を使って
test、lint、type check、build、distribution test を行う。公開固有の trigger、権限、
release 設定は公開側 ``.github/`` で管理する。

``devenv`` の移行
========================

一括コピーは行わず、役割ごとに移行する。

.. list-table::
   :header-rows: 1
   :widths: 38 62

   * - 現在の内容
     - 移行先・扱い
   * - ``.agents/``、``.claude/``、``.codex/``、``.devcontainer/``
     - 親ルートの実ファイルとして追跡し、旧 ``devenv/`` 絶対・相対参照をルート基準へ変更
   * - ``.mcp.json``、``CLAUDE.md``、``opencode.json``
     - 親ルートの実ファイルとして追跡
   * - 現在のルート側シンボリックリンク
     - 実ファイルへ置換後は不要
   * - ``docs/herdr-session-cwd-restore.md``
     - ``.devcontainer/docs/herdr-session-cwd-restore.md`` へ移し、親専有として追跡
   * - ``.devcontainer/README.md``
     - ルート所有と public 同期の新運用に合わせて書き直す
   * - ``setup.sh`` と旧 submodule 専用検査
     - 移行後に不要ならコピーせず、frozen submodule 内だけに保存
   * - 旧 submodule 設計書と ``docs_draft/`` の履歴メモ
     - 初回移行ではコピーせず、frozen submodule と Git bundle に保存
   * - ``devenv/.gitignore``
     - 親へ上書きせず、必要な規則だけ選別

移行時に ``devenv`` を参照する設定、スキル、スクリプトを検索し、ルート配置へ合わせる。
少なくとも ``.claude/settings.json`` の旧 gitlink drift hook は削除し、追跡済み評価結果等に
含まれる ``/workspaces/maatlog/devenv/`` はルート配置へ更新または再生成する。運用中の
設定から旧パスがなくなることを検査する。サブモジュールは現在の gitlink に固定し、
移行開始後は更新しない。

親 ``.gitignore`` から、実ファイルとして追跡する ``.agents``、``.claude``、
``.codex``、``.devcontainer``、``.mcp.json``、``CLAUDE.md``、``opencode.json`` と
``uv.lock`` の除外規則を取り除く。公開側 ``.gitignore`` でも ``uv.lock`` を除外しない。

初期構築
========

1. 親と ``devenv`` の ref、gitlink、作業状態を記録し、Git bundle を作る
2. ``origin/main`` から隔離 worktree と移行用 topic branch を作る
3. 個人開発環境を親ルートへ移す
4. ``uv.lock``、``LICENSE``、同期契約、同期ツール、共通 CI 入口を親へ追加する
5. 空の ``usaturn/maatlog`` を一時ディレクトリへ clone する
6. allowlist から公開初期ツリーを生成する
7. 公開専有の ``.github/`` と ``.gitignore`` を追加する
8. 公開単体の全品質検査と秘密情報検査を行う
9. 人が公開初期 commit を確認し、commit・push する
10. 親の ``public/`` に公開リポジトリを submodule として追加する
11. ``public/`` を ``origin/main`` へ detached で置き、ローカル ``main`` を残さない
12. 親の移行差分を検証し、親側 PR として取り込む
13. 旧 ``devenv`` は gitlink を固定したまま残す

``.gitmodules`` は移行期間中、旧 ``devenv`` と新 ``public`` の二エントリを持つ。
``devenv`` 削除後は ``public`` のエントリだけを残す。

ロールバック
============

初回移行を戻す場合は親側の移行 commit を revert し、親ルートへ移した実ファイルを
取り除いた後、保存済み ``devenv`` の ``setup.sh`` で従来の相対リンクを再生成する。
親と ``devenv`` の Git bundle を、移行と安全確認が終わるまで保持する。

公開初期 commit は allowlist と安全性検査を通した独立成果物であり、親から接続を外しても
公開リポジトリとして残せる。親から ``public`` gitlink を外すことと、公開 remote の削除は
別操作であり、同期ツールは remote を削除しない。

旧 ``devenv`` の最終削除ゲート
===============================

旧 gitlink と ``.gitmodules`` エントリの削除は初回移行とは別 PR にし、以下をすべて
満たした後に行う。

* ``devenv`` を初期化しない fresh clone で Dev Container とエージェント設定が成立する
* ``devenv`` なしで親の全 test、lint、type check、build が通る
* import、export、status、ack が ``devenv`` に依存しない
* 運用中の設定・スキル・スクリプトに ``devenv/`` 参照が残っていない
* バックアップから旧方式を復元する手順が実証されている
* 複数回の通常開発セッションで旧サブモジュールなしの問題が発生していない

親から削除した後も ``usaturn/maatlog-devenv`` remote は private archive として保持できる。

テスト戦略
==========

同期ツールの unit test
-----------------------

* manifest の重複、包含関係、未知区分、危険パスを拒否する
* 追加、更新、削除を正しく分類する
* 三方向マージの全競合規則を検証する
* symlink、gitlink、特殊ファイル、ルート外参照を拒否する
* 状態モデルの四状態を正しく判定する

一時 Git リポジトリを使う integration test
--------------------------------------------

* clean sync、parent-only change、public-only change
* 双方の非競合変更と競合変更
* 公開専有変更だけの ack
* delete-vs-modify と binary conflict
* remote 不一致、non-fast-forward、stale checkout、dirty worktree
* export が公開専有ファイルを保持すること
* import/export が commit・push を行わないこと

end-to-end test
---------------

* 生成した公開ツリーを単独リポジトリとして検査する
* shared acceptance suite は ``sync`` や ``tools.public_sync`` を import せず public 単独で実行する
* manifest shared root の index/UTF-8 本文漏えい検査は親専有 ``tools/public_sync/tests`` で実行する
* ``uv.lock`` と共有ファイルが byte-for-byte で一致する
* ``uv`` による環境再現、全 test、Ruff、Pyright、build、distribution test を実行する
* wheel と sdist に親専有ファイルが入らないことを確認する
* Gitleaks と危険パス検査を実行する
* ``devenv`` を取得しない fresh clone で親の開発環境を smoke test する

完了条件
========

* 親ルートの個人開発環境が実ファイルとして追跡され、``devenv`` なしで利用できる
* ``usaturn/maatlog`` が MIT License の新規履歴を持つ単独利用可能な公開リポジトリになる
* ``public/`` が公開 remote の確認済み commit を指す submodule になる
* allowlist 外の親ファイルが公開初期 commit と配布物に含まれない
* 公開変更を import しないまま export できない
* 親 CI が公開候補を生成し、公開 CI 相当以上の品質検査を通す
* commit、push、PR、merge はすべて人の明示操作として残る
* 初回移行完了時点では ``devenv`` がロールバック用に残る
* 後日の ``devenv`` 削除が public 同期設計を変更せずに実行できる
