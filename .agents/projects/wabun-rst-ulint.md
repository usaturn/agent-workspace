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

順序は lock 確認、全 group の sync、import した docutils の版確認、pytest、ruff format/check、pyright（src）、uv build、twine check --strict。件数は固定しない。

開発中の関連テストと静的検査は `uv run --locked pytest <対象>`、`uv run --locked ruff check src tests`、`uv run --locked pyright src`。最終検証は個別コマンドでは代用せず `verify.sh full` を使う。

## 公開前の秘密検査と CI

commit 後・push 前に `repository-ownership` の `scan_before_push wabun-rst-ulint` を実行する。公開 CI が使う base の `.gitleaks.toml` と導入済み approved pin の Gitleaks で未公開 commit を検査し、成功時に出た SHA を新しい feature branch に push する。検出・設定取得・scanner の失敗時は push しない。

公開 PR の `CI` の `release-gate` と `secret-scan` は成功を確認する。`pull_request_target` の secret-scan は base 設定で head の Git object を検査する。イベント条件で意図的に skipped となる別イベントの同名ジョブを、必須ジョブの成功の代わりにしない。ワークスペースの CI 免除は適用しない。

## rst-writer の profile

既定 profile は指定しない。現在の `maatlog` は MaatLog の用語集・配置専用、`oss-python-extension` は Sphinx 9.1 以上の文書向けである。standalone の README.rst にどちらかを自動適用したり、存在しない profile を指定したりしない。RST 作業で profile が必要なら、その不足を報告して確認する。新しい profile の追加は別の変更とする。
