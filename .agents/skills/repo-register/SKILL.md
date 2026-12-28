---
name: repo-register
description: "repo-create が作ったリポジトリを、作成に続けて、または後日の依頼でワークスペースに登録するときに使う。登録の PR の作成、条件を満たすときのマージ、main worktree の更新、prepare、登録後の確認まで進める。登録済みの新しい公開リポジトリで CI の採用を依頼された場合の手順も扱う。"
---

# 新しいリポジトリを登録する

## 使う場面・使わない場面

[repo-create](../repo-create/SKILL.md) から同じ依頼で引き継ぐ場合も、作成だけ済ませて後日登録する場合も、以下の手順を使う。今回の登録後には `prepare <登録名>` で clone する。Dev Container 作成時の一括準備からは除外する（`auto_prepare = false`）。登録 helper によるマージは新規登録の PR に限る。登録後に公開リポジトリの CI 採用を依頼された場合は「登録後に公開リポジトリの CI を必須にする」に従う。

## 入力をそろえる

1. 依頼されたリポジトリ名を確認する。依頼から対象を 1 つに絞れない場合は、AskUserQuestion で利用者に尋ね、回答を待つ。`usaturn/name` なら名前の部分を `REPO_NAME` に入れる。ほかの owner は `usaturn` に読み替えない。ワークスペースの checkout の root で main worktree のパスを取得する。取得に失敗したら止まる。

   ```bash
   PARENT="$(uv run --no-project python .agents/scripts/agent_tmp.py root)"
   ```

2. `$PARENT/tmp/agents/repo-create.*/state.json` の `inputs.name` を、大文字・小文字を区別せずに照合する。次の出力は一致した記録のパスと `completed_at`。読めない、壊れている、または symlink の記録があれば、そのパスを報告し、それまでの照合結果は使わずに止まる。

   ```bash
   (
     shopt -s nullglob
     for f in "$PARENT/tmp/agents"/repo-create.*/state.json; do
       if [ -L "$f" ] || [ ! -f "$f" ] || ! row="$(jq -ers --arg f "$f" --arg name "$REPO_NAME" '
         select(length == 1) | .[0]
         | select((.inputs.name | type) == "string" and .inputs.name != "")
         | select(.completed_at == null or ((.completed_at | type) == "string" and .completed_at != ""))
         | if (.inputs.name | ascii_downcase) == ($name | ascii_downcase)
           then [$f, (.completed_at // "")] | @tsv else "" end
       ' "$f")"; then
         printf '進行の記録を確認できません: %s\n' "$f" >&2
         exit 1
       fi
       if [ -n "$row" ]; then printf '%s\n' "$row"; fi
     done
   )
   ```

3. 一致が 0 件なら、`repo-create` の完了記録が無いことを伝えて止まる。2 件以上なら、完了・未完了を問わず、該当する `state.json` の完全パスをすべて報告して止まる。1 件なら `completed_at`・`pushed`・`actions_disabled` が揃っているときだけ、そのファイルのあるディレクトリを `WORK_DIR` にする。未完了ならパスを報告し、先に `repo-create` を完了するよう案内する。このスキルで作業領域を作り直したり、`state.json` を編集したりしない。
4. 作成から引き継いだ場合は、見つけた記録の `inputs.owner` と `inputs.name`、`WORK_DIR`、`state.json` の完全パスが、それぞれ引き継いだ `repo`、`work_dir`、`state` と一致することを確かめる。一致しなければ別の記録で続けず、相違点を報告して止まる。
5. 利用者が登録名を明示した場合は、その名前が `[a-z0-9][a-z0-9-]*` に合うことを確認し、`--project-name` で渡す。登録名が未指定なら、`inputs.name` が同じ形式に合う場合に限り、そのまま使う。**使う名前が形式に合わなければ、形式に合う登録名を AskUserQuestion で利用者に尋ね、有効な回答を得るまで helper を実行しない。大文字を小文字に変えたり、`.`・`_` を置き換えたりして別名を作らない。** 回答で得た名前は `--project-name` で渡す。
6. **`--release` は、利用者がこのリポジトリを `version-export` でリリースすると明示したときだけ付ける。** 明示がなければ付けず、既定の `false` を使う。この指定はタグの push や GitHub Release の作成を許すため、種類や Resonite 内へのワールド・アイテムの保存を根拠に付けない。

`WORK_DIR` に `register.json` があれば、5・6 の入力を選び直さず、前回の `next` または記録に対応する同じ入力で再開する。別名やリリースの指定を変更して再開しない。

## 登録の PR は同時に 1 件ずつ

別の登録の PR と並行して始めない。helper は登録の commit を作る前に、ワークスペースで別の `feat/repo-register-` branch の PR が open なら、その URL を `reason` に出して止まる。先の PR のマージまたは close を待つ。この確認はロックではない。

## 実行する

操作は helper に任せる。エージェントが `projects.toml` を手で編集したり、代わりに `git push` や `gh pr merge` を実行したりしない。未登録のリポジトリでは編集や検証を始めず、マージ前に feature worktree の一覧を `--registry` で渡して `prepare` しない。

```bash
uv run --project "$PARENT/tools/devenv" --locked python \
  "$PARENT/.agents/skills/repo-register/scripts/register_repo.py" \
  --work-dir "$WORK_DIR"
```

「入力をそろえる」で確認した条件に従って、末尾に `--project-name "$NAME"` や `--release` を追加する。`monitoring-long-tasks` に従って公開 CI の待機を含む helper の終了を確認する。ローカル工程を実行した場合は `register-local-verify-<SHA の先頭 12 桁>.log` が作業領域に残る。

helper は記録のリポジトリと GitHub の ID を照合し、Actions が無効であることを確認する。最新の `origin/main` から `.claude/worktrees/repo-register-<name>` に `feat/repo-register-<name>` を作る。`projects.toml` の末尾に `repo = "usaturn/<repo-name>"`、`verify`（`state.json` の `inputs.verify`）、`ci_required = false`、`auto_prepare = false` を持つ 1 節を足す。`release` は `--release` のときだけ `true` を書き、`path`・`setup`・`upstream` は書かない。規則ファイルと合わせて 1 commit にする。

登録用 worktree の作成後、stage・commit・検証の前に helper が作業場所を照合する。手で確認し直す場合も、登録用ではなく main worktree の一覧を使う。`NAME` は登録名とする。

```bash
(
  set -euo pipefail
  cd -- "$PARENT/.claude/worktrees/repo-register-$NAME"
  worktree_root="$(pwd -P)"
  route="$(cd -- "$PARENT" && uv run --project tools/devenv --locked python -m tools.workspace \
    --registry "$PARENT/projects.toml" which "$worktree_root")"
  workspace_repo="$(uv run --project "$PARENT/tools/devenv" --locked python -c \
    'import sys, tomllib; print(tomllib.loads(open(sys.argv[1], encoding="utf-8").read())["workspace"]["repo"])' \
    "$PARENT/projects.toml")"
  jq -e --arg repo "$workspace_repo" --arg root "$worktree_root" \
    '.kind == "workspace" and .repo == $repo and .checkout == $root' <<<"$route"
  git_dir="$(git rev-parse --path-format=absolute --git-dir)"
  common_dir="$(git rev-parse --path-format=absolute --git-common-dir)"
  head_ref="$(git symbolic-ref HEAD)"
  [[ "$git_dir" != "$common_dir" && "$common_dir" == "$PARENT/.git" && \
    "$head_ref" == "refs/heads/feat/repo-register-$NAME" ]]
)
```

初回の push の前に、追記する節と規則ファイルだけを Gitleaks の既定の規則で検査する。秘密情報の検出や検査の失敗があれば push しない。検査を通っても、リモートの同名 branch が記録にない SHA を指す場合は push しない。取り込み先の `projects.toml` の `[workspace].local_verify` があれば、登録用 worktree の clean HEAD で実行し、SHA・argv・終了コード・ログを記録する。失敗したら `stage=verify` とログを返し、初回の push と PR 作成は行わない。指定がなければ同じ clean HEAD を push する。`pr_format.py` の `render` と `check` を通した PR 本文には、ローカル工程の実施状況と、公開後に確認する CI の必須名を載せる。

## 終了コードに応じて対応する

| 終了コード | 出力と対応 |
|---|---|
| `0` | 標準出力に JSON。`status: "completed"`、`repo`、`name`、`pr_url`、`merged`（`main` に入った登録の SHA）、`main_head`（更新後の main worktree の HEAD）、`clone`、`checks`、`verify_command`、`verify_cwd`、`registration_worktree`、`state`（`register.json` の完全パス）、`warnings`。最終報告へ進む。 |
| `1` | 標準出力に JSON。`status: "failed"`、`stage`、`reason`、`state`（記録の予定先を含む）、`work_dir`、`next`。PR の URL が分かる場合は `pr_url`、警告があれば `warnings` も出る。理由を確認して下の停止・再試行の条件に従う。 |
| `2` | 入力の拒否。標準出力の JSON（`status: "rejected"`、`reason`）、または引数が不足・不正な場合は標準エラーの usage を確認する。下記の初回保存前の登録名・clone 先の競合を除き、理由を報告して止まる。 |

初回は `register.json` を保存する前に、取得した `origin/main` の一覧と親の main worktree の `projects/<登録名>` を確認する。同じリポジトリが登録済みなら別名で登録しない。clone 先が未作成または空のディレクトリなら使用できる。対象リポジトリの checkout も未コミットの変更がなければ再利用できる。

登録名の重複や clone 先の競合で拒否され、まだ `register.json` がない場合だけ、同じ依頼で未使用の別名を AskUserQuestion で尋ねる。別の登録が同じパスを使っている場合や、clone 先に別のリポジトリ、未コミットの変更、ファイル、symlink などがある場合もこれに含む。回答を「入力をそろえる」の 5 で確認し、同じ `--work-dir` で `--project-name` を指定して登録をやり直す。回答がなければ記録と再開方法を伝えて止まる。

`projects` 自体がファイルや symlink の場合や、checkout を確認できず `prepare-branch` で失敗した場合は、別名を尋ねず原因を報告する。原因の解消後に同じ入力で再開する。

`1` でマージの条件を満たさず止まったときは、理由と PR の URL を報告して止まる。検証の失敗、差分の不一致、競合、取り込みの上限、秘密情報の検出、操作先や認証の不一致を再試行で通そうとしない。その場で再試行してよいのは、通信のタイムアウトなど、同じ入力で通りうる一時的な失敗に限る。`next` のコマンドを使い、同じ `--work-dir` と同じ入力で 1 回だけやり直す。再び失敗したら報告して止まる。利用者が原因を解消した後に再開する場合も `next` を使い、記録や履歴を手で書き換えない。

## マージの条件

取り込み先とは、登録用 branch の head が含むワークスペースの `main` の commit（初回は登録の commit の親）を指す。次をすべて満たす場合だけマージする。

1. 登録の head・push した SHA・GitHub の PR の最新 HEAD が一致し、その SHA で取り込み先の `[workspace].required_checks` の全項目が成功している。helper は同じ PR の応答にある `headRefOid` と `statusCheckRollup` を使う。必須名の未観測・実行中は 15 秒間隔で最大 10 分待つ。`SKIPPED`・`NEUTRAL`・失敗・別 HEAD・待機上限では `stage=verify` で止まり、理由と PR の URL を返す。チェックの成功を確認できたら、同じ入力で `next` を実行して再開する。
2. 記録した番号の PR が open・未マージで、draft ではない。base はワークスペースの `main`、head は同じリポジトリの `feat/repo-register-<name>`。fork からの PR は対象外。
3. GitHub 上の変更ファイルは `projects.toml`（`modified`）と `.agents/projects/<name>.md`（`added`）の 2 件だけ。
4. ローカルで取り込み先が head の祖先で、`git rev-list <取り込み先>..<head>` の結果は、記録した登録・取り込みの commit のうち取り込み先の履歴にまだ含まれないものと一致する。ローカルの差分も同じ 2 件だけ。`projects.toml` に削除行がなく、TOML の値の差分が期待した新規登録の 1 節だけであることを確かめる。`schema_version`、`[workspace]`、既存の `[projects.*]` は変えない。
5. ref 更新の直前に `git ls-remote` で読み取ったワークスペースの `main` の先端が、記録した取り込み先と同じ。
6. `prepare` と同じ認証で、新しいリポジトリの `refs/heads/main` が `repo-create` の `pushed` と一致することを `git ls-remote` で確かめる。`gh` の認証だけを使う設定を対象のプロセスに渡し、グローバルの Git 設定は変更しない。ここでは clone しない。

`main` が進んでいたら、登録用 worktree に `git merge --no-ff --no-edit refs/remotes/origin/main` で取り込み、新しい head で指定の `local_verify` を通してから force なしで push する。公開 CI はこの新しい SHA で再確認する。競合したら `git merge --abort` で戻して止まる。取り込みと fast-forward の再試行には、1 回の実行で共通の上限（2 回）がある。取り込んだ後も秘密検査済みの追加内容が変わっていないことを確認する。

マージは、検証済み head への fast-forward だけで行う。helper が `PATCH repos/<AW>/git/refs/heads/main` に検証済み SHA と `force: false` を渡す。GitHub が fast-forward にならない更新を拒否するので、検証していない tree を `main` に入れない。応答を確認できなければ `main` の先端を読み直す。PR が `merged` になったことを短い間隔で確認し、反映を確認できなければ PR の URL・状態・`main` の先端を報告して止まる。

マージ済みの PR は、記録した head と PR の base・head、GitHub とローカルの差分、リモートの `main` への包含を確認する。`merged` を初めて記録するときは、記録した `base` の必須チェックの成功を同じ PR と SHA で読み直す。必須名の導入前の `base` に限り、既にマージされている PR に同じ SHA の旧ローカル検証の成功記録があれば、過去のマージを記録できる。証拠が足りなければ PR の URL と理由を報告して止まる。

## 登録後の確認の手順

マージを確認してから、helper は main worktree を `origin/main` へ更新する。更新が必要な場合は fetch し、マージ済み SHA が含まれることを確認してから `git checkout --no-recurse-submodules --detach refs/remotes/origin/main` を force なしで行う。更新後（再開時に記録済みの HEAD を再利用する場合を含む）も、マージ済み SHA が含まれ、一覧と規則ファイルに未コミットの変更がないことを確かめる。その root で `--registry "$PARENT/projects.toml"` を明示して `prepare <name>` を実行し、結果が `cloned` または `present` であることを確かめる。

以下は `prepare` の後に手で確かめ直す手順。main worktree の root で、`NAME`（登録名）、`REPO`（`usaturn/<repo-name>`）、`VERIFY`（`inputs.verify` の文字列そのまま）、`RELEASE`（`true` または `false`）を設定する。各確認が失敗したら次に進まない。非公開リポジトリを手動で fetch するための認証は、登録したプロジェクトの規則ファイルに従う。

```bash
cd -- "$PARENT"
CLONE="$PARENT/projects/$NAME"
workspace_cli() {
  uv run --project tools/devenv --locked python -m tools.workspace --registry "$PARENT/projects.toml" "$@"
}
```

1. `show` が期待したプロジェクトと規則ファイルを指すことを確かめる。

   ```bash
   test -f "$PARENT/.agents/projects/$NAME.md" && \
     workspace_cli show "$NAME" | jq -e --arg name "$NAME" --arg repo "$REPO" --arg verify "$VERIFY" \
       --arg clone "$CLONE" --arg rules "$PARENT/.agents/projects/$NAME.md" --argjson release "$RELEASE" '
       .kind == "project" and .name == $name and .repo == $repo and .path == $clone and .verify == $verify
       and .ci_required == false and .release == $release and .auto_prepare == false and .cloned == true
       and .rules == $rules
     '
   ```

2. `which` が clone の登録先と checkout を正しく返すことを確かめる。

   ```bash
   workspace_cli which "$CLONE" | jq -e --arg repo "$REPO" --arg checkout "$CLONE" '
     (.repo | ascii_downcase) == ($repo | ascii_downcase) and .checkout == $checkout
   '
   ```

3. `resolve_target` に main worktree の一覧と、各 Issue 参照の起点となる cwd を渡す。Issue 番号は `1` を使うが、Issue を取得する `gh issue view` は呼ばない。

   ```bash
   resolve_targets() {
     uv run --project tools/devenv --locked python - "$PARENT/projects.toml" "$REPO" "$@" <<'PY'
   import sys
   from pathlib import Path

   from tools.workspace import load_registry

   registry_path, expected_repo, cwd, *arguments = sys.argv[1:]
   resolver_dir = Path(registry_path).parent / ".agents/skills/issue-to-pr/scripts"
   sys.path.insert(0, str(resolver_dir))
   from resolve_issue import resolve_target

   registry = load_registry(Path(registry_path))
   for argument in arguments:
       entry, number = resolve_target(argument, registry, Path(cwd))
       if entry.repo.casefold() != expected_repo.casefold() or number != 1:
           raise SystemExit(f"Issue の参照が予定と一致しません: {argument} ({cwd})")
       print(f"{argument} ({cwd}): {entry.repo}#{number}")
   PY
   }
   resolve_targets "$PARENT" "$NAME#1" "$REPO#1" "https://github.com/$REPO/issues/1" && \
     resolve_targets "$CLONE" '#1'
   ```

4. clone の `origin/main` から確認用の detached worktree を作る。`which` と `#1` が同じ登録先を指し、`verify` が期待した値であることを確かめる。`verify` が `./` で始まる場合は先頭の語が worktree 内の実行可能ファイルであることまで確かめるが、コマンドそのものは実行しない。確認用 worktree だけを force なしで外し、外せなければそのパスを報告する。

   ```bash
   (
     set -euo pipefail
     git -C "$CLONE" fetch --no-tags origin main
     mkdir -p -- "$PARENT/.claude/worktrees"
     CHECK_TREE="$(mktemp -d "$PARENT/.claude/worktrees/$NAME-register-check-XXXXXX")"
     trap 'git -C "$CLONE" worktree remove "$CHECK_TREE" || printf "確認用 worktree を外せませんでした: %s\n" "$CHECK_TREE" >&2' EXIT
     git -C "$CLONE" worktree add --detach "$CHECK_TREE" refs/remotes/origin/main
     workspace_cli which "$CHECK_TREE" | jq -e --arg repo "$REPO" --arg checkout "$CHECK_TREE" --arg verify "$VERIFY" '
       (.repo | ascii_downcase) == ($repo | ascii_downcase) and .checkout == $checkout and .verify == $verify
     '
     resolve_targets "$CHECK_TREE" '#1'
     uv run --project tools/devenv --locked python - "$CHECK_TREE" "$VERIFY" <<'PY'
   import os
   import shlex
   import sys
   from pathlib import Path

   worktree, verify = Path(sys.argv[1]).resolve(), sys.argv[2]
   if verify.startswith("./"):
       executable = (worktree / shlex.split(verify)[0]).resolve()
       if not executable.is_relative_to(worktree) or not executable.is_file() or not os.access(executable, os.X_OK):
           raise SystemExit("verify の先頭のファイルが確認用 worktree 内にないか、実行できません")
   PY
   )
   ```

helper の結果で同じ確認を読むには `checks` を見る。各項目は `cwd` と `registry` を持つ。`show`、`which_clone`、`which_worktree` には `result`、`issue_name`、`issue_repo`、`issue_url`、`issue_clone`、`issue_worktree` には `argument`・`repo`・`number` がある。`verify` には `command` と `executed: false` が残る。新しいリポジトリの検証は、後続作業でその clone の `origin/main` から作った `verify_cwd` の形の worktree で行う。

## 登録後に公開リポジトリの CI を必須にする

登録が完了した公開リポジトリで CI の採用を依頼されたときに行う。登録先の `owner/repo` と GitHub の公開範囲を照合する。非公開リポジトリは `ci_required = false` のまま、登録されたローカル検証を続ける。

1. **対象リポジトリで workflow を追加する PR を作る。** 実 PR の `pull_request` イベントで必要な検査が走るようにする。この時点ではワークスペースの必須チェック名は設定しない。
2. **対象リポジトリの Actions を有効にする。** `gh api "repos/$REPO/actions/permissions"` の結果を記録する。無効であれば同じ endpoint に `gh api --method PUT "repos/$REPO/actions/permissions" -F enabled=true` を実行し、同じ GET で有効化後の状態を記録する。
3. **実際の PR でチェックの成功を確認する。** 既に開いていた workflow PR にチェックが現れなければ、対象の PR を再度開くなど、workflow の対象となるイベントを有効化後に発生させる。`gh pr view "$PR_URL" --json headRefOid,statusCheckRollup` で最新 HEAD と必須にする全チェックの成功を照合し、PR の URL・SHA・チェック名を控える。workflow は対象リポジトリの通常の PR 手順で取り込む。
4. **ワークスペースで登録変更の PR を作る。** 対象の `projects.toml` の節を `ci_required = true` にし、実際に成功した名前を `required_checks` に設定する。`.agents/projects/<name>.md` に公開 CI で確認する項目と必要なローカル工程を記載し、手順 3 の結果を PR に添える。この PR はワークスペースの通常の検証・レビュー・マージ手順に従う。

## 規則ファイルの雛形と種類ごとの差し替え

`.agents/skills/repo-create/profiles/<kind>/rules.md`、その `base` の profile の `rules.md`、`.agents/skills/repo-register/templates/rules.md` の順で、最初の通常ファイル（symlink を除く）を使う。選んだ profile のディレクトリ自体が symlink なら止まる。`base` が空なら継承元は探さない。種類ごとの雛形はその profile の担当が用意し、このスキルでは profile を編集しない。

差し込める値は `{{name}}`（登録名）、`{{repo}}`、`{{kind}}`、`{{verify}}`、`{{visibility}}`、`{{release}}`（`true` / `false`）、`{{html_url}}`。未知の `{{...}}` があれば止まる。生成したファイルが `issue_format.py` の `load_rules` で読めることを、登録用 worktree を `root` に明示して commit 前に確認する。

既定の雛形には、作成元・種類・公開範囲、`prepare` と作業場所の照合、Issue・PR の `--repo`、標準入力なしの検証、CI・リリースについて記載する。新しいリポジトリでの push 前の秘密検査は、取り込み先に `.gitleaks.toml` があれば `scan_before_push`、なければ設定を指定せずに `scan_commit_range` を使う。非公開リポジトリの以後の HTTPS 認証は `gh auth setup-git` を案内する。Issue の `area:` ラベルの表には `area: code`、`area: docs`、`area: test-ci`（色は `1d76db`）を載せる。

## `register.json` の形と再開

同じ作業領域の `state.json` は読み取り専用とし、登録の記録は `<work-dir>/register.json` に保存する。主な保存点では一時ファイル経由で記録を置き換える。

| キー | 値 |
|---|---|
| `schema_version` | `1`。 |
| `inputs` | `name`（登録名）、`repo`、`kind`、`visibility`、`verify`、`release`。 |
| `source_state`、`repo_id`、`workspace_repo` | `state.json` の完全パス、新しいリポジトリの GitHub ID、ワークスペースの `owner/repo`。 |
| `branch`、`worktree`、`base`、`heads` | 登録用 branch 名と worktree の完全パス、取り込み先の SHA（未記録なら `null`）、記録した登録・取り込み commit の SHA の配列。 |
| `scanned`、`verify`、`pushed` | 秘密検査済みかどうか、ローカル工程の `head`・`argv`・`exit_code`・`log`・`finished_at`、push を確認した SHA。未実行の工程には合格記録を作らない。 |
| `required_checks` | 公開 CI の直近の観測。期待する `head`、GitHub の `observed_head`、`result` の全体判定と必須名ごとの結果。未観測なら `null`。 |
| `pr_body_sha256`、`pr` | 作成の POST 前に保存した本文の SHA-256、作成した PR の `number`・`url`。旧記録の `body_verify_passed` と `verify_comment` は検証の判定には使わない。 |
| `merged`、`main_head`、`origin_main` | マージ済みの登録の SHA、更新後の main worktree の HEAD、その更新で確認した `origin/main` の SHA。未記録なら `null`。 |
| `prepared`、`checks` | clone の完全パス、登録後の確認の結果。未記録なら `null`。 |
| `warnings`、`completed_at` | 警告の配列、完了時刻（未完了なら `null`）。 |

失敗時の `stage` は、`check`（入力・対象の確認）、`prepare-branch`（作業場所の用意）、`commit`（登録内容の生成・差分確認）、`scan`（秘密検査）、`verify`（ワークスペースの検証）、`push`、`pr`、`sync`（`main` の取り込み）、`merge`、`update-main`、`prepare`、`connect`（登録後の確認）、`complete`（完了の記録）のいずれか。

同じ入力・`--work-dir` で再開すると、記録した作業場所・branch・HEAD・差分を照合して続ける。worktree と branch の予定は作成前に記録する。記録と合う既存のものだけを再利用し、記録にない同名の branch や worktree、未記録の commit、未コミットの変更があれば止まる。ローカル工程は SHA・argv が一致する成功記録だけを再利用する。取り込み前の必須チェックは再開時にも GitHub で読み直す。PR 作成の応答が失われても同じ branch の PR を探し直し、重複して作らない。採用するのは、タイトルと本文の SHA-256 が記録した作成の試行と一致する PR だけで、違えば PR の URL を報告して止まる。PR の本文は作業領域に残さない。マージが記録済みなら main worktree の更新以降を再開し、完了済みなら記録から結果を返す。

## 最終報告と残すもの

完了時は、PR の URL、`main` に入った登録の SHA、clone の完全パス、確認結果（cwd と一覧のパスを含む）、後続の検証コマンドと実行場所、登録用 worktree と記録の完全パス、警告を伝える。作成から引き継いだ場合は作成結果とまとめて報告する。

登録未完了なら、作成済みであること、停止した段階と理由、判明した PR の URL、`state.json` と保存済みなら `register.json` の完全パス、警告を伝える。マージ済みなら残りの作業を明示する。再開には登録の `next` を案内する。起動前や拒否で `next` がなければ、原因を解消してから同じ作成記録で `repo-register` を再開する方法を伝える。記録を手で直したりリポジトリを作り直したりしない。

登録用 worktree と branch は削除せず、マージ後の整理は `repo-cleanup-after-merge` に任せる。`repo-create` の作業領域も、`state.json`・`register.json`・検証ログごと残す。確認用 worktree を外せなかった場合は、残った完全パスを報告する。

## ランタイムごとの違い

Claude Code は `.claude/skills/repo-register` の相対リンクを経由して同じ本文を読む。Pi・Codex・Devin では本文の写しを置かない。AskUserQuestion が使えないランタイムでは、登録名の重複や clone 先の競合で別名を尋ね直す場合も含め、必要な入力を文章で尋ね、回答があるまで実行しない。長時間の監視方法は `monitoring-long-tasks` のランタイム別手順に従う。
