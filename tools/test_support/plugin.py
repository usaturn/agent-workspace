"""`tools.test_support` の pytest fixture。

利用側の test module で ``pytest_plugins = ("tools.test_support.plugin",)``
を宣言して読み込む。

ここの fixture は autouse にしない。test module で読み込んだプラグインの fixture は
テスト一式から見え、autouse だと読み込んだ後に収集したモジュールにも効く。
"""

from __future__ import annotations

import pytest


@pytest.fixture
def outside_runner(monkeypatch: pytest.MonkeyPatch) -> None:
    """テストの中だけ ``AGENT_RUNNER_DEPTH`` と ``AGENT_RUNNER_RUNS`` を外し、
    runner の担当の中でもテストを実行できるようにする。

    runner は担当に呼び出し元の深度 + 1 を付け、深度 2（孫）以上では ``run_workflow`` と CLI が
    ``nested_invocation`` で止まる（入れ子の防止）。偽の adapter・偽の CLI だけを起動するテストも
    本物の ``run_workflow`` を通るので、担当が関連テストを実行すると検査したい挙動の前に落ちる。
    子（深度 1）の中で実行すると、偽の担当に付く深度も controller から起動したときと変わる。
    ``AGENT_RUNNER_RUNS`` も runner の試行の印なので同じく外す。

    偽の担当だけを起動する test module が、モジュール単位で明示して使う::

        pytest_plugins = ("tools.test_support.plugin",)
        pytestmark = pytest.mark.usefixtures("outside_runner")

    本物の担当を起動しうるテストには使わない。入れ子の防止そのものを確かめるテストは、
    テストの中で ``AGENT_RUNNER_DEPTH`` を設定し直すので、この fixture を使うモジュールでも通る。
    """
    monkeypatch.delenv("AGENT_RUNNER_DEPTH", raising=False)
    monkeypatch.delenv("AGENT_RUNNER_RUNS", raising=False)


@pytest.fixture
def outside_codex(monkeypatch: pytest.MonkeyPatch) -> None:
    """テストの中だけ ``CODEX_THREAD_ID`` と ``CODEX_HOME`` を外し、Codex の中でもテストを実行できるようにする。

    pr-review の helper は ``CODEX_THREAD_ID`` があると ``CODEX_HOME`` （無ければ ``~/.codex`` ）の
    rollout から実セッションのモデル名を読み、明示したモデル名と食い違うと止まる（モデル名の偽装の拒否）。
    明示したモデル名で helper を呼ぶテストは、Codex から検証入口を実行すると検査したい挙動の前に落ちる。

    外側が Codex のときに落ちる test module が、モジュール単位で明示して使う::

        pytest_plugins = ("tools.test_support.plugin",)
        pytestmark = pytest.mark.usefixtures("outside_codex")

    Codex のモデル解決そのものを確かめるテストは、テストの本文か、テストが引数で要求する fixture の中で
    合成の ``CODEX_HOME`` と ``CODEX_THREAD_ID`` を設定し直す（または環境を辞書で渡す）ので、
    この fixture を使うモジュールでも通る。pytest は ``usefixtures`` の fixture を、引数で要求する
    fixture より先に準備する。
    """
    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    monkeypatch.delenv("CODEX_HOME", raising=False)
