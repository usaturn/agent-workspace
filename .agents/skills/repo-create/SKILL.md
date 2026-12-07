---
name: repo-create
description: usaturn 配下に新しい開発リポジトリを作る依頼に使う。GitHub Actions を無効にし、秘密検査を通った雛形の初回 commit を main に置く。ワークスペースへの登録、既存のリポジトリの操作、ResoLoop 本体の作成には使わない。
---

# 新しい開発リポジトリを作る

## 使う場面・使わない場面

「新しい開発リポジトリを作って」と依頼されたときに使う。対象は `usaturn` 配下に作る新規リポジトリと、Actions の無効化、初回 commit の `main` への push まで。登録前に作業できるのはこの手順に限る。

ワークスペースへの登録（`projects.toml` の変更や `prepare`）、既存のリポジトリ（fork を含む）の操作、ResoLoop 本体の作成には使わない。登録済みのリポジトリ名、`create-reso-world`、`resoloop`、すでに `projects/<name>` がある名前も対象外とする。

## 入力をそろえる

- リポジトリ名を確認する。`name` と `usaturn/name` のどちらでも指定できる。
- **公開範囲（`public` / `private`）が未指定なら AskUserQuestion で尋ね、回答を得るまでは作業領域の作成や実行に進まない。`public` と推定しない。**
- 種類（`--kind`）は、指定がなければ `generic`。検証入口（`--verify`）は、指定がなければ選んだ profile の `verify` を使う。
- 指定済みの内容は尋ね直さない。owner は `usaturn` 固定（大文字・小文字は区別しない）。ほかの owner・organization を指定されたら、`usaturn` に読み替えず、作らずに断る。
- 登録済みの名前、`create-reso-world`、`resoloop`、既存の `projects/<name>`、GitHub の同名リポジトリは helper が確認する。エージェントが `projects.toml` や GitHub などを調べて代わりに判定せず、helper の拒否（終了コード 2）に従う。

## 作業領域を選ぶ

ワークスペースの checkout の root で、親の main worktree のパスを取得する。取得に失敗したら止まる。

```bash
PARENT="$(uv run --no-project python .agents/scripts/agent_tmp.py root)"
```

1. 作業領域を作る前に、`$PARENT/tmp/agents/repo-create.*/state.json` の `inputs.name` を調べる。依頼の名前が `owner/name` なら名前の部分を使い、大文字・小文字を区別せずに照合する。読み取れない、または壊れた記録があれば、それまでの照合結果は使わず、そのパスを報告して止まる。

   ```bash
   (
     shopt -s nullglob
     for f in "$PARENT/tmp/agents"/repo-create.*/state.json; do
       if [ -L "$f" ] || [ ! -f "$f" ] || ! jq -ers --arg f "$f" '
         select(length == 1) | .[0]
         | select((.inputs.name | type) == "string" and .inputs.name != "")
         | select(.completed_at == null or ((.completed_at | type) == "string" and .completed_at != ""))
         | [$f, .inputs.name, (.completed_at // "")] | @tsv
       ' "$f"; then
         printf '進行の記録を確認できません: %s\n' "$f" >&2
         exit 1
       fi
     done
   )
   ```

2. 一致が 1 件で `completed_at` が入っていれば、helper を再実行しない。記録にあるリポジトリの URL（`create.html_url`）、`commit`、`state.json` の完全パスを報告し、同じ名前では作れないことを伝える。未完了なら、その `state.json` のあるディレクトリを `--work-dir` に再利用する。記録との入力の食い違いは helper が拒否するので、記録を書き換えたり別の作業領域を作って回避したりしない。
3. 一致が 2 件以上なら実行せず、該当する `state.json` の完全パスの一覧を報告する。
4. 一致がなければ、`uv run --no-project python .agents/scripts/agent_tmp.py mkdir repo-create` を実行し、出力された完全パスを `--work-dir` に使う。topic をリポジトリ名に変えない。

## 実行する

このスキルの手順中は、作ったリポジトリが `projects.toml` に未登録でも、`repository-ownership` の route check の対象にしない。リポジトリを操作するのは helper だけで、エージェントは作業領域の `repo/` を直接編集せず、commit や push も行わない。

`NAME`、`VISIBILITY`、`WORK_DIR` にそろえた値を入れ、次を実行する。種類・検証入口が指定されている場合は `--kind`・`--verify` を追加する。検証入口は `--verify "uv run pytest"` のように空白を含めて 1 引数で渡す。`--owner` は省略できるが、明示する場合は `usaturn` のみ指定できる。

```bash
uv run --project "$PARENT/tools/devenv" --locked python \
  "$PARENT/.agents/skills/repo-create/scripts/create_repo.py" \
  --name "$NAME" --visibility "$VISIBILITY" --work-dir "$WORK_DIR"
```

helper は入力を確認し、雛形を生成してローカルで初回 commit を作り、その commit の全ファイルを Gitleaks で検査する。検査に成功した場合だけリポジトリを作る。作成の直前に owner・名前・公開範囲・Actions の設定（無効にする）を標準エラーに 1 回表示し、追加の確認は待たない。作成後は Actions を無効にし、設定を読み返して無効であると確かめてから、検査済みの SHA を `main` に push する。push には `gh` の認証を使うため、利用者が Git の credential helper を設定する必要はない。

書き込み先は GitHub の今回作ったリポジトリに限る。移管・改名には追従せず、Git の実効の push 先が予定の URL と異なる場合も書き込まずに止まる。

## 終了コードに応じて対応する

- **0:** 完了。結果の JSON をもとに最終報告へ進む。
- **1:** 段階の失敗。出力の `stage` と `reason` を確認する。やり直すときは `next` に従い、同じ入力と同じ `--work-dir` で実行する。その場で再試行してよいのは、ネットワーク障害、GitHub API の 5xx や rate limit、タイムアウトなど、同じ入力でやり直せば通りうる一時的な失敗に限る。再試行は 1 回までとし、同じ `stage` で再び失敗したら止まって報告する。
  `reason` が秘密情報の検出、認証ユーザーの不一致、操作先の不一致（移管・改名・別の commit）、Git の URL 書き換え、UTF-8 として読めないファイルなどを示す場合や、一時的な失敗と判断できない場合は、再試行せずに止まって報告する。利用者が原因を直してから、同じ `--work-dir` でやり直す。入力や状態を無理に変えて先に進めない。
- **2:** 入力の拒否。JSON の `reason` または標準エラーの理由を伝えて止まる。

どの終了コードでも、作成済みのリポジトリは削除しない。helper の代わりに `gh repo create` や `git push` を直接実行しない。

## 最終報告と作業領域の保持

完了時は GitHub の URL、公開範囲、Actions が無効であること、初回 commit の SHA、`state.json` の完全パスを報告する。`warnings` があれば併せて伝える。失敗時は失敗した段階と理由、分かる範囲で作成済みの URL と記録のパスを伝える。

`state.json` と `repo/` を含む作業領域は、後続の登録（`repo-register`）で使うため、完了しても消さない。登録しないと利用者が決めたときだけ、このスキルで作業領域を削除してよい。その場合は作成時の完全パスを `uv run --no-project python .agents/scripts/agent_tmp.py rm "${WORK_DIR:?}"` に渡す。

## 用意している種類

| `--kind` | 内容 | 既定の検証入口 |
|---|---|---|
| `generic` | 汎用の開発リポジトリ（既定） | `./scripts/verify.sh` |
| `external-tool` | Resonite と連携する外部ツール。言語を決めていない雛形で、Python の前提を含まない | `./scripts/verify.sh` |
| `external-tool-python` | Resonite と連携する外部ツール。Python 3.14 以上・uv | `./scripts/verify.sh` |
| `world` | Resonite のワールド。シーン用の所有 root と制作ガイド | `./scripts/verify.sh` |
| `item` | Resonite のアイテム・ワールド内ツール。独立した item root と制作・再利用ガイド | `./scripts/verify.sh` |
| `plugin` | ResoLoop プラグインの source リポジトリ | `./scripts/verify.sh` |

- `--kind world` / `--kind item` は作品ごとに 1 つのリポジトリを作る。Dev Container の公開版 `resoloop` と uv を使い、生成時に `resoloop init` で設定・Flux・同梱スキルを用意する。制作済みの checkout に対して init をやり直さない。
- 作成後、制作を始める場合は別の作業として `repo-register` で登録し、生成された `docs/production.md` に沿って常設の studio worktree を用意する。`resoloop init` が表示する直接の diff・apply は使わず、AW の `studio_worktree.py run` を使う。オフライン検証は `./scripts/verify.sh`。実機での操作・保存は別に確認する。
- 外部ツールは Resonite の外で動くツール（`resoloop import`・`bundle` で取り出したものを変換するツール、Blender で変換するツールなど）。Resonite 内のツール（装備ツール・操作 UI・ProtoFlux）は item の種類で扱う。
- 外部ツールの検証入口は、最初に `./scripts/check-common.sh` で、空白の誤りと、`.gitignore` の対象なのに追跡されているファイル（認証情報・`.resoloop/` の state・生成物）を検査する。ほかの言語の雛形は、`external-tool-<言語>`（`base = "external-tool"`）として足し、`scripts/verify.sh` で `check-common.sh` の後に言語の検査を続ける。
- `external-tool-python` は生成時に `uv lock` と `uv sync` を実行するため、ネットワークが必要。リポジトリ名から配布名と import 名を作り、末尾の区切り文字と import 名の数字始まりを補正する。配布名は依存の配布名との重複を、import 名は Python の予約語・ソフトキーワード、起動時に読み込まれる名前、雛形の最上位のディレクトリ名、検証用の Python 環境で見つかるモジュール名との重複を避ける。実際の名前の対応は生成した `docs/development.md` に書く。
- 試作から独立したリポジトリへ移す手順は [references/external-tool-migration.md](references/external-tool-migration.md)。
- `--kind plugin` では、プラグイン名・コマンド名にリポジトリ名をそのまま使う。配布スキル名には、リポジトリ名の先頭の `resonite-` を 1 回だけ取り除いた名前を使う（`resonite-acceptance-plugin` なら `acceptance-plugin`。`resonite-` で始まらなければリポジトリ名のまま）。どの名前も英小文字・数字・`-` の 2〜40 文字で、本体のコマンド名・同梱スキル名と重複しないものに限る。規則に合わない名前は、GitHub でのリポジトリ作成前（雛形の生成時）に `resoloop` が拒否する。
- 生成と検証にはプラグイン対応の `resoloop` が必要。Dev Container では `.devcontainer/install-resoloop-toolchain.bash` が `usaturn/resoloop` の `main` をビルドして導入する。
- Git URL から導入する場合は指定した commit のツリー全体、ローカルから導入する場合は追跡済みファイルと Git に無視されない未追跡ファイルがパッケージに入る。`.gitignore` で除外している `.claude/`・`.agents/` や生成物は追跡しない。
- 導入先（consumer）はプラグインのリポジトリの外に作る。導入先へのプラグインの導入・更新・除去の運用はこのスキルでは扱わない。

## ほかのスキル・profile が使うインターフェース

### helper の入力

| 引数 | 必須 | 内容 |
|---|---|---|
| `--name` | 必須 | 名前、または `owner/name`。owner の部分は `--owner` と同じ規則で検査する。名前は `[A-Za-z0-9][A-Za-z0-9._-]*` の形とし、`.`・`..`・末尾が `.git` の名前は受け付けない。 |
| `--visibility` | 必須 | `public` または `private`。既定値はない。 |
| `--kind` | 任意 | profile 名。既定は `generic`。`[a-z0-9][a-z0-9-]*` の形で、`profiles/` 直下の実ディレクトリに限る。symlink を使った profile の参照は受け付けない。 |
| `--verify` | 任意 | 検証入口のコマンドを 1 行の文字列で渡す。既定は profile の `verify`。この引数自体はコマンドの実行を指示するものではない。 |
| `--owner` | 任意 | `usaturn` の指定だけを受け付ける（大文字・小文字は区別しない）。owner を変更する引数ではない。作成前に `gh` の認証ユーザーも `usaturn` であることを確かめる。 |
| `--work-dir` | 必須 | すでに存在する実ディレクトリ。symlink や `.git` を持つディレクトリは不可。既存の `state.json` や `repo/` は有効な再開に限り使い、別の実行の内容を上書きしない。 |

### profile の追加

種類を増やすときは、helper を変えずに `.agents/skills/repo-create/profiles/<kind>/` に `profile.toml` と `template/` を置く。CLI から `profiles/` の場所は変更できない。

`profile.toml` は以下のキーだけを受け付ける。

| キー | 必須 | 内容 |
|---|---|---|
| `description` | 必須 | 種類の説明（1 行）。 |
| `verify` | 必須 | 既定の検証入口のコマンド。 |
| `base` | 任意 | 先に展開する profile。既定は `"generic"`、`generic` 自身は `""`。重ねるのは 1 段だけで、同じパスのファイルは後から展開したものが上書きする。 |
| `post_generate` | 任意 | 展開後、commit の前に、生成したリポジトリの root で順に実行する argv の列。既定は空。どれかが非 0 なら止まる。 |

`template/` は相対パスと実行ビットを保って展開する。ファイル名・ディレクトリ名の先頭の `dot-` は `.` に変える（例: `dot-gitignore` → `.gitignore`）。UTF-8 のテキストでは `{{name}}`・`{{repo}}`（`usaturn/<name>`）・`{{kind}}`・`{{verify}}` を置き換える。未知の `{{...}}` はエラーにする。UTF-8 として読めないファイルは展開時に変換しないが、初回 commit の秘密検査では UTF-8 として読めないものや NUL バイトを含むものがあれば作成に進まない。

生成物には `README.md`・`AGENTS.md`・`.gitignore` が必要。検証入口が `./` で始まる場合は、先頭の語に対応する実行可能ファイルが必要。生成したリポジトリの外を指す symlink、`docs/superpowers`、`.gitleaksignore` は含めない。ワークスペースの検査対象でもあるため、`template/` に `test_*.py` やワークスペースの ruff・pyright を通らない Python ファイルを置かない。

### `state.json` の形と再開

進行の記録は `<work-dir>/state.json` に保存し、段階が済むごとに一時ファイル経由で更新する。

| キー | 値 |
|---|---|
| `schema_version` | `1`。 |
| `inputs` | `owner`（`usaturn`）、`name`（owner を含まない名前）、`visibility`、`kind`、`verify` を持つオブジェクト。 |
| `commit` | 初回 commit の SHA、または `null`。 |
| `scanned` | 秘密検査に合格した SHA、または `null`。 |
| `create` | 作成を試みるまでは `null`。以後は `attempted_at`（UTC）、`nonce`（UUID）、`repo_id`（整数または `null`）、`html_url`（文字列または `null`）、`created_at`（文字列または `null`）を持つオブジェクト。 |
| `actions_disabled` | Actions を無効にした設定を読み返して確認したかどうか（真偽値）。 |
| `pushed` | `main` に push したことを確認した SHA、または `null`。 |
| `completed_at` | 完了時刻（UTC）、または `null`。 |

同じ入力と同じ `--work-dir` で再開すると、完了を記録した段階は飛ばす。生成途中の `build-*` は再利用せず、新しい `build-*` から生成する。リポジトリの作成を試みる前に、内容が原因で秘密検査に拒否された初回 commit は `rejected-*` に残し、次の実行で雛形から作り直す。Gitleaks が起動しないなど、内容が原因でない失敗では同じ commit を再検査する。作成の応答が失われた場合は、保存した照合値（`description` の `repo-create:<nonce>`）などで今回作ったリポジトリかを確かめる。push の応答が失われた場合は、リモートの `main` が検査済みの SHA なら push 済みとして扱い、別の SHA なら止まる。照合や記録の更新は helper に任せる。

### 終了コードと出力

| 終了コード | 出力 |
|---|---|
| `0` | 標準出力に JSON。`status: "completed"`、`repo`、`html_url`、`visibility`、`actions_enabled: false`、`commit`、`kind`、`verify`、`state`（完全パス）、`work_dir`（作業領域の完全パス）、`work_repo`、`warnings`。 |
| `1` | 標準出力に JSON。`status: "failed"`、`stage`、`reason`、作成済みなら `html_url`、`state`（完全パス）、`work_dir`、`next`（同じ `--work-dir` を含む再実行コマンド）。 |
| `2` | 拒否時は標準出力に JSON（`status: "rejected"`、`reason`）。必須引数が足りないか `--visibility` が不正な場合は、JSON ではなく標準エラーに usage を出す。この実行で新たにリポジトリを作ることはない。 |

## ランタイムごとの違い

AskUserQuestion がないランタイムでは、公開範囲が未指定なら「公開範囲は `public` と `private` のどちらですか？」と文章で尋ね、そのターンでは止まる。回答があるまで実行しない。
