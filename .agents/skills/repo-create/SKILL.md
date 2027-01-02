---
name: repo-create
description: usaturn 配下に新しい開発リポジトリを作る依頼に使う。GitHub Actions を無効にし、秘密検査を通った雛形を main に置き、原則として同じ依頼で repo-register に引き継ぐ。既存のリポジトリの操作、ResoLoop 本体の作成には使わない。
---

# 新しい開発リポジトリを作る

## 使う場面・使わない場面

「新しい開発リポジトリを作って」と依頼されたら、`usaturn` 配下に作成し、続けてワークスペースへの登録と開発準備の確認まで進める。「作成のみ」「登録は後で」と明示された場合は初回 push で終了する。登録だけの依頼や登録の再開は [repo-register](../repo-register/SKILL.md) で扱う。

既存のリポジトリ（fork を含む）の操作、ResoLoop 本体の作成には使わない。登録済みのリポジトリ名、`create-reso-world`、`resoloop`、すでに `projects/<name>` がある名前も対象外とする。

## 入力をそろえる

- リポジトリ名を確認する。`name` と `usaturn/name` のどちらでも指定できる。
- **公開範囲（`public` / `private`）が未指定なら AskUserQuestion で尋ね、回答を得るまでは作業領域の作成や実行に進まない。`public` と推定しない。**
- 種類（`--kind`）は、指定がなければ `generic`。検証入口（`--verify`）は、指定がなければ選んだ profile の `verify` を使う。
- 指定済みの内容は尋ね直さない。owner は `usaturn` 固定（大文字・小文字は区別しない）。ほかの owner・organization を指定されたら、`usaturn` に読み替えず、作らずに断る。
- リポジトリ名の重複、対象外の名前、既存の `projects/<name>`、GitHub の同名リポジトリは作成 helper が判定する。後述の一覧の確認はワークスペースで使う登録名のために行い、作成の可否は helper の判定に従う。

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

2. 一致が 2 件以上なら実行せず、該当する `state.json` の完全パスをすべて報告して止まる。
3. 一致が 1 件で `completed_at` が入っていれば、作成を繰り返さない。登録まで明示された場合やこの登録の再開と分かる場合だけ、同じ記録で「登録に引き継ぐ」へ進む。単に同じ名前での新規作成を依頼された場合は、重複、記録の URL（`create.html_url`）、`commit`、`state.json` の完全パスを報告し、`repo-register` の案内にとどめる。
4. 新規または未完了で、今回登録する場合は次の「登録名を確認する」を済ませる。作成のみなら登録名は不要。
5. 未完了なら `state.json` のあるディレクトリを `--work-dir` に再利用する。入力の食い違いを記録の変更や別の作業領域で回避しない。一致がなければ、`uv run --no-project python .agents/scripts/agent_tmp.py mkdir repo-create` が出力した完全パスを使う。topic をリポジトリ名に変えない。

## 登録名を確認する

親の main worktree の一覧を取得する。取得に失敗したら作成に進まない。

```bash
uv run --project "$PARENT/tools/devenv" --locked python -m tools.workspace \
  --registry "$PARENT/projects.toml" list
```

対象の `usaturn/<リポジトリ名>` が一覧の `repo` にあれば（大文字・小文字は区別しない）、別名を尋ねず作成 helper の判定に従う。それ以外では、利用者が明示した登録名、指定がなければ owner を除いた元のリポジトリ名を候補にする。`[a-z0-9][a-z0-9-]*` に合わないか、ワークスペースを含む一覧の `name` と重複するなら、AskUserQuestion で未使用の別名を尋ね、回答にも同じ確認を行う。小文字化や記号の置き換えで補わない。別名は登録時だけ `--project-name` で渡す。

## 実行する

未登録の新しいリポジトリで `repository-ownership` の route check を省けるのは、作成 helper による初回 commit の push まで。エージェントは作業領域の `repo/` を直接編集せず、commit や push も行わない。

`NAME`、`VISIBILITY`、`WORK_DIR` にそろえた値を入れ、次を実行する。種類・検証入口が指定されている場合は `--kind`・`--verify` を追加する。検証入口は `--verify "uv run pytest"` のように空白を含めて 1 引数で渡す。`--owner` は省略できるが、明示する場合は `usaturn` のみ指定できる。

```bash
uv run --project "$PARENT/tools/devenv" --locked python \
  "$PARENT/.agents/skills/repo-create/scripts/create_repo.py" \
  --name "$NAME" --visibility "$VISIBILITY" --work-dir "$WORK_DIR"
```

helper は入力を確認し、雛形を生成してローカルで初回 commit を作り、その commit の全ファイルを Gitleaks で検査する。検査に成功した場合だけリポジトリを作る。作成の直前に owner・名前・公開範囲・Actions の設定（無効にする）を標準エラーに 1 回表示し、追加の確認は待たない。作成後は Actions を無効にし、設定を読み返して無効であると確かめてから、検査済みの SHA を `main` に push する。push には `gh` の認証を使うため、利用者が Git の credential helper を設定する必要はない。

作成 helper の書き込み先は GitHub の今回作ったリポジトリに限る。移管・改名には追従せず、Git の実効の push 先が予定の URL と異なる場合も書き込まずに止まる。

## 終了コードに応じて対応する

- **0:** 結果の JSON が `status: "completed"` であることを確かめ、「登録に引き継ぐ」へ進む。作成のみなら最終報告へ進む。
- **1:** 段階の失敗。出力の `stage` と `reason` を確認する。やり直すときは `next` に従い、同じ入力と同じ `--work-dir` で実行する。その場で再試行してよいのは、ネットワーク障害、GitHub API の 5xx や rate limit、タイムアウトなど、同じ入力でやり直せば通りうる一時的な失敗に限る。再試行は 1 回までとし、同じ `stage` で再び失敗したら止まって報告する。
  `reason` が秘密情報の検出、認証ユーザーの不一致、操作先の不一致（移管・改名・別の commit）、Git の URL 書き換え、UTF-8 として読めないファイルなどを示す場合や、一時的な失敗と判断できない場合は、再試行せずに止まって報告する。利用者が原因を直してから、同じ `--work-dir` でやり直す。入力や状態を無理に変えて先に進めない。
- **2:** 入力の拒否。JSON の `reason` または標準エラーの理由を伝えて止まる。

作成が完了するまで登録を始めない。どの終了コードでも、作成済みのリポジトリは削除しない。helper の代わりに `gh repo create` や `git push` を直接実行しない。

## 登録に引き継ぐ

追加の依頼を待たず、ワークスペースの root で [repo-register](../repo-register/SKILL.md) を読み、その手順に従う。作成結果の `repo`、`work_dir`、`state`（`state.json` の完全パス）と指定された登録名を引き継ぐ。過去の完了記録から進む場合はその記録の対象・ディレクトリ・パスを使う。登録側の照合を省かず、同じ `--work-dir` で `register_repo.py` を実行する。

登録 PR の検証・マージの判断、ワークスペースの更新、`prepare`、clone と確認用 worktree の振り分け・Issue 参照の確認まで登録側に任せる。新しいリポジトリの Actions やリリースを自動で有効にしない。

## 最終報告と作業領域の保持

作成成功時は GitHub の URL、公開範囲、Actions が無効であること、初回 commit の SHA、`state.json` の完全パスと警告を伝える。登録まで進めた場合は登録 PR の URL、clone 先の完全パス、確認結果を含む `repo-register` の最終報告とまとめる。作成のみなら後日 `repo-register` で登録できることを伝える。

作成失敗時は段階と理由、分かる範囲で URL と記録のパスを伝える。登録途中で止まったら**作成済み**と明記し、登録の停止段階・理由、判明した PR の URL、記録と登録からの再開方法を伝える。作成のみの場合も含め、`state.json` と `repo/` のある作業領域は消さない。

## 用意している種類

| `--kind` | 内容 | 既定の検証入口 |
|---|---|---|
| `generic` | 汎用の開発リポジトリ（既定） | `./scripts/verify.sh` |
| `external-tool` | Resonite と連携する外部ツール。言語を決めていない雛形で、Python の前提を含まない | `./scripts/verify.sh` |
| `external-tool-python` | Resonite と連携する外部ツール。Python 3.14 以上・uv | `./scripts/verify.sh` |
| `world` | Resonite のワールド。シーン用の所有 root と制作ガイド | `./scripts/verify.sh` |
| `item` | Resonite のアイテム・ワールド内ツール。独立した item root と制作・再利用ガイド | `./scripts/verify.sh` |
| `plugin` | ResoLoop プラグインの source リポジトリ | `./scripts/verify.sh` |
| `trpg-rag` | TRPG の書籍の校正データと検索用データを置くリポジトリ。公開範囲は `private` だけ | `./scripts/verify.sh` |

- `--kind world` / `--kind item` は作品ごとに 1 つのリポジトリを作る。Dev Container の公開版 `resoloop` と uv を使い、生成時に `resoloop init` で設定・Flux・同梱スキルを用意する。制作済みの checkout に対して init をやり直さない。
- world・item も同じ手順で登録する。登録後、別途制作を依頼されたら、生成された `docs/production.md` に沿って常設の studio worktree を用意する。`resoloop init` が表示する直接の diff・apply は使わず、AW の `studio_worktree.py run` を使う。オフライン検証は `./scripts/verify.sh`。実機での操作・保存は別に確認する。
- 外部ツールは Resonite の外で動くツール（`resoloop import`・`bundle` で取り出したものを変換するツール、Blender で変換するツールなど）。Resonite 内のツール（装備ツール・操作 UI・ProtoFlux）は item の種類で扱う。
- 外部ツールの検証入口は、最初に `./scripts/check-common.sh` で、空白の誤りと、`.gitignore` の対象なのに追跡されているファイル（認証情報・`.resoloop/` の state・生成物）を検査する。ほかの言語の雛形は、`external-tool-<言語>`（`base = "external-tool"`）として足し、`scripts/verify.sh` で `check-common.sh` の後に言語の検査を続ける。
- `external-tool-python` は生成時に `uv lock` と `uv sync` を実行するため、ネットワークが必要。リポジトリ名から配布名と import 名を作り、末尾の区切り文字と import 名の数字始まりを補正する。配布名は依存の配布名との重複を、import 名は Python の予約語・ソフトキーワード、起動時に読み込まれる名前、雛形の最上位のディレクトリ名、検証用の Python 環境で見つかるモジュール名との重複を避ける。実際の名前の対応は生成した `docs/development.md` に書く。
- 試作から独立したリポジトリへ移す手順は [references/external-tool-migration.md](references/external-tool-migration.md)。
- `--kind plugin` では、プラグイン名・コマンド名にリポジトリ名をそのまま使う。配布スキル名には、リポジトリ名の先頭の `resonite-` を 1 回だけ取り除いた名前を使う（`resonite-acceptance-plugin` なら `acceptance-plugin`。`resonite-` で始まらなければリポジトリ名のまま）。どの名前も英小文字・数字・`-` の 2〜40 文字で、本体のコマンド名・同梱スキル名と重複しないものに限る。規則に合わない名前は、GitHub でのリポジトリ作成前（雛形の生成時）に `resoloop` が拒否する。
- 生成と検証にはプラグイン対応の `resoloop` が必要。Dev Container では `.devcontainer/install-resoloop-toolchain.bash` が `usaturn/resoloop` の `main` をビルドして導入する。
- Git URL から導入する場合は指定した commit のツリー全体、ローカルから導入する場合は追跡済みファイルと Git に無視されない未追跡ファイルがパッケージに入る。`.gitignore` で除外している `.claude/`・`.agents/` や生成物は追跡しない。
- 導入先（consumer）はプラグインのリポジトリの外に作る。導入先へのプラグインの導入・更新・除去の運用はこのスキルでは扱わない。
- `trpg-rag` は、TRPG の書籍の校正データと検索用データを置く非公開リポジトリを作る。入力と出力の形式は [profiles/trpg-rag/README.md](profiles/trpg-rag/README.md) にある。
  - 公開範囲は `private` に固定する（「入力をそろえる」の例外）。未指定でも尋ねずに `--visibility private` を渡す。`public` を指定されたら、`private` に読み替えず、実行せずに断る。
  - 作業領域を用意した後、helper を実行する前に、書籍の一覧 `trpg-rag.json` を `--work-dir` の直下に置く。値は、利用者の情報か、渡された画像で確かめたものだけを書く。分からなければ利用者に尋ね、検査を通すために推測で埋めない。利用者にも分からない版・刷・欠けている頁は、README.md の「入力」の表にある「分からない」場合の値を書く。
  - `stage: "generate"` で止まったら、作業領域の `trpg-rag-error.txt` を読む。入力の誤りなら、「終了コードに応じて対応する」の「利用者が原因を直してから」にかかわらず、正しい値を上と同じ方法で確かめて `trpg-rag.json` を直し、同じ `--work-dir` で実行し直す。正しい値を確かめられなければ、止まって報告する。ファイルが無ければ、uv を起動できないなど別の原因である。
  - 初回 commit ができた後（`state.json` の `commit` が `null` でない）に `trpg-rag.json` を変えても反映されない。
  - `public` で実行して止まった作業領域は、`private` では再利用できない。パスを報告し、利用者の確認を得て片付けてからやり直す。
  - 書名、書籍の内容、画像の場所を、公開リポジトリの Issue・PR・commit に書かない。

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

生成物には `README.md`・`AGENTS.md`・`.gitignore` が必要。検証入口が `./` で始まる場合は、先頭の語に対応する実行可能ファイルが必要。生成したリポジトリの外を指す symlink、`docs/superpowers`、`.gitleaksignore` は含めない。ワークスペースの検査対象でもあるため、`template/` に `test_*.py` やワークスペースの ruff・ty を通らない Python ファイルを置かない。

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

AskUserQuestion がないランタイムでは、公開範囲や登録名の確認が必要なら文章で尋ね、回答があるまで実行しない。
