# usaturn/garden-order-knowledge-base の規則

## 概要

- リポジトリ: [usaturn/garden-order-knowledge-base](https://github.com/usaturn/garden-order-knowledge-base)
- 種類: `generic`、公開範囲: `private`
- 作成元: `repo-create` の `generic` profile

## 準備と作業場所

- `auto_prepare = false` のため、ワークスペースの main worktree から `uv run --project tools/devenv --locked python -m tools.workspace prepare garden-order-knowledge-base` を実行して clone する。
- `projects/garden-order-knowledge-base` は編集せず、同 clone の最新の `origin/main` からワークスペースの `.claude/worktrees/garden-order-knowledge-base-<topic>` に作業用 worktree を作る。
- 編集・検証・commit の前に、作業用 worktree の root で `repository-ownership` の `assert_working_root garden-order-knowledge-base` を実行する。
- Issue・PR の操作では、対象を `--repo usaturn/garden-order-knowledge-base` で明示する。
- 非公開リポジトリの fetch・push に HTTPS を使う場合は、`gh auth setup-git` で credential helper を設定する。

## 検証

作業用 worktree の root で `./scripts/verify.sh </dev/null` を実行する。

## CI とリリース

- GitHub Actions は無効で、`ci_required = false` のため公開 CI の確認は不要。上記のローカル検証を実行する。
- `release = false`。`true` の場合に限り `version-export` でタグの push や GitHub Release の作成を行える。`false` の場合は同スキルのリリース対象外。

## 公開前の秘密検査

`repository-ownership` の手順に従い、push 前に未公開の commit を検査する。

- 取り込み先の commit の root に `.gitleaks.toml` がある場合は、`scan_before_push garden-order-knowledge-base` を実行する。
- 無い場合は、`assert_working_root garden-order-knowledge-base` を通してから `git fetch --no-tags origin main` を実行し、`git rev-parse --verify refs/remotes/origin/main` と `git rev-parse --verify HEAD` で完全な SHA を得る。その順に `scan_commit_range <取り込み先の SHA> <HEAD の SHA>` へ渡し、設定ファイルを指定せずに検査する。
- 検査の失敗や秘密情報の検出があれば push しない。

## Issue の対象領域（area: ラベル）

| ラベル | 色 | 説明 |
| --- | --- | --- |
| `area: code` | `1d76db` | ソースコード・設定 |
| `area: docs` | `1d76db` | README などの文書 |
| `area: test-ci` | `1d76db` | テスト・検証 |
