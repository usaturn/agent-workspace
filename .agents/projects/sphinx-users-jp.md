# 日本 Sphinx ユーザ会サイト（sphinx-users-jp）

日本 Sphinx ユーザ会の公開サイトを Sphinx でビルドする。Issue と PR の操作には毎回 `--repo sphinxjp/sphinx-users.jp` を付ける。branch、Issue、PR、ラベル、issue-to-pr の実行記録コメントは公開される。非公開情報や設計・調査の下書きは親ワークスペースに置く。

## 準備と作業場所

親ワークスペースで次を実行する。初回は `projects/sphinx-users-jp` に clone し、`uv sync --locked` で依存を入れる。コンテナ起動時の自動準備は無効。開発環境は親の Dev Container を使う。サイト側の `.devcontainer/` と `Dockerfile` は使用しない。

```bash
uv run --project tools/devenv --locked python -m tools.workspace prepare sphinx-users-jp
```

サイトの既定 branch は `master`。サイトの Issue への着手は、たとえば `/issue-to-pr sphinx-users-jp#1 --base master` と指定する。issue-to-pr が clone の `origin/master` から作業用 worktree を作り、base を記録する。手作業の branch を既存の Issue 用 worktree として引き継がない。

手作業で始める場合も、repository-ownership の手順で登録された clone の `master` を fetch し、最新の `origin/master` から親の `.claude/worktrees/` に feature branch の worktree を作る。編集・検証・commit の前にそのルートで `assert_working_root sphinx-users-jp` を実行する。`origin/main` を前提にする `repo-cleanup-after-merge` はこのサイトに使用しない。

## 検証と公開

```bash
uv sync --locked && uv run sphinx-build -M html source build -N -T
```

公開 CI と同じ Sphinx コマンドで HTML を生成する。ローカルでは lock の鮮度も確認する。成果物は `build/html/` に出力され、commit の対象外。PR では公開 CI の HTML ビルドが成功したことを確かめる。

`master` への push で GitHub Actions が AWS S3 に同期し、本番サイトが更新される。エージェントによる `master` への直接 push とマージを禁止する。issue-to-pr は `--base master` を付け、`--merge` を付けず PR 作成まで行う。マージは人が行う。

レビュー修正の依頼には「マージ禁止」と明記する。`review-fix-planning`、`review-verify`、`pr-review-fix-loop` の対象は現在 `usaturn` 配下に限られる。このサイトでは単独の `pr-review` の指摘を feature branch の担当が修正し、再度のビルドと秘密検査を通した commit を同じ branch に push する。公開 CI の成功を確かめて人に引き渡す。

## 公開前の秘密検査

サイトの base には `.gitleaks.toml` が無いため、Dev Container に導入した approved pin の Gitleaks の既定規則を使う。repository-ownership の Bash 関数と `TOOL_ROOT` を同じシェルに用意し、サイトの作業 worktree のルートで実行する。

```bash
scan_sphinx_users_jp() (
    assert_working_root sphinx-users-jp || return 1
    for file in .gitleaks.toml .gitleaksignore; do
        if [[ -e "$file" || -L "$file" ]]; then
            printf 'ローカルの %s を確認してから検査してください\n' "$file" >&2
            return 1
        fi
    done
    base_sha="$(scan_base_sha origin master)" || return 1
    base_config="$(git ls-tree "$base_sha" -- .gitleaks.toml)" || return 1
    if [[ -n "$base_config" ]]; then
        printf 'base の .gitleaks.toml を使う検査手順を確認してください\n' >&2
        return 1
    fi
    head_sha="$(git rev-parse --verify HEAD)" || return 1
    scan_commit_range "$base_sha" "$head_sha" || return 1
    printf '%s\n' "$head_sha"
)
```

`VERIFIED_SHA` に正式な検証が通った commit の完全な SHA、`FEATURE_BRANCH` に自分が作業中の feature branch 名を設定する。commit 後、push 前に次を実行する。

```bash
SCANNED_SHA="$(scan_sphinx_users_jp)" \
    && [[ "$SCANNED_SHA" == "${VERIFIED_SHA:?}" && "${FEATURE_BRANCH:?}" != master ]] \
    && [[ "$(git branch --show-current)" == "$FEATURE_BRANCH" ]] \
    && uv run --project "$TOOL_ROOT/tools/devenv" --locked python "$TOOL_ROOT/.agents/scripts/push_verified_sha.py" \
        --checkout "$PWD" --sha "$SCANNED_SHA" --branch "$FEATURE_BRANCH"
```

## Issue の対象領域

| ラベル | 色 | 説明 |
|---|---|---|
| `area: content` | `1d76db` | サイトの記事・翻訳・イベント案内 |
| `area: site` | `1d76db` | Sphinx の設定・テーマ・依存関係 |
| `area: ci` | `1d76db` | GitHub Actions のビルド・配信設定 |
