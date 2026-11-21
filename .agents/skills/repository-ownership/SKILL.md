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

# 編集・検証・commit を行う登録先の linked worktree root であることを確認する
assert_working_root() {
    local expected actual repo clone_path checkout git_dir common_dir current_dir
    [[ $# -eq 1 ]] || { printf 'usage: assert_working_root <name-or-repo>\n' >&2; return 1; }
    expected="$(route_show "$1")" || return 1
    actual="$(route_of)" || return 1
    repo="$(jq -er .repo <<<"$expected")" || return 1
    clone_path="$(jq -er .path <<<"$expected")" || return 1
    checkout="$(jq -er .checkout <<<"$actual")" || return 1
    current_dir="$(pwd -P)" || return 1
    git_dir="$(git rev-parse --path-format=absolute --git-dir)" || return 1
    common_dir="$(git rev-parse --path-format=absolute --git-common-dir)" || return 1
    if [[ "$(jq -er .repo <<<"$actual")" != "$repo" || "$checkout" != "$current_dir" \
        || "$checkout" == "$clone_path" || "$git_dir" == "$common_dir" ]]; then
        printf 'repository-ownership: run this in a linked worktree root of %s, not a clone/main checkout or subdirectory\n' "$repo" >&2
        return 1
    fi
}

# base_sha..scanned_sha の commit を Gitleaks で検査する。3 つ目以降の引数は gitleaks git に渡す
scan_commit_range() (
    set -euo pipefail
    base_sha="$1"
    scanned_sha="$2"
    shift 2
    range_dir="$(mktemp -d)" || return 1
    trap 'rm -rf -- "${range_dir:?}"' EXIT
    printf '' > "$range_dir/ignore" || return 1
    # 属性（-diff・binary・textconv）・core.bigFileThreshold・color.diff で、追加した行が git log の出力から消えないようにする
    # マージ commit も各親との差分として検査する。-m は利用者の log.diffMerges に従い、off や combined 系では Gitleaks が差分を検査できない
    log_opts=(--text --no-textconv --no-color --diff-merges=separate "$base_sha..$scanned_sha")
    # Gitleaks は自分の実行した git log が失敗しても stderr に出力しても、検出なしで 0 を返す。同じ git log を先に実行して確かめる
    if ! git log -p -U0 "${log_opts[@]}" > /dev/null 2> "$range_dir/git-stderr" || [[ -s "$range_dir/git-stderr" ]]; then
        cat -- "$range_dir/git-stderr" >&2
        printf 'repository-ownership: git log failed or wrote to stderr, so Gitleaks would not scan every commit; stop before push\n' >&2
        return 1
    fi
    # Gitleaks は --log-opts を半角空白で区切り直す。呼び出し元の IFS で連結の区切りが変わらないようにする（サブシェルなので呼び出し元には残らない）
    IFS=' '
    env -u GITLEAKS_CONFIG -u GITLEAKS_CONFIG_TOML \
        gitleaks git --redact --ignore-gitleaks-allow --gitleaks-ignore-path "$range_dir/ignore" "$@" \
        --log-opts="${log_opts[*]}" . >&2
)

# base の .gitleaks.toml を CI で使う登録先向け。成功時だけ検査済み commit SHA を出す
scan_before_push() (
    set -euo pipefail
    assert_working_root "$@" || return 1
    if [[ -e .gitleaksignore || -L .gitleaksignore ]]; then
        printf 'repository-ownership: Gitleaks also reads .gitleaksignore in the scanned tree, which can drop findings; stop before push\n' >&2
        return 1
    fi
    git fetch --no-tags origin main >&2 || return 1
    # origin/main と同名のローカルの branch・tag は remote-tracking ref より先に解決されるので、完全な名前で指定する
    base_sha="$(git rev-parse --verify refs/remotes/origin/main)" || return 1
    scanned_sha="$(git rev-parse --verify HEAD)" || return 1
    scan_dir="$(mktemp -d)" || return 1
    trap 'rm -rf -- "${scan_dir:?}"' EXIT
    git show "$base_sha:.gitleaks.toml" > "$scan_dir/config.toml" || return 1
    scan_commit_range "$base_sha" "$scanned_sha" --config "$scan_dir/config.toml" || return 1
    printf '%s\n' "$scanned_sha"
)
```

`route_of` か `project_clone` が失敗したら停止する（agent の bash は `set -e` ではないので、worktree のブロックは `&&` でつないで、失敗した時点で止まるようにしている）。代わりの root を推測しない。登録先がプロジェクトなら、作業の前に `route_show` の `rules`（`.agents/projects/<name>.md`）を読む。登録された clone が無い場合は、`project_clone` が示す `python -m tools.workspace prepare <name>` で clone する（Dev Container の作成時にも同じ処理が動く）。別のリポジトリが置かれている場合は、中身を確かめて退かしてから同じ手順を実行する。プロジェクトの checkout がおかしく見えるという理由で、プロジェクトの作業をワークスペースに振り替えてはならない。

## 登録していない origin を見つけたとき

`route_of` が止まった checkout・clone・worktree は **作業対象外** である。見つけたときに報告するのは、パス・origin・止まった理由だけにする。

- 編集・検証・commit・片付けを始めない
- 登録の可否、残骸の扱い、削除の判断を質問しない
- 登録は、そのリポジトリで開発を続けると決めた人が、別の依頼として行う

例外は、`repo-create` スキルが作ったばかりのリポジトリで同スキルの手順（初回 commit の push まで）を行う場合だけで、AGENTS.md と `.agents/skills/repo-create/SKILL.md` に定義する。

登録の判断は、リポジトリの状態で先に決まることが多い。archived である、README が利用終了を宣言している、移行の記録で「操作しない」と決まっている、といった根拠があれば、尋ねるまでもなく「対象外」である。

質問してよいのは、答えがリポジトリの外（利用者の意図・優先順位）にあり、既定を選ぶと取り返しがつかないときだけである。未登録の残骸は「触らない」が安全な既定なので、質問にしない。

## プロジェクトの振り分け先

プロジェクトのリポジトリにあるファイルの変更は、そのリポジトリ（`route_show <name>` の `repo`）に置く。

- **worktree の base:** `issue-to-pr` の run では「3. Herdr と作業場所」に従って `base_info.py worktree` で base の情報の SHA から作り、下のコマンドはそれ以外の手作業で対象リポジトリの `origin/main` から作るときに使う。

  登録された clone 自身では編集しない。worktree のパスは clone の**外**に置く。clone の中に作った worktree は clone の `git status` に出て、一括の `git add` を実行するとそのリポジトリに取り込まれるおそれがある。代わりに、親で ignore されている `.claude/worktrees/` の下に置く。

  ```bash
  # repository-ownership app worktree
  APP_ROOT="$(project_clone <name>)" && [[ -n "$APP_ROOT" ]] \
    && git -C "$APP_ROOT" fetch origin main \
    && git -C "$APP_ROOT" worktree add "$TOOL_ROOT/.claude/worktrees/<name>-<topic>" -b <branch> origin/main
  ```

  プロジェクトの branch をワークスペースの `origin/main` から切らない。ワークスペースの履歴にはプロジェクトのツリーが無い。

- **Issue と PR:** `gh --repo <owner/repo>`（`route_show <name>` の `repo`）。ワークスペースの checkout で `--repo` を付けずに `gh pr` を呼ぶと、ワークスペースの `origin` に対して解決され、警告なしに誤ったリポジトリを操作する。毎回 `--repo` を指定する。

- **編集・検証・commit の前:** worktree の root で `assert_working_root <name>` を実行する。登録先・origin・物理 cwd が一致する linked worktree だけを受け付ける。登録された clone、親 main、subdirectory、別のプロジェクトでは止まる。

- **公開前の秘密検査:** プロジェクトの規則が base の `.gitleaks.toml` を使う CI を指定する場合、commit 後・push 前に `scan_before_push <name>` を実行する。この検査は公開の前の関門である。push の後に公開 CI が検出しても、push で公開した秘密情報は取り消せない。導入済みの approved pin の Gitleaks を使い、CI と同じ base 設定で未 push commit を検査する。マージ commit で入った内容（競合の解消や、マージのときに足した変更）も検査する。作業ツリーや環境変数の設定、inline allow コメントで検査を緩めず、`.gitleaksignore` があれば止まる。base 設定が無い登録先はこの関数を流用せず、その規則の検査手順（`scan_commit_range` を使う）に従う。検出・設定取得・scanner の失敗を成功扱いしない。

  検査する差分は `scan_commit_range` が作る。git の属性（`-diff`・`binary`・textconv）や `core.bigFileThreshold`・`color.diff` の設定で差分を省かず、バイナリ扱いのファイルも文字として検査するので、公開 CI が検査しないものを検出して止まることがある。git log が失敗するか stderr に何か出力したら止まる（Gitleaks はどちらの場合も検出なしで 0 を返す）。`GIT_TRACE` などの診断の出力や設定の警告でも止まるので、外すか直してからやり直す。commit メッセージだけにある秘密情報は検査しない（公開 CI も同じ）。手順を省く、ローカルの git や Gitleaks を差し替える、といった意図的な回避は防がない。

  ```bash
  # repository-ownership scanned push
  SCANNED_SHA="$(scan_before_push <name>)" && [[ -n "$SCANNED_SHA" ]] \
    && git push -u origin "${SCANNED_SHA}:refs/heads/<branch>"
  ```

  検査した commit SHA をそのまま push し、検査後に変わった HEAD を push しない。branch は自分が作った新しい feature branch を指定する。検査のログは stderr、SHA は stdout に出る。関数の定義と `TOOL_ROOT` は同じ Bash 呼び出しで設定し直す。

- **検証:** worktree の root で、`route_show <name>` の `verify` を実行する。選び方は `.agents/projects/<name>.md` に従う。`ci_required = false` の CI 免除は、`ci_required = true` の登録先には一切適用されない。

## ワークスペースの振り分け先

ワークスペースのファイルの作業は、`[workspace]` のリポジトリで行う。

- **worktree の base:** `issue-to-pr` の run では「3. Herdr と作業場所」に従って `base_info.py worktree` で base の情報の SHA から作り、下のコマンドはそれ以外の手作業で親の `origin/main` から作るときに使う。

  ```bash
  git fetch origin main
  git worktree add .claude/worktrees/<name> -b <branch> origin/main
  ```

  親の Issue・`--base` が統合用の branch を指定している場合は、issue-to-pr の base の情報（その branch の SHA）から worktree を作り、PR の向き先をその branch にする。`origin/main` から作って merge しない（`main` にしか無い commit が PR に入るため）。

- **Issue と PR:** `route_of` がワークスペースを返すことを確かめてから、`gh --repo <[workspace] の repo>` を使う。

- **編集・検証・commit の前:** ワークスペースの feature worktree root で `assert_working_root <workspace-name>` を実行する。名前は `[workspace].repo` のリポジトリ名部分である。親 main checkout 自身では編集しない。

- **検証:** ワークスペースの feature worktree root で `./scripts/ci/verify-devenv.sh` を実行する。

ワークスペースの変更はパスを明示して stage する。一括の stage をしない。

## 振り分けを誤ったときの症状

| 症状 | 原因 |
|---|---|
| プロジェクトの PR がワークスペースのリポジトリに作られた | ワークスペースの checkout で `--repo <プロジェクトの repo>` を付けずに `gh` を実行した |
| プロジェクトの worktree にプロジェクトのファイルが無い | 登録された clone ではなく、ワークスペースの `origin/main` から branch を切った |
| 登録された clone の `git status` に worktree が出る | worktree を clone の中に作った。`.claude/worktrees/` の下に作り直す |
| CI が必須の登録先の CI を「免除」として省いた | CI の免除は `ci_required = false` の登録先だけが対象である |
| `route_of` が「登録されていない」で止まる | 作業する場所の origin が `projects.toml` に無い。作業対象外としてパスと origin を報告する（[登録していない origin を見つけたとき](#登録していない-origin-を見つけたとき)）。登録の可否は尋ねない |
| `project_clone` が clone ではないと言う | 登録された clone がまだ無いか、別のリポジトリが置かれている。案内の `prepare <name>` を実行する |
