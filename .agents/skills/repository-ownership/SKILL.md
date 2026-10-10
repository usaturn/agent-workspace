---
name: repository-ownership
description: このリポジトリでどんな作業を始めるときにも使う。Issue・worktree・PR を作る前や検証を実行する前に、変更がプロジェクト（projects.toml の [projects.<name>]。既定では projects/<name> に clone する）とワークスペース（[workspace]。この開発環境リポジトリ）のどちらに属するかを決める。編集・テストの実行・PR をリポジトリに振り分ける前に読み込む。
---

# リポジトリの分担

このワークスペースの作業は、ワークスペース自身のリポジトリと、`projects.toml` に登録したプロジェクトのリポジトリに分かれている。作業を誤ったリポジトリに振り分けると、作業が失われる（プロジェクトの変更をワークスペースにだけ commit すると、プロジェクトのリポジトリに届かない）か、誤ったリポジトリに Issue・PR が作られる。

| 対象 | 登録 | checkout 先 | 既定の base |
|---|---|---|---|
| プロジェクト: アプリケーションのコード・テスト・文書・配布物など、そのリポジトリにあるファイル | `[projects.<name>]` の `repo` | 登録された clone（`path`。既定は `projects/<name>`） | そのリポジトリの `origin/main` |
| ワークスペース: `.agents/`、`.claude/`、`.devin/`、`.codex/`、`.pi/`、`.cursor/`、`tools/`、`scripts/ci/verify-devenv.sh`、`.devcontainer/`、`projects.toml` | `[workspace]` の `repo` | この checkout | 親の `origin/main` |

## 作業の前に振り分け先を決める

ワークスペースの checkout の中で、branch・worktree・Issue・PR を作る前にこの route check を実行する。`TOOL_ROOT` には、ワークスペースの main worktree（親 checkout で `uv run --no-project python .agents/scripts/agent_tmp.py root` が出力するパス）を入れる。route check は、作業する場所の checkout の origin を `projects.toml` と照合して登録先を決める。一覧に無い origin なら止まる。

```bash
# repository-ownership route check
: "${TOOL_ROOT:?set TOOL_ROOT to the workspace main worktree (agent_tmp.py root)}"

workspace_cli() {
    (cd -- "$TOOL_ROOT" && uv run --project tools/devenv --locked python -m tools.workspace "$@")
}

# 作業する場所（既定は現在のディレクトリ）の登録先を JSON で出す。一覧に無い origin なら終了コード 2 で止まる
route_of() {
    local target
    target="$(cd -- "${1:-.}" && pwd -P)" || return 1
    workspace_cli which "$target"
}

# 名前か owner/repo の登録先を JSON で出す
route_show() {
    workspace_cli show "$1"
}

# プロジェクトの登録された clone を確かめ、その絶対パスを出す。clone が無い・別のリポジトリなら止まる
project_clone() {
    # zsh では path・status が特別な変数なので、これらの名前を変数に使わない
    local route clone_path repo actual actual_repo actual_checkout
    route="$(route_show "$1")" || return 1
    clone_path="$(jq -er .path <<<"$route")" || return 1
    repo="$(jq -er .repo <<<"$route")" || return 1
    # route_of の標準エラー（workspace: の理由や uv の警告）は標準出力の JSON と混ぜず、そのまま見せる
    if ! actual="$(route_of "$clone_path")" \
        || ! actual_repo="$(jq -er .repo <<<"$actual")" \
        || ! actual_checkout="$(jq -er .checkout <<<"$actual")" \
        || [[ "$actual_repo" != "$repo" || "$actual_checkout" != "$clone_path" ]]; then
        printf 'repository-ownership: %s is not a clone of %s; clone it with: (cd %s && uv run --project tools/devenv --locked python -m tools.workspace prepare %s)\n' \
            "$clone_path" "$repo" "$TOOL_ROOT" "$1" >&2
        printf 'repository-ownership: if something else is at %s, check it and move it away first\n' "$clone_path" >&2
        return 1
    fi
    printf '%s\n' "$clone_path"
}
```

`route_of` か `project_clone` が失敗したら停止する（agent の bash は `set -e` ではないので、worktree のブロックは `&&` でつないで、失敗した時点で止まるようにしている）。代わりの root を推測しない。登録先がプロジェクトなら、作業の前に `route_show` の `rules`（`.agents/projects/<name>.md`）を読む。登録された clone が無い場合は、`project_clone` が示す `python -m tools.workspace prepare <name>` で clone する（Dev Container の作成時にも同じ処理が動く）。別のリポジトリが置かれている場合は、中身を確かめて退かしてから同じ手順を実行する。プロジェクトの checkout がおかしく見えるという理由で、プロジェクトの作業をワークスペースに振り替えてはならない。

## プロジェクトの振り分け先

プロジェクトのリポジトリにあるファイルの変更は、そのリポジトリ（`route_show <name>` の `repo`）に置く。

- **worktree の base:** 登録された clone で fetch したそのリポジトリの `origin/main`。登録された clone 自身では編集しない。worktree のパスは clone の**外**に置く。clone の中に作った worktree は clone の `git status` に出て、一括の `git add` を実行するとそのリポジトリに取り込まれるおそれがある。代わりに、親で ignore されている `.claude/worktrees/` の下に置く。

  ```bash
  # repository-ownership app worktree
  APP_ROOT="$(project_clone <name>)" && [[ -n "$APP_ROOT" ]] \
    && git -C "$APP_ROOT" fetch origin main \
    && git -C "$APP_ROOT" worktree add "$TOOL_ROOT/.claude/worktrees/<name>-<topic>" -b <branch> origin/main
  ```

  プロジェクトの branch をワークスペースの `origin/main` から切らない。ワークスペースの履歴にはプロジェクトのツリーが無い。

- **Issue と PR:** `gh --repo <owner/repo>`（`route_show <name>` の `repo`）。ワークスペースの checkout で `--repo` を付けずに `gh pr` を呼ぶと、ワークスペースの `origin` に対して解決され、警告なしに誤ったリポジトリを操作する。毎回 `--repo` を指定する。

- **検証:** worktree の root で、`route_show <name>` の `verify` を実行する。選び方は `.agents/projects/<name>.md` に従う。`ci_required = false` の CI 免除は、`ci_required = true` の登録先には一切適用されない。

## ワークスペースの振り分け先

ワークスペースのファイルの作業は、`[workspace]` のリポジトリで行う。

- **worktree の base:** 親の `origin/main`。

  ```bash
  git fetch origin main
  git worktree add .claude/worktrees/<name> -b <branch> origin/main
  ```

  親の Issue が統合用の branch を指定している場合は、テストの前にその branch を feature branch に merge し、PR の向き先を `main` ではなくその branch にする。

- **Issue と PR:** `route_of` がワークスペースを返すことを確かめてから、`gh --repo <[workspace] の repo>` を使う。

- **検証:** 親の root で `./scripts/ci/verify-devenv.sh` を実行する。

ワークスペースの変更はパスを明示して stage する。一括の stage をしない。

## 振り分けを誤ったときの症状

| 症状 | 原因 |
|---|---|
| プロジェクトの PR がワークスペースのリポジトリに作られた | ワークスペースの checkout で `--repo <プロジェクトの repo>` を付けずに `gh` を実行した |
| プロジェクトの worktree にプロジェクトのファイルが無い | 登録された clone ではなく、ワークスペースの `origin/main` から branch を切った |
| 登録された clone の `git status` に worktree が出る | worktree を clone の中に作った。`.claude/worktrees/` の下に作り直す |
| CI が必須の登録先の CI を「免除」として省いた | CI の免除は `ci_required = false` の登録先だけが対象である |
| `route_of` が「登録されていない」で止まる | 作業する場所の origin が `projects.toml` に無い。登録するか、正しい checkout に移る |
| `project_clone` が clone ではないと言う | 登録された clone がまだ無いか、別のリポジトリが置かれている。案内の `prepare <name>` を実行する |
