# wabun-rst-ulint（usaturn/wabun-rst-ulint）の規則

`projects.toml` の `[projects.wabun-rst-ulint]` に登録したリポジトリの規則。作業の前に `repository-ownership` が読ませる。

## 概要と互換性

日本語の reStructuredText を検査・修正する Python CLI。パッケージ本体とテスト・README はこの公開リポジトリに置く。開発環境・エージェント設定はワークスペースに置く。

Python は 3.14 以上。docutils は現行の lock と公開検証が指定する 0.22.4 を使う。既存 CLI の引数・終了コード・ファイル更新の安全条件を維持し、互換性に影響する変更は Issue と PR で明示する。

## 準備と作業場所

既定の clone は `projects/wabun-rst-ulint`。`prepare` の setup は `uv sync --locked --all-groups`。clone 自身は編集せず、その最新 `origin/main` から親の `.claude/worktrees/` に作った独立 worktree で作業する。

編集・検証・commit の前に、worktree root で `repository-ownership` の `assert_working_root wabun-rst-ulint` を実行する。Issue / PR は常に `--repo usaturn/wabun-rst-ulint`。

## 検証

worktree root で `./scripts/ci/verify.sh full` を実行する。現在受け付ける profile は `full` だけであり、`quick` / `static` は使わない。

順序は lock 確認、全 group の sync、import した docutils の版確認、pytest、ruff format/check、ty（`ty check`。対象は `pyproject.toml` の `[tool.ty.src].include`）、uv build、twine check --strict。件数は固定しない。

開発中の関連テストと静的検査は `uv run --locked pytest <対象>`、`uv run --locked ruff check src tests`、`uv run --locked ty check`。最終検証は個別コマンドでは代用せず `verify.sh full` を使う。

## 公開前の秘密検査と CI

commit 後・push 前に、`repository-ownership` の `scan_before_push wabun-rst-ulint <base-remote> <base-branch>` を実行する。base の `.gitleaks.toml` と導入済みの Gitleaks で未公開 commit を検査し、成功時に出た SHA を新しい feature branch に push する。base の値は `repository-ownership` の「公開前の秘密検査」の決め方に従う。検出・設定取得・scanner の失敗時は push しない。

公開 PR の `CI` の `release-gate` と `secret-scan` は成功を確認する。`pull_request_target` の secret-scan は base 設定で head の Git object を検査する。イベント条件で意図的に skipped となる別イベントの同名ジョブを、必須ジョブの成功の代わりにしない。ワークスペースの CI 免除は適用しない。

## rst-writer の profile

既定 profile は指定しない。現在の `maatlog` は MaatLog の用語集・配置専用、`oss-python-extension` は Sphinx 9.1 以上の文書向けである。standalone の README.rst にどちらかを自動適用したり、存在しない profile を指定したりしない。RST 作業で profile が必要なら、その不足を報告して確認する。新しい profile の追加は別の変更とする。

## リリース

`version-export` で登録名 `wabun-rst-ulint` とバージョンを指定する。通常リリースは `usaturn/wabun-rst-ulint` で完結する。

### バージョンの定義元と更新対象

定義元は `pyproject.toml` の `[project].version`。現行構成の更新対象は `pyproject.toml` と `uv.lock` の `name = "wabun-rst-ulint"` エントリである。lock は手編集せず `uv lock` で再生成する。版固有の配布物名・メタデータの期待値が追加されていないか、実行時の `origin/main` でも確認する。

```bash
rg -n '^version' pyproject.toml
rg -n -A1 '^name = "wabun-rst-ulint"' uv.lock
rg -nF "wabun-rst-ulint-$CURRENT_VERSION" tests -g '*.py'
rg -nF "wabun_rst_ulint-$CURRENT_VERSION" tests -g '*.py'
rg -nF "Version: $CURRENT_VERSION" tests -g '*.py'
```

新版への更新後、上記の版固有検索を再実行し旧版の残存を確認する。一致なしと読み取りエラーは区別する。裸の版番号の一括置換はしない。MaatLog 用の `docs/conf.py`、配布物テスト・glossary を新設しない。

### 検証と公開 CI

worktree root の `./scripts/ci/verify.sh full` を通す。公開 CI の `release-gate` と `secret-scan` の成功確認を省略しない。commit 後・push 前には上記の秘密検査を行う。明示 stage 対象は実際に更新した `pyproject.toml` / `uv.lock` と、版に関する既存テストを変更した場合だけそのファイル。

### PR、タグ、公開確認

- PR のマージ方式: `MERGE_METHOD=squash`
- タグ: 注釈付き `v<version>`、注釈 `wabun-rst-ulint <version>`。merge SHA を固定し、共通 tag guard を通す
- 公開トリガー: `.github/workflows/publish-to-pypi.yml` の `v*` push。workflow_dispatch は TestPyPI 用であり通常の PyPI リリースとは区別する
- `PUBLISH_WORKFLOW="Publish Python distribution"`
- 配布サービス: PyPI、`PACKAGE_NAME=wabun-rst-ulint`
- 公開確認: 今回の tag / SHA に対応する workflow の completed / success、`https://pypi.org/pypi/wabun-rst-ulint/<version>/json` の成功、GitHub Release の tag / 本文

### リリースノート

英日を 1 対 1 で併記し、利用者が観測できる CLI の引数・終了コード・出力・検査/修正の変更を影響単位でまとめる。互換性に影響する変更は `BREAKING` と移行手順を明示する。内部の bump / CI / test / lint の commit 列挙はしない。

## Issue の対象領域（area: ラベル）

このリポジトリの Issue に付ける `area:` の値。形と付け方は `.agents/issue-format.md`。1 Issue に 1 つ以上、最も具体的なものを付ける。

| ラベル | 色 | 説明 |
|---|---|---|
| `area: rules` | `1d76db` | 検査・修正の規則（checkers/） |
| `area: cli` | `1d76db` | 引数・出力・終了コード・ファイルの更新 |
| `area: docs` | `1d76db` | README などの文書 |
| `area: release` | `1d76db` | バージョン・配布・リリース |
| `area: test-ci` | `1d76db` | テスト・検証・CI |
