MaatLog 0.0.0 PyPI 公開設計
============================

:Status: 承認済み
:Date: 2026-08-13
:Target repositories: ``usaturn/maatlog-poc`` (private parent), ``usaturn/maatlog`` (public)

目的
----

MaatLog の配布バージョンを ``0.0.0`` に変更し、
``sphinx-riddle-whisper`` と同じ GitHub Actions Trusted Publishing 方式で
TestPyPI の rehearsal と PyPI の本番公開を行える状態にする。
TestPyPI で生成物を検証した後、同じ public commit を ``v0.0.0`` として
タグ付けし、PyPI へ公開する。

この変更では API token やパスワードを GitHub に保存しない。PyPI と
TestPyPI に登録済みの Pending Trusted Publisher と GitHub OIDC を使用する。

前提条件
--------

2026-08-13 時点で、次の Pending Trusted Publisher は人間のオペレータにより
登録済みである。

.. list-table::
   :header-rows: 1

   * - Index
     - Project
     - Owner / repository
     - Workflow
     - GitHub Environment
   * - TestPyPI
     - ``maatlog``
     - ``usaturn/maatlog``
     - ``publish-to-pypi.yml``
     - ``testpypi``
   * - PyPI
     - ``maatlog``
     - ``usaturn/maatlog``
     - ``publish-to-pypi.yml``
     - ``pypi``

いずれの index にも ``maatlog`` project はまだ存在しない。Pending Publisher は
名前を予約しないため、公開準備から初回公開までを不必要に空けない。

所有境界と変更経路
------------------

private parent を共有ソースの正とする既存設計を維持する。
``pyproject.toml`` と ``uv.lock`` は shared path なので private parent で変更し、
``tools.public_sync export`` を通して public release branch へ反映する。
``.github`` は public-owned path なので、公開 workflow は public repository の
release branch だけで追加する。

公開準備は次の順序で統合する。

#. ``origin/main`` から private parent の feature worktree を作る。
#. private parent で shared metadata と lock file を変更する。
#. sync engine で public release worktree を生成し、そこへ public-owned workflow を追加する。
#. public 側を full verification し、public pull request を先にマージする。
#. private parent 側で shared files と新しい public gitlink が一致する状態を検証し、
   parent pull request をマージする。
#. 両 repository の default branch が同期した後に TestPyPI rehearsal を行う。
#. rehearsal で検証した public commit にだけ ``v0.0.0`` を付けて PyPI 公開を行う。

この順序により、public-owned workflow を private parent に混入させず、最終的に
private parent の shared source と public distribution source を一致させる。

パッケージメタデータ
--------------------

``pyproject.toml`` の version を ``0.1.0`` から ``0.0.0`` へ変更し、
``uv.lock`` の root package version も同期する。初回 PyPI project page が最低限の
情報を持つよう、次の metadata を shared configuration に追加する。

* description: ``A Sphinx extension that turns documentation projects into static blogs.``
* authors: ``[{ name = "usaturn" }]``
* classifiers:

  * ``Development Status :: 3 - Alpha``
  * ``Programming Language :: Python :: 3``
  * ``Programming Language :: Python :: 3.14``
  * ``Framework :: Sphinx :: Extension``

* ``project.urls.Homepage``: ``https://github.com/usaturn/maatlog``

既存の ``README.rst``、MIT license、Python ``>=3.14``、依存関係、
``uv_build`` backend は変更しない。distribution 名と import package 名はどちらも
既存の ``maatlog`` を維持する。

公開 workflow
-------------

public repository に ``.github/workflows/publish-to-pypi.yml`` を追加する。
workflow 全体の既定権限は ``contents: read`` とし、OIDC token を必要とする publish
job だけに ``id-token: write`` を付与する。build と publish を別 job にして、build
job に publish 権限を与えない。

Build job
~~~~~~~~~

build job は Ubuntu 上の Python 3.14 で checkout と uv setup を行い、
``uv build --out-dir dist --clear`` で sdist と wheel を作成する。
``uvx twine check --strict dist/*`` で metadata と long description を検証し、成功した
``dist/`` だけを GitHub artifact ``python-package-distributions`` として保存する。
GitHub Actions は ``sphinx-riddle-whisper`` と public CI の方針に合わせ、可変 tag ではなく
検証済み commit SHA へ固定する。

TestPyPI job
~~~~~~~~~~~~

``workflow_dispatch`` のときだけ実行する。GitHub Environment は ``testpypi``、
environment URL は ``https://test.pypi.org/p/maatlog`` とする。build artifact を取得し、
``pypa/gh-action-pypi-publish`` を OIDC で実行する。publish action には
``repository-url: https://test.pypi.org/legacy/`` を渡す。

PyPI job
~~~~~~~~

``refs/tags/v*`` の push event のときだけ実行する。GitHub Environment は ``pypi``、
environment URL は ``https://pypi.org/p/maatlog`` とする。同じ build artifact を取得し、
repository URL を上書きせず既定の PyPI へ OIDC publish する。
``workflow_dispatch`` は、tag ref を選択した場合でも PyPI job を起動してはならない。

GitHub Environments
-------------------

public repository に ``testpypi`` と ``pypi`` の GitHub Environment が存在し、workflow
内の名前と完全一致することを公開前 gate とする。PyPI credentials は登録しない。
production environment に reviewer や deployment branch rule を設定する場合も、OIDC の
subject と Pending Publisher の environment 名 ``pypi`` は変更しない。

repository の運用規則に従い、Environment 作成、pull request の merge、workflow の手動実行、
production tag の push は人間のオペレータが行う。エージェントは変更、検証、pull request、
実行手順、実行後の read-only 確認を担当する。

検証
----

コード統合前
~~~~~~~~~~~~

private parent では最初に ``git submodule update --init public`` を実行し、
``./scripts/ci/verify.sh full`` を唯一の full verification entrypoint とする。
public candidate でも同じ entrypoint を実行する。さらに clean な ``dist/`` に対して
次を確認する。

* wheel と sdist が各1個生成され、双方の filename と core metadata が ``0.0.0`` である。
* ``twine check --strict`` が双方に成功する。
* wheel と sdist に private parent 固有ファイルや secret が含まれない。
* wheel と sdist からそれぞれ隔離 install でき、``importlib.metadata.version("maatlog")``
  が ``0.0.0`` を返す。
* public workflow の trigger、job condition、environment、permissions、TestPyPI URL、
  action pin が設計どおりである。

TestPyPI rehearsal
~~~~~~~~~~~~~~~~~~

public default branch から ``Publish Python distribution`` を手動実行する。完了後、
TestPyPI JSON API と project page で ``0.0.0``、metadata、sdist、wheel を確認する。
TestPyPI index を明示した隔離環境で package を install し、version と import を確認する。
依存 package は TestPyPI に存在しない場合があるため、必要なら dependency index として
PyPI を併用するが、``maatlog`` 自体は TestPyPI から取得されたことを確認する。

PyPI production release
~~~~~~~~~~~~~~~~~~~~~~~~

TestPyPI で検証した public commit SHA と default branch HEAD が同一であること、public CI と
parent CI が成功していることを確認する。その commit に ``v0.0.0`` tag を付けて push する。
publish workflow 完了後、PyPI JSON API と project page で artifact と metadata を確認し、
通常の PyPI を使用する clean environment で ``maatlog==0.0.0`` を install して import と
version を確認する。

失敗時の扱い
------------

build、metadata check、CI、TestPyPI rehearsal の失敗時には production tag を作らない。
原因を修正し、新しい public commit で全検証をやり直す。PyPI と TestPyPI は同じ project
version の artifact を上書きできないため、``0.0.0`` が一部でも受理された後に artifact を
差し替えない。TestPyPI だけに ``0.0.0`` が公開された状態で修正が必要になった場合は、
本番 PyPI へ送る前に version 方針を人間のオペレータへ再確認する。PyPI への公開後に問題が
見つかった場合は、yank または新しい version による修正版を別作業として扱う。

対象外
------

* GitHub Release と release notes の自動生成
* changelog 導入
* API token を使用する fallback publisher
* 複数 Python version 向け wheel（本 package は pure Python wheel）
* TestPyPI/PyPI 上の既存 ``sphinx-riddle-whisper`` publisher の変更
