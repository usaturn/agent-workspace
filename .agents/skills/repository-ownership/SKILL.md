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

workspace_ops() (
    cd -P -- "$TOOL_ROOT" &&
        uv run --project "$TOOL_ROOT/tools/devenv" --locked python "$TOOL_ROOT/.agents/scripts/workspace_ops.py" "$@"
)

# 作業する場所（既定は現在のディレクトリ）の登録先を JSON で出す
route_of() (
    CDPATH= cd -P -- "${1:-.}" &&
        workspace_ops route --registry "$TOOL_ROOT/projects.toml" which "$PWD"
)

route_show() {
    workspace_ops route --registry "$TOOL_ROOT/projects.toml" show "$1"
}

# プロジェクトの登録された clone を確かめ、その絶対パスを出す。clone が無い・別のリポジトリなら止まる
project_clone() {
    # zsh では path・status が特別な変数なので、これらの名前を変数に使わない
    local route clone_path repo actual
    route="$(route_show "$1")" || return 1
    # コマンド置換がパス末尾の改行を削らないよう、目印を付けて取り出す
    clone_path="$(jq -ej '.path + "."' <<<"$route")" || return 1
    clone_path="${clone_path%.}"
    repo="$(jq -er .repo <<<"$route")" || return 1
    # route_of の標準エラーは標準出力の JSON と混ぜず、そのまま見せる
    if ! actual="$(route_of "$clone_path")" \
        || ! jq -e --arg repo "$repo" --arg clone "$clone_path" \
            '.repo == $repo and .checkout == $clone' <<<"$actual" > /dev/null; then
        printf 'repository-ownership: %s is not a clone of %s; clone it with: (cd %s && uv run --project tools/devenv --locked python -m tools.workspace prepare %s)\n' \
            "$clone_path" "$repo" "$TOOL_ROOT" "$1" >&2
        printf 'repository-ownership: if something else is at %s, check it and move it away first\n' "$clone_path" >&2
        return 1
    fi
    # コマンド置換でもディレクトリ名の末尾の改行が残るよう、この場合だけ / を添える
    if [[ "$clone_path" == *$'\n' ]]; then
        clone_path+=/
    fi
    printf '%s\n' "$clone_path"
}

# 編集・検証・commit を行う登録先の linked worktree root であることを確認する
assert_working_root() (
    [[ $# -eq 1 ]] || return 1
    cd -P -- . && workspace_ops assert-working-root --cwd "$PWD" --name "$1"
)

# 呼び出し元の物理パスを --cwd に渡し、検査コマンドは TOOL_ROOT で起動する
secret_scan_worktree() (
    local mode="$1" target
    shift
    cd -P -- . || return 1
    target="$PWD"
    cd -P -- "$TOOL_ROOT" &&
        uv run --project "$TOOL_ROOT/tools/devenv" --locked python "$TOOL_ROOT/.agents/scripts/secret_scan.py" \
            "$mode" --cwd "$target" "$@"
)

scan_commit_range() {
    [[ $# -ge 2 ]] || return 1
    local base_sha="$1" scanned_sha="$2"
    shift 2
    secret_scan_worktree scan-range "$base_sha" "$scanned_sha" -- "$@"
}

scan_base_sha() {
    [[ $# -eq 2 ]] || return 1
    secret_scan_worktree scan-base --remote "$1" --branch "$2"
}

scan_before_push() {
    [[ $# -eq 1 || $# -eq 3 ]] || return 1
    secret_scan_worktree commit-scan --name "$1" --remote "${2-origin}" --branch "${3-main}" --policy base-config
}
```

次の各コマンドは物理パスの `TOOL_ROOT` で実行し、対象を絶対パスで渡す。`WORKTREE` は登録先 `NAME` の linked worktree のルート、`BODY` は `SCRATCH` 配下の本文ファイルを指す。commit の検査が成功したら、標準出力の SHA をpush 前に確定した `VERIFIED_SHA` と照合して公開に使う。

```bash
uv run --project "$TOOL_ROOT/tools/devenv" --locked python "$TOOL_ROOT/.agents/scripts/workspace_ops.py" \
    route --registry "$TOOL_ROOT/projects.toml" which "$WORKTREE"
```

```bash
uv run --project "$TOOL_ROOT/tools/devenv" --locked python "$TOOL_ROOT/.agents/scripts/secret_scan.py" \
    commit-scan --cwd "$WORKTREE" --name "$NAME" --remote origin --branch main --policy base-config
```

```bash
uv run --project "$TOOL_ROOT/tools/devenv" --locked python "$TOOL_ROOT/.agents/scripts/secret_scan.py" \
    body-scan --body "$BODY" --cwd "$SCRATCH"
```

`route_of` か `project_clone` が失敗したら停止する（agent の bash は `set -e` ではないので、worktree のブロックは `&&` でつないで、失敗した時点で止まるようにしている）。代わりの root を推測しない。登録先がプロジェクトなら、作業の前に `route_show` の `rules`（`.agents/projects/<name>.md`）を読む。登録された clone が無い場合は、`project_clone` が示す `python -m tools.workspace prepare <name>` で clone する（Dev Container の作成時にも同じ処理が動く）。別のリポジトリが置かれている場合は、中身を確かめて退かしてから同じ手順を実行する。プロジェクトの checkout がおかしく見えるという理由で、プロジェクトの作業をワークスペースに振り替えてはならない。

## 登録していない origin を見つけたとき

`route_of` が止まった checkout・clone・worktree は **作業対象外** である。見つけたときに報告するのは、パス・origin・止まった理由だけにする。

- 編集・検証・commit・片付けを始めない
- 登録の可否、残骸の扱い、削除の判断を質問しない
- 登録は、そのリポジトリで開発を続けると決めた人が、別の依頼として行う

例外は [repo-create](../repo-create/SKILL.md) で今回 `usaturn` 配下に新規作成する場合だけ。登録前にそのリポジトリ内で行えるのは同スキルの初回 commit の push まで。成功したら「作成のみ」「登録は後で」の指定がない限り、同じ依頼でワークスペース側の [repo-register](../repo-register/SKILL.md) に作成記録を引き継ぎ、登録後の確認まで進める。未登録の checkout を見つけただけでは登録を始めない。

登録の判断は、リポジトリの状態で先に決まることが多い。archived である、README が利用終了を宣言している、移行の記録で「操作しない」と決まっている、といった根拠があれば、尋ねるまでもなく「対象外」である。

質問してよいのは、答えがリポジトリの外（利用者の意図・優先順位）にあり、既定を選ぶと取り返しがつかないときだけである。未登録の残骸は「触らない」が安全な既定なので、質問にしない。

## プロジェクトの振り分け先

プロジェクトのリポジトリにあるファイルの変更は、そのリポジトリ（`route_show <name>` の `repo`）に置く。

- **worktree の base:** `issue-to-pr` の run では「3. Herdr と作業場所」に従って `base_info.py worktree` で base の情報の SHA から作り、下のコマンドはそれ以外の手作業で対象リポジトリの `origin/main` から作るときに使う。プロジェクト規則が別の既定 branch を指定するときは、手作業の fetch と worktree 作成でもその branch を使い、issue-to-pr では `--base` で指定する。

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

- **公開前の秘密検査:** プロジェクトの規則が base の `.gitleaks.toml` を使う CI を指定する場合、commit 後・push 前に `scan_before_push <name> <base-remote> <base-branch>` を実行する。`issue-to-pr` の run では `$RECORD_SESSION/base.json` の `remote`・`branch`、既存の PR に push する場合はその PR の base（`baseRefName`）とそれを持つ remote、それ以外は PR の向き先にする branch とそれを持つ remote を指定する。`origin` の `main` は両方の引数を省いてよい。

  push の後に公開 CI が検出しても、push で公開した秘密情報は取り消せない。導入済みの Gitleaks を使い、CI と同じ base の設定（base の commit の `.gitleaks.toml`）で、base の commit から HEAD までの commit を検査する。remote や branch が無い、fetch が失敗する、出力から SHA を確定できないなどの理由で base を解決できない場合や、設定を取得できない場合は止まる。マージ commit で入った内容（競合の解消や、マージのときに足した変更）も検査する。作業ツリーや環境変数の設定、inline allow コメントで検査を緩めず、`.gitleaksignore` があれば止まる。base の設定が無い登録先はこの関数を流用せず、その規則の検査手順（`scan_commit_range` を使う）に従う。検出や scanner の失敗を成功扱いしない。

  検査する差分は `scan_commit_range` が作る。git の属性（`-diff`・`binary`・textconv）や `core.bigFileThreshold`・`color.diff` の設定で差分を省かず、バイナリ扱いのファイルも文字として検査するので、公開 CI が検査しないものを検出して止まることがある。git log が失敗するか stderr に何か出力したら止まる（Gitleaks はどちらの場合も検出なしで 0 を返す）。`GIT_TRACE` などの診断の出力や設定の警告でも止まるので、外すか直してからやり直す。commit メッセージだけにある秘密情報は検査しない（公開 CI も同じ）。手順を省く、ローカルの git や Gitleaks を差し替える、といった意図的な回避は防がない。

  base の SHA は同じ fetch の出力から取り、追跡 ref（`refs/remotes/`）の更新も読み取りもしないため、古い追跡 ref と名前がぶつかる branch でも検査でき、検査後も `refs/remotes/origin/main` は更新されない。

  下の例を実行する Bash 呼び出しで、関数を定義し、`TOOL_ROOT` と `VERIFIED_SHA` を設定する。`VERIFIED_SHA` は AGENTS.md の「PR の検証」で確定した完全な SHA を渡す。必須チェックだけの登録でも、照合済みの clean HEAD を記録し、秘密検査が返す SHA と照合する。

  ```bash
  # repository-ownership scanned push
  SCANNED_SHA="$(scan_before_push <name> <base-remote> <base-branch>)" \
    && [[ -n "$SCANNED_SHA" && "$SCANNED_SHA" == "${VERIFIED_SHA:?}" ]] \
    && uv run --project "$TOOL_ROOT/tools/devenv" --locked python "$TOOL_ROOT/.agents/scripts/push_verified_sha.py" \
      --checkout "$PWD" --sha "$SCANNED_SHA" --branch "<branch>"
  ```

  検査した commit SHA と `VERIFIED_SHA` の一致を確かめ、検査した SHA を push に渡す。`<base-remote>`・`<base-branch>` には上の手順で決めた値を入れ、`<branch>` には自分が作った新しい feature branch を指定する。検査のログは stderr、SHA は stdout に出る。

- **検証:** `route_show <name>` の登録と AGENTS.md の「PR の検証」に従う。必要なローカル工程は対象 worktree の root で行い、`verify` のプロファイルは `.agents/projects/<name>.md` で選ぶ。

## 上流を宣言した登録先

- `origin` は登録先の fork、`upstream` は `prepare` が用意する上流の remote。既定の base は fork の `main` で、上流宛ての PR は `issue-to-pr` の `--base upstream:<branch>` を指定した run だけが作る。
- Issue・PR の操作は引き続き `--repo <登録先の repo>` を使い、宣言した上流には Issue を作らない。上流へ `--repo <上流>` で書き込む例外は、`issue-to-pr` が `run_record.py pr-create` で上流宛ての PR を作るときだけ。
- push は `origin` にだけ行い、fork の `main` を上流に合わせるために force push しない。
- 上流宛ての PR の公開前の秘密検査は `scan_before_push <name> upstream <branch>` で行う。上流の base に `.gitleaks.toml` が無ければ、プロジェクトの規則の手順に従って `scan_commit_range` を使う。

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

- **検証:** 本体も `route_show <workspace-name>` の登録を読み、AGENTS.md の「PR の検証」で工程を選ぶ。ローカル工程の実行場所は本体の feature worktree の root とする。全件の再現には `[workspace].verify` を使う。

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
