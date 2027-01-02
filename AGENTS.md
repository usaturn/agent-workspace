# AGENTS.md

## リポジトリ概要

このリポジトリは、複数のリポジトリを 1 つの Dev Container で開発するためのワークスペース（開発環境）である。扱うリポジトリは直下の `projects.toml` に登録し、リポジトリ固有の規則は `.agents/projects/<name>.md` に置く。

## リポジトリの分担

- 操作先（Issue・worktree・検証・PR）は、変更するファイルを持つリポジトリで決める。ワークスペース自身（`.agents/`・`.claude/`・`.devin/`・`.codex/`・`.pi/`・`.cursor/`・`tools/`・`scripts/`・`.devcontainer/`・`projects.toml` 等）は `projects.toml` の `[workspace]`、各アプリは `[projects.<name>]` に登録したリポジトリが操作先
- 作業する場所の登録先は、`repository-ownership` の route check（`python -m tools.workspace which <path>`）で決める。一覧に無い origin なら作業を始めない。手順と誤ルーティングの症状は `.agents/skills/repository-ownership/SKILL.md`（Claude は `.claude/skills/repository-ownership`）に定義する
- 一覧に無い origin を見つけたら、登録の可否を尋ねず、作業対象外としてパスと origin を報告する。登録は、そのリポジトリで開発を続けると決めた人が別の依頼として行う
- 例外は `repo-create`（`.agents/skills/repo-create/SKILL.md`）で今回 usaturn 配下に新規作成する場合に限る。未登録のリポジトリ内で行えるのは初回 commit の push まで。作成に成功したら、「作成のみ」「登録は後で」と指定された場合を除き、同じ依頼の中でワークスペース側の `repo-register` に引き継ぎ、登録後の確認まで進める
- 登録先がプロジェクトなら、作業の前に `.agents/projects/<name>.md` を読む。既定 branch が `main` 以外の登録先では、この文書の `origin/main` をプロジェクト規則が指定する起点に読み替える。issue-to-pr にはその branch を `--base` で明示する
- プロジェクトは `projects.toml` の `path`（既定は `projects/<name>`）に通常の clone として置く（`projects/` は gitignore）。clone が無ければ `uv run --project tools/devenv --locked python -m tools.workspace prepare <name>` で clone する

## 基本方針

- ユーザの指示が曖昧な場合は AskUserQuestion を使う
- 実装速度よりコード品質、保守性、テスト容易性を優先する
- 計画や設計が必要な変更は、方針を決めてから実装する
- Python では pydantic、pytest、ty、uv build を使用する

### テストの採用基準

テストは挙動を守るために書き、値を写すためには書かない。superpowers の TDD で進める場合も、テストを書くかどうかはこの基準で決める。

- 固定値のテストは書かない。期待値が実装・設定・文書に書いた値の写しであるもの（文言の照合、撤去した文言・旧パスが無いことの確認、スクリプトや関数の本文の照合、一覧・版・モデル名・既定値・メッセージ・引数列の写し）は、値を固定する理由があっても書かない。守りたい性質は、値を写さずに挙動を実行して確かめる（例: unset する環境変数の一覧を写さず、親に変数を置いて起動し、子に渡らないことを確かめる）
- 重複したテストは書かない。同じ挙動を別のテストや別の仕組み（pydantic・ty・ruff）が確かめているもの、同じ実体を複数のパスで検査するもの（`.claude/skills/<name>` と `.agents/skills/<name>` を並べる など）が当たる
- ワークスペースのテストは、壊れてもエラーが出ず、誤った結果のまま処理が進む挙動（表に出ない失敗）を実行して確かめるものだけを書く
  - 例: 削除・後片付けの安全条件、検査やガードが実行されないまま成功扱いになる、子プロセスへの環境変数・認証情報の漏れ、sandbox・読み取り専用の外れ、誤ったリポジトリ・branch・PR への操作、解析や分類の誤りのまま処理が続く、記録の取りこぼしや上書き、無人の処理が止まらない、ランタイムがスキルを黙って読み込まない
  - 壊れたら通常の利用でエラー（例外・非 0 の終了・usage エラー・起動の失敗・外部 CLI の拒否・pydantic の検証エラー・ty や ruff の失敗）が出る挙動、画面の表示だけの不具合、壊れても害の無い挙動のテストは書かない。不具合の再現テストも、その不具合がエラーで分かるものなら書かない
  - ただし、エラーが取り消せない操作（push・マージ・タグの push・外部への送信や投稿・削除）の後にしか出ないなら、その前に止めるガードのテストは書く
  - 同じ表に出ない失敗を守るテストは代表 1 件にする。入力の形や値ごとに並べず、エラーメッセージの文言は照合しない
- 登録プロジェクトのテストは、`.agents/projects/<name>.md` に規則があればそれに従う。無ければ、実際に実行して挙動を確かめるテスト、実際に起きた不具合の再現テスト、外部の CLI の出力やファイル形式を解析するコードのテスト、構造の検査（frontmatter・JSON・TOML の形、参照するパスの実在）を書く
- 書くテストに当たる挙動が無い変更は、失敗するテストを先に書かずに進める。代わりの確認（実行、lint、writing-skills の行動比較）を Plan に書く
- テストを消すときは、その検査が守っていた挙動が、壊れたらエラーで分かること、別のテストが確かめていること、またはもう無いことを確かめる

## 日本語表現

コードレビューや説明、PR や Issue への起票では、不自然な直訳表現を避け、日本人エンジニアに一般的な表現を使うこと。

- `contract` を「契約」と訳さず、文脈に応じて「仕様」「API仕様」「インターフェース仕様」「既存の挙動」などと表現する。
- `atomic` / `atomically` を「原子的」「原子的に」と訳さず、文脈に応じて「アトミック」「一括で」「途中状態を残さず」「不可分な操作として」などと表現する。
- 単なる言い換えではなく、可能な限り具体的に何が保証されるか、何が問題になるかを説明する。
- `product` / `production` を機械的に「製品」と訳さない。「製品」「製品実装」は原則として使用せず、文脈に応じて自然な日本語に言い換えること。

  - 「製品」→「システム」「アプリケーション」「機能」「実装」「対象」など
  - 「製品実装」→「実装作業」「本実装」「機能実装」など

- 作業終了を表す際に「着地」「着地完了」は使用しない。

  - 文脈に応じて「完了」「作業完了」「対応完了」「実装完了」「修正完了」を使用する。

- 「正本」は使用しない。「採用条件は `page-types.md` にのみ定義する」のようにファイル名と関係を具体的に書く。
   抽象語が必要な場合は、仕様・ルールを定義するファイルを文脈に応じて「定義元」「正式版」「基準となる文書・設定」「正式な保存先」「一元管理する場所」「〜を基準とする」など、日本人エンジニアに自然で分かりやすい表現に言い換えること。
   単純な置換ではなく、何を基準にするのかが伝わる文章にする。

- レビュー修正ループの `round` を「巡」、`seat` を「席」と訳さない。説明・レビュー・PR・Issue・引き継ぎ書では、次のように書く。

  - 「巡」→ 繰り返しの単位は「サイクル」、順番は「1 回目」「2 回目」、数は「サイクル数」「レビュー修正の回数」など
  - 「席」→ レビューを担当するモデル・エージェントは「レビュアー」、その組み合わせは「レビュアーの構成」など
  - 既存のスキル・`.agents/review-records.md` の形式・テストに残る「巡」「席」（JSON のキー `round`・`seats` を含む）は、引用するときだけ原文のまま書く。
    用語そのものを置き換えるときは、形式の定義と、文言を検査するテストを含めて別の変更として行う。

- 「実行器」のような、日本人ITエンジニアが一般的に使わない直訳表現は避ける。文脈に応じて「ランナー」「実行ツール」「実行処理」などの自然な用語を使い、対象が明確な場合は具体的なツール名を使用する。

## ファイルとドラフト

- `docs_draft/` は、タスクで指定された場合だけ読む
- Superpowers の Spec と Plan は Markdown で、親の main worktree の `docs_draft/superpowers/` に置く。gitignored のまま commit せず、`docs/superpowers/` は使わない
- ユーザから作成を依頼された文書は、`source/` ではなく `docs_draft/` に reStructuredText で作成する

### コミットしないファイルの置き場所

コミット予定のないファイルは、用途ごとに次の場所へ置く。表の相対パスは、すべて親の main worktree（親 checkout で `uv run --no-project python .agents/scripts/agent_tmp.py root` が出力するディレクトリ）が基準である。feature worktree やレビュー用 worktree の中には作らない。

| 用途 | 置き場所 |
|---|---|
| セッション後も参照し得るスクラッチ・検証ログ・下書き | `tmp/agents/<topic>.XXXXXX/`（`uv run --no-project python .agents/scripts/agent_tmp.py mkdir <topic>` で作る） |
| runner の担当の最終応答（review-verify の入力の観測で数える） | `tmp/agents/agent-runner-responses/`（runner が書き、30 日を過ぎた日付のものを runner が片付ける。セッションディレクトリではないので `agent_tmp.py rm` の対象にせず、手で消さない） |
| 直接起動したエージェントのセッションの記録 | `tmp/agents/agent-sessions/`（`.agents/scripts/agent_session.py` が書き、30 日を過ぎた日付のものを同じスクリプトが片付ける。セッションディレクトリではないので `agent_tmp.py rm` の対象にせず、手で消さない） |
| Jev のふるいの比較記録（現行の fix_check と並べて取った Jev の答え） | `tmp/agents/jev-screening-records/`（`tools/review_triage/screening_records.py` が書く。自動では消さない。セッションディレクトリではないので `agent_tmp.py rm` の対象にせず、エージェントは手で消さない。不要になったら利用者が消す） |
| TRPG の書籍の画像の台帳と差し替え依頼の一覧 | `tmp/trpg-rag/<登録名>/`（`.agents/skills/rag-repo-create/scripts/books.py` が作り、取り込みのスキルと共通ツールが書き足す。再開の記録は `tmp/trpg-rag/.setup/` に置く。形式は `.agents/skills/rag-repo-create/references/formats.md`） |
| エージェント間の引き継ぎ | `tmp/docs_draft/claude_handoffs/` |
| Superpowers の Spec / Plan | `docs_draft/superpowers/` |
| PR レビュー結果 | `reviews/<owner>/<repo>/#<PR>-<branch>/`（どのリポジトリの PR も親の main worktree に置く。保存先は pr-review helper が決める。旧配置の `reviews/#<PR>-<branch>/`・`public/reviews/` は移さずに残し、明示したパスでだけ読む。PR 修正ループも同じ場所に保存し、ループ自身の記録は `loop/` に置く） |
| 使い捨ての git worktree とその作業領域 | `/tmp`（pr-review helper のセッション、review-fix-planning の `mktemp -d`、PR 修正ループの runner の出力と所有 worktree `${TMPDIR:-/tmp}/agent-workspace-pr-loop-XXXXXX/`） |
| 消えても困らない中間出力 | `/tmp`、Claude Code の scratchpad |

- `/tmp` 直下に固定名のファイルを作らない。`/tmp` を使う場合も `mktemp -d` などで一意のディレクトリを作り、その中に置く
- `tmp/agents/` のセッションディレクトリは、不要と確認できた時点で作成したスキル自身が消す。削除は「一時ファイル・ディレクトリの削除」のガード手順（`agent_tmp.py rm`）を使う。消せなかったものは最終報告に完全パスを書く。`tmp/agents/` 以外の `tmp/` 直下（人の置いたファイルを含む）には、上の表の用途で読み書きする場合を除いて触らない
- `tmp/trpg-rag/<登録名>/` は作り直せない作業の記録なので、エージェントは消さず、`agent_tmp.py rm` の対象にもしない。消してよいのは、全書籍の取り込みが終わり、差し替え依頼に `open`・`requested`・`received` が残っていないことを利用者が確かめた後で、利用者が消す。対応する `.setup/` の記録も同じ時点で消してよい
- `/tmp` の既存残骸は `.devcontainer/cleanup-workspace.bash` が安全条件付きで片付ける

## Git・PR・リリース

- ローカルに `main` を作らず、`origin/main` を正とする
- 対象リポジトリ（上記の分担を参照）の `origin/main` 向けの変更は、最新の `origin/main` から feature branch の worktree を作り、PR で取り込む。`main` へ commit しない
- ユーザの指示なしに commit しない。ただし `.claude/worktrees/` または `/tmp/` 配下の worktree branch では commit と PR 作成を許可する
- `superpowers:executing-plans` または `superpowers:subagent-driven-development` で更新するときは、worktree で commit し、PR まで作成する
- route check が `kind=workspace`（`usaturn/agent-workspace`）の PR 新規作成・本文更新は、Issue 経由・Issue 無しの直接作成とも `pr-authoring`（`.agents/skills/pr-authoring/SKILL.md`）を使い、`.agents/pr-format.md` の render/check を通した本文を既存の公開手順へ渡す。登録プロジェクトには適用せず、そのプロジェクトの既存手順に従う。公開権限・競合確認・検証・マージ条件は変えない
- `projects.toml` で `ci_required = false` の登録先は CI の確認が不要。`ci_required = true` の登録先は、PR の最新 HEAD で公開 CI の成功を確かめる。`required_checks` がある場合は「PR の検証」に従う（`version-export` の CI green ゲートを含む）
- CI 移行の親 Issue #1525 の子は、その子が CI を再開・追加する対象が本体・`hand-deck-world01`・`hand-deck-kit01`・`reso-world-slum`・`reso-world-sensoji` のいずれかで、Actions が無効な場合に限り、`gh api` で Actions を有効化してよい。また、`repo-register` で登録を完了した公開リポジトリで CI の採用を依頼され、対象の workflow を追加する PR が作成済みなら、同スキルの登録後の手順に従い、そのリポジトリの Actions を有効化してよい。いずれも有効化の前後に対象リポジトリの `actions/permissions` を取得して記録する。
- デプロイとプロビジョニングは人間が行う。例外として、`projects.toml` で `release = true` の登録先を `version-export` でリリースする場合に限り、そのリポジトリとワークスペースでの PR マージ、そのリポジトリへの push・`v*` タグ push・GitHub Release 作成を許可する。また、`repo-create` スキルの手順で usaturn 配下に新しいリポジトリを作る場合に限り、リポジトリの作成・Actions の無効化・初回 commit の `main` への push を許可する
- `repo-register` スキル（`.agents/skills/repo-register/SKILL.md`）が作った登録の PR に限り、PR の差分が `projects.toml` の登録の 1 節と `.agents/projects/<name>.md` の 1 ファイルだけで、取り込み先の `[workspace].local_verify` があればその head で成功し、登録 PR の同じ最新 HEAD で `[workspace].required_checks` の全項目が成功したときは、同スキルが `main` をその head へ fast-forward で進めて PR をマージし、main worktree を `origin/main` へ更新して `prepare <name>` を実行してよい。条件を満たさなければマージせず、PR の URL を報告して止まる。ほかの PR のマージ、既存の登録の変更には広げない。

## Claude Code のシェルコマンド

- Claude Code では Read/Edit 等のファイルツールと、cwd・対象を明示した単一 argv を優先する。複数操作が不可欠な場合だけ用途を限定した helper を使う。汎用 interpreter の包括許可や、拒否された操作の別経路での実行はしない。既存の承認・sandbox・削除・秘密検査のガードを維持する。詳細は `.agents/claude-shell-commands.md`。

## 開発と検証

- リポジトリ内の Python ツールは `uv` で実行する
- uv で使う・入れる Python は 3.14 以上にする。3.14 未満で互換性を確かめる必要がある場合だけ、`.devcontainer/README.md` の「3.14 未満で互換性を確認する場合」に従い、`UV_PYTHON_INSTALL_DIR` と `UV_CACHE_DIR` を一時ディレクトリに隔離してワンショットで実行し、確認後に削除する。通常環境に旧版を残さず、旧版でリポジトリの helper を起動しない
- 永続シェルで `export HOME=...` しない。一時ホームが必要な検証は `env HOME="$tmpdir" ...` のワンショットに限る
- Gitleaks は Dev Container の作成・リビルド時に `.devcontainer/install-gitleaks.bash` が最新の正式リリースを SHA-256 で照合して導入する。投稿や push 前の検査には導入済みのものを使う

## 一時ファイル・ディレクトリの削除

エージェントがシェルでファイル・ディレクトリを消すときは、`rm` ではなく `gomi` を使う。消したものはゴミ箱（`~/.local/share/Trash`）に移り、`gomi -b` で戻せる。この規則はサブエージェントが実行するコマンドにも適用すること。

削除対象にシェル変数を使う場合は、各変数に `${VAR:?}` 形式の空値ガードを付け、パス全体を引用すること。

例: `gomi -- "${T:?}/${n:?}"`

- `gomi` は `rm` と違い、`-i` で確認せず、`-r` が無くてもディレクトリを中身ごと移す。`rm` の歯止めに頼らず、消す対象（ファイルかディレクトリか、どのパスか）を確かめてから実行する
- ゴミ箱から戻せることを、削除前の照合や利用者への確認を省く理由にしない。ゴミ箱はコンテナの再構築で消える。スキルや文書が `rm`・`rm -rf` で消さないと定めた対象は、`gomi` でも消さない
- 以下で認める `git rm` や対象外の後片付けに該当しない場合、`gomi` が無い、または実行に失敗しても、`rm` やほかの削除手段に切り替えず、消さずに残してパスと理由を報告する
- 追跡しているファイルを変更として削除するときは、`git rm` を `-f` を付けずに使ってよい。未コミットの変更があって Git が拒否したら、止めて報告する
- ゴミ箱を空にする操作（`gomi --prune`）は取り消せないので、エージェントは実行しない。利用者が行う
- 対象外: commit するスクリプト・CI・`.devcontainer/cleanup-workspace.bash` の `rm`、スキルに定義した helper の関数の本文、自分で `mktemp -d` で作った一時ディレクトリの後片付け（作成時に記録したパスに空値ガードを付けて消す。例: `rm -rf -- "${T:?}"`）、`tmp/agents/` のセッションディレクトリ（下の `agent_tmp.py rm` を使う）、`git worktree remove`、空ディレクトリの `rmdir`
- agent-runner が起動した担当など、書き込みの範囲を指示された担当は `gomi` を使わない。ゴミ箱の中身・設定・ログが、指示された範囲の外の HOME に書き込まれるためである。許可された範囲では、追跡しているファイルは `-f` を付けずに `git rm` で、自分で作った一時ファイル・ディレクトリは作成時に記録したパスに空値ガードを付けて `rm` で消す。それ以外は消さずに残して報告する
- この規則は `rm` の置き換えであり、`git clean` など `rm` 以外の削除手段の扱いは変えず、使ってよい範囲を広げるものではない

空値ガードは、非空だが誤った削除先を拒否しない。`tmp/agents/` のセッションディレクトリの再帰削除は、作成時に記録した絶対パスをそのまま `agent_tmp.py` のガードに渡す。手書きの `rm -rf` でセッションディレクトリを消さない。

例: uv run --no-project python .agents/scripts/agent_tmp.py rm "${SESSION:?}"

ガードは削除前に、対象が `mkdir` の作ったセッションディレクトリの形（`tmp/agents/` 直下・`<topic>.<ランダム接尾辞>`・物理パスで解決・エントリ自体は symlink でない）と一致すること、対象の中（どの深さでも）に親リポジトリまたは clone のある登録プロジェクトの git worktree の登録が無いことを照合し、`/`・HOME 自身・HOME の祖先を拒否する。複数のパスを渡す場合は、すべてを検証してから削除を始める。登録が見つかったときは何も消さずに止まるので、先に登録を外す。実体のある登録は `git worktree remove` で外す。実体の無い（`prunable`）登録は、本体が別の場所へ移動していないかを所有者が確かめ、移動していれば `git -C <repo> worktree repair <移動先>` で接続を戻し、消えていれば `git -C <repo> worktree remove <path>` でその登録だけを外す。対象を限定しない `git worktree prune` は関係の無い登録も消すので使わない。空ディレクトリの `rmdir` は従来どおり使える。

### 検証前のルート確認

- Agent はワークスペースの checkout から起動し、`repository-ownership` で変更対象を決める。選んだ登録先の作業対象 root へ移って検証する。変更用 worktree は、その登録先の `origin/main` から作成する
- working root で `git rev-parse --show-toplevel` と route check（`which`）の結果を確認する。変更対象と一致しない場合、または登録先が決まらない場合は検証を開始せず、正しい root を確認する

### PR の検証

作業先を照合したら、ワークスペースの `projects.toml` にある対象リポジトリの登録を読む。初回の push、修正後の push、base を取り込んだ後の push に同じ規則を適用する。

| 登録 | push 前に作業 worktree の clean HEAD で行う検証 | PR の公開後 |
|---|---|---|
| `required_checks` がある | `local_verify` がある場合だけ、`tools.workspace.local_verify_argv` が返す argv で実行し、成功した HEAD・argv・終了コードを記録する | 同じ PR の最新 HEAD で登録名のすべてのチェックが成功したことを確かめる |
| `required_checks` がない | 登録の `verify` を実行する。プロファイルは登録先の規則に従う | `ci_required = true` なら従来どおり公開 CI の成功を確かめる |

push に使う SHA は、必要なローカル検証が成功した commit の完全な SHA とする。ローカル工程がない登録では、対象・branch と照合した clean HEAD の完全な SHA を控える。公開時点で CI の結果が出ていない場合は未確認と記録する。HEAD が変わったら新しい HEAD で検証する。上流を向き先とする PR の完了条件は `issue-to-pr` 第 2 章に従う。

現在の本体の登録では、必須チェックは `devenv`。Dev Container に依存する 5 件は `[workspace].local_verify` で実行する。全件をローカルで再現したいときや、CI の失敗を調べるときは、以下の検証入口を使う。

| 変更対象 | 登録 | worktree の基準 | 全件検証の入口 |
|---|---|---|---|
| ワークスペース | `[workspace]` | ワークスペースの `origin/main` | `[workspace]` の `verify`（`./scripts/ci/verify-devenv.sh`） |
| アプリ | `[projects.<name>]` | 登録された clone の `origin/main` | `[projects.<name>]` の `verify`。選び方は `.agents/projects/<name>.md` |

### 環境側の検証

- 本体の全件検証を再現するには、対象の worktree root で `./scripts/ci/verify-devenv.sh` を引数なしで実行する。`tools/devenv` project を使い、`tools/devenv`・`tools/devenv_migration`・`tools/review_triage`・`tools/agent_runner`・`tools/test_support`・`tools/workspace`・`tools/review_eval`・`.agents` の lint・型検査・テストを実行する。CI は `--pytest-workers auto` を付けて pytest を pytest-xdist で並列に実行する。ローカルでも同じ引数で再現でき、引数なしは直列で実行する
- 収集対象や件数の確認には、同じ親 worktree root で次を使う。件数は固定しない。この収集コマンドは検証入口の代わりにはならない

```bash
uv sync --project tools/devenv --locked
uv run --project tools/devenv --no-sync pytest -c tools/devenv/pyproject.toml --rootdir . tools/devenv/tests tools/devenv_migration/tests tools/review_triage/tests tools/agent_runner/tests tools/test_support/tests tools/workspace/tests tools/review_eval/tests .agents --collect-only -q
```

- テストのファイルやディレクトリを指定して実行するときも、同じ root で `-c tools/devenv/pyproject.toml --rootdir .` を付ける。`--rootdir .` が無いと rootdir が `tools/devenv` になり、conftest の fixture が別のディレクトリのテストにも効き、テストのファイルを並べると別の conftest の同名の fixture を受け取る
- ruff・ty を対象のファイルやディレクトリを指定して実行するときも、同じ root で設定ファイルを指定する。ruff の設定は `tools/devenv/pyproject.toml`、ty の設定はルートの `ty.toml` にある。指定しないと別の設定で検査されることがある（ty はカレントディレクトリから設定を探し、見つからなければ既定の設定を使う）。別の設定を使ってもそのことを知らせるエラーや警告は出ない
  - ruff は `check`・`format` のどちらにも `--config tools/devenv/pyproject.toml --force-exclude` を付ける。直すとき（`check --fix`、`--check` なしの `format`）も同じ。`--force-exclude` が無いと、直接渡したファイルには設定の除外（`*.md` など）が効かず、`format` が Markdown の Python コードブロックまで検査する（`--check` が無ければ書き換える）
  - ty は `--config-file ty.toml` と `-c 'src.include = ["**"]'` を付け、Python のファイルかディレクトリを渡す。`-c` は、全件検査の範囲を決める `ty.toml` の `[src].include` を個別実行のときだけ全体に広げる。付けないと、`[src].include` の範囲外のディレクトリ（`scripts/`・`.devcontainer/` など）を渡しても、中のファイルを検査せずに成功する。
    `--force-exclude` は付けない。付けると、ファイルを直接渡しても `[src].include` や `[src].exclude` で絞り込まれ、検査せずに成功することがある。
    eval fixture は `[src].exclude` で検査対象から外れる。ファイルを直接渡した場合も `overrides` で規則の診断は抑えるが、構文エラーは報告する。`.md` ファイルを直接渡すと、無視せず Python として解析し、構文エラーなどを報告する

```bash
uv sync --project tools/devenv --locked
uv run --project tools/devenv --no-sync ruff check --config tools/devenv/pyproject.toml --force-exclude <対象>
uv run --project tools/devenv --no-sync ruff format --check --config tools/devenv/pyproject.toml --force-exclude <対象>
uv run --project tools/devenv --no-sync ty check --config-file ty.toml -c 'src.include = ["**"]' <対象>
```

### アプリ側の検証

- 登録された clone から作った worktree の root で「PR の検証」に従う。全件検証には `projects.toml` の `verify` を使う。プロファイルの選び方などは `.agents/projects/<name>.md` に定義する

## 編集前の確認（必須）
- `git status --porcelain` と `git worktree list` を確認する
- ワークスペースの main worktree（`/workspaces/agent-workspace` 直下。detached HEAD の origin/main チェックアウト）と、登録された clone（既定は `projects/<name>`）では編集しない。編集は、対象の登録先の `origin/main` から作った worktree で行う
- 修正は必ず対象リポジトリの `origin/main` 最新から superpowers:using-git-worktrees で worktree を作り、PRまで行う(ユーザの指示なしに commit しないの **例外** である)
- world・item のリポジトリでは、リポジトリごとに 1 つ、消さない制作用の worktree（studio worktree）を `<ワークスペースの main worktree>/.claude/worktrees/studio-<name>` に持つ。`uv run --project <main worktree>/tools/devenv --locked python <main worktree>/.agents/scripts/studio_worktree.py create <name> --branch studio/<topic>` で作り（ロックの理由 `agent-studio: <owner/repo>` と git dir の `agent-studio.json` が印）、消さずに使い続ける。上の「`origin/main` から worktree を作る」の例外である
  - Git に入れない資産（3D モデルなどの元素材、`.resoloop/state`・`flux-state`）はそこに置く。`resoloop diff`・`apply` はそこでだけ、同じ helper の `run --path <studio worktree> --mode diff|apply --apply-file <宣言>` で実行し、`resoloop` を直接実行しない（`run` が場所・印・所有 state を確かめ、確かめた state を `--state` に渡して起動する）
  - 変更は studio worktree の branch から PR で取り込む。PR がマージされたら worktree を残し、`git -C <studio> status --porcelain --untracked-files=no` が空であることを確かめてから、`git -C <studio> fetch origin main && git -C <studio> switch --no-overwrite-ignore -c studio/<次の topic> origin/main` で次の branch へ切り替える（切り替え先が追跡するパスと ignored のファイルが重なれば Git が止まるので、人がパスを整理する）
  - 資産と state を使わない変更（文書・手順・設定）は、従来どおり Issue ごとの worktree で行う。登録された clone は編集しない
  - 新しい所有キーの初回の apply の前だけ `bind-state --initial --apply-file <宣言>` を使う。`check`・`run` が止めたときは、state を写したり印・台帳を手で書き直したりして通さず、利用者に報告する。復旧は、利用者が Resonite 側を確かめた後に `bind-state` で行う: state が残っていて Resonite 側と対応するなら `--accept-current`、初回の apply が state を書かずに失敗し Resonite 側に何も作られていないなら `--initial`、それ以外は Resonite 側のそのキーの物体を消してから `--reset-after-cleanup`（残っている state は名前を変えて残る）。別の checkout の `.resoloop/agent-studio-owner.json`（`.resoloop/` を写したもの）が見つかったときは、写したものを利用者が取り除いてから復旧する

### 静的 lint の自動修正

以下は、`projects.toml` に登録したプロジェクトの `verify` に適用する。

- 選択した `verify.sh` プロファイルの静的 lint が失敗し、対象が1〜2ファイルの機械的かつ挙動を変えない修正である場合だけ、その場で autofix する。適用前後の diff を確認する
- F401 は、副作用 import（プラグインの登録など）を消していないと確認できた場合だけ autofix する。リポジトリ固有の例は `.agents/projects/<name>.md` にある
- 意味を変える修正、ty の型エラー、pytest の失敗は autofix せず停止して報告する
- 再開時は、その時点で選択した `verify.sh` プロファイルの実際のステップ順に従い、未実行のステップを省略しない
- 合格済みステップを再利用できるのは、同一 SHA・同一入力で、autofix 対象以外に差分がないと示せる場合だけ。後段で失敗しても、この条件を満たしていれば合格済みの pytest は再実行しない

## エージェント運用

- 長時間コマンド、検証、バックグラウンド処理、サブエージェントの完了・生存・進捗を監視するときは `monitoring-long-tasks` を使う。監視手順はこのスキルの SKILL.md に定義する。各ランタイムでどのツールを使うかは `.agents/monitoring-runtimes.md` を参照する

### SDD 実行運用

- Plan に contingency 節を設ける。最初の RED で実環境の出力形式や API 挙動が前提と異なる場合は、仕様の意味を保つ最小限の修正を ledger に記録して継続する。仕様の意味を変える場合だけ Ruling を求める
- Plan に「実行予算」節を設け、Issue 全体の能動時間の予算、phase の目安、worker の期限・予約枠・無進捗の打ち切り、失敗の種類ごとの再試行の上限、checkpoint の時点、縮小・切り出し・方法変更の候補を書く。時間の数え方と checkpoint での判断は `.agents/execution-budget.md` に定義する
- 開発中は変更に関連するテストと静的チェック（ruff / ty）を実行する。ワークスペースの変更では、「環境側の検証」のとおり設定ファイルを指定する。最終 Task では「PR の検証」に従い、push 前のローカル工程と公開後の同じ HEAD の CI を確認する
- 実装サブエージェントはテスト、lint、回帰を同期実行し、完了を待ってからターンを終える。`monitoring-long-tasks` の監視ルールは controller が長時間タスクを監視するためのものであり、実装サブエージェント内部の待ちをバックグラウンド化する根拠にしない
- controller は `monitoring-long-tasks` の終了条件が成立するまでターンを保持し、stall ポーリングを担当する。完了通知は harness の終了コード付きプロセス終了通知を指し、成果物やサブエージェントの結果通知とは区別する。これは対象停止の判定材料であり、対象の実行中にターンを終える根拠にしない。ただし `monitoring-long-tasks` の「事前宣言した打ち切り」の対象に限り、宣言した条件で止めてよく、停止確認不能のときは対象・停止状態・残存パスを報告してターンを終えてよい。`TaskOutput(block=true)` の raw dump は読まず、途中経過は出力ファイルを必要な範囲だけ読む
- 各担当は着手から成果提出までの所要時間と主要 Task 別の内訳を作業報告に記録する
- Plan の各 Task に、テストの要否と理由を書く。要否は「テストの採用基準」で決め、テストを書かない Task には代わりの確認を書く
- Plan に「受け入れ基準」節を設け、動作環境・受け付けるべき実入力・防御範囲の 3 つを書く。動作環境の例は登録された clone（`projects/<name>`）がまだ無いワークスペースの main worktree、`.venv` の無い worktree、`.devcontainer/agent-runner.toml` の既定の役割割り当て。実入力の例は改行や非 ASCII を含む複数行の自由記述。防御範囲には、対象にする条件と、対象にしない反例・設定の両方を書く。受け入れ基準のうち、テストの採用基準で書くテストに当たる条件だけを実装の前にテストにし、実環境の形をした共有 fixture は `tools/test_support` を使う
- 実装担当とタスクレビュー担当の brief には同じ受け入れ基準を写し、レビュー担当にだけ計画全体や Spec を追加で渡して基準をずらさない。タスクレビューは、実装が brief の指定どおりかだけでなく、指定された文言・条件そのものが受け入れ基準の意図に合っているかも照合する
- 防御範囲の外の反例や Plan の文面と食い違う指摘は、修正ループに入れる前に controller が Plan の文面と突き合わせて裁定し、採否と理由を ledger に記録する
- controller はレビュアーの指摘を原文のまま実装担当へ渡し、要約・言い換え・修正手段の指定を書き足さない
- レビュー指摘への修正は欠陥クラス単位で行う。指摘された欠陥と同じ規則・関数・パターンを使う箇所をすべて列挙し、まとめて直すか、直さない箇所と理由を記録する
- 最後の全体レビューでは、具体的な疑いのある指摘に限り、範囲を絞ったテストや最小再現の実行をレビュー担当に認める。レビュー担当を分けるときは、指摘箇所ではなく入力 → 保存 → 検証の流れを通して追う担当で割る
- Plan が完成したら、連続実行の指示がある場合でも、受け入れ基準・防御範囲・動作環境の 3 点を利用者に提示して確認を得てから実装に進む。ただし `issue-to-pr` スキルで着手した run ではこの確認を省略し、同スキルの停止条件だけで止まる

## 環境

Windows 11 の WSL2（Gentoo Linux）上で Docker を動かし、Ubuntu 26.04 LTS の Dev Container を使用する。

## 最新ドキュメントの取得

- ライブラリ、フレームワーク、SDK、API、CLI、クラウドサービスの仕様は、`find-docs` スキルの手順で Context7 CLI（`ctx7`）を使って確認する。リファクタリング、ビジネスロジック、コードレビューには使わない
- `ctx7` は、セットアップが入れた最新版（`.devcontainer/install_beforehand.bash` が `ctx7@latest` を入れ、利用者が zsh の `update` で更新する）を直接実行する。ユーザが `/org/project` 形式の ID を示していない場合は、`ctx7 library <name> "<query>"` で ID を解決してから、`ctx7 docs <id> "<query>"` を実行する
- `npx ctx7`・Context7 の MCP Server・Pi の Context7 拡張に切り替えない。`ctx7` が無いときは、その旨とセットアップの手順（`.devcontainer/README.md` の「Context7 CLI（ctx7）」）を伝えて止まる。`ctx7` の更新の案内（`Update available`）が出ても自分では更新せず（`ctx7 upgrade`・`npm install -g`・zsh の `update` を実行しない）、今の版で続ける
- ユーザの質問を具体的な query にし、機密情報を含めない。1件につき3回までとし、指定バージョンがある場合は返された version ID を使う
- quota error の場合はその旨を伝え、`CONTEXT7_API_KEY` の設定または `ctx7 login` を案内する。黙って別情報へ切り替えない

## XRift

- XRift のワールド・アイテム・関連ツールは、独立したリポジトリとして `projects.toml` に登録し、ほかのプロジェクトと同じく扱う。エージェントはワークスペースの checkout から起動する
- `xrift login` は利用者が行う。`xrift upload` は利用者が対象を指定したときだけ行う（upload の後は XRift の審査を経て公開まで進む）
- 詳細（導入・ポート・ホストでの確認・check と upload と公開の区別・移植の記録）は `.devcontainer/README.md` の XRift の節、リポジトリごとの手順は `.agents/projects/<name>.md` に書く

## スキルの置き場所

- スキルの本体は `.agents/skills/<name>/` に 1 つだけ置き、日本語で書く（frontmatter の `description` を含む）。コードブロック・識別子・コマンド・パスは原文のまま書く
- `.claude/skills/<name>` は `../../.agents/skills/<name>` への相対シンボリックリンクにする。Claude Code は `.claude/skills/` しか読まない
- `.devin/skills` などランタイム専用の置き場所に写しを置かない。Pi・Codex・Devin は `.agents/skills` を読む。Devin・Cursor CLI は `.claude/skills` も読むが、リンクなので同じ実体である。Devin はリンクを 1 件にまとめ、`/agents:<name>` のような接頭辞を付けない
- `.pi/settings.json` の `skills` に、このリポジトリのスキルを足さない
- ランタイムによって違う部分は、同じ `SKILL.md` の中で「ランタイムごとの違い」節に分けて書く。frontmatter はランタイム固有のキー（Devin の `subagent` など）を併記し、その意味を同じ節に書く。`allowed-tools` は Claude Code と Devin が読むが、どちらも一覧のツールを許可の確認なしで実行するだけで、使えるツールを制限しない
- スキルのテストは `.agents/skills/<name>/` の実体のパスだけを読む。置き場所は `.agents/tests/test_skill_layout.py` がすべてのスキルについて検査する
- eval 用の架空のプロジェクトは `evals/fixtures/` に置く。外してあるのは ty の対象からだけで（`ty.toml` の `exclude`）、ruff と pytest の収集の対象には残るため、`test_*.py` や ruff を通らない Python を置かない
- 例外: XRift 公式スキル（`xrift-world`・`xrift-sdk`・`xrift-public-api`）は、`.devcontainer/install-xrift-skills.bash` が上流（`WebXR-JP/xrift-skills` の既定ブランチ）から `.agents/skills/<name>/` と `.claude/skills/<name>` に取得し、Git で無視する。Dev Container の新規作成・リビルドのたびにその時点の最新版へ更新し、版を固定しない。上流の原文のまま使い、編集・翻訳しない（日本語で書く規則の対象外）。スキルの配置の検査は Git が追跡しているスキルだけを対象にするので、取得物はその対象に入らない
