---
name: review-fix-planning
description: レビュー結果が格納されたディレクトリ（例 `reviews/<owner>/<repo>/#<PR番号>-<ブランチ>/`、親リポジトリの PR 番号 `#番号`、PR の URL）を渡されて、修正計画・対応方針・指摘の取捨選択を求められたときに使う。「レビュー結果を確認して修正計画をたてて」「妥当な指摘だけ拾って直したい」「指摘のどれに対応するか決めたい」「複数モデルのレビューをまとめて」などの依頼が該当する。承認済みの review-fix 作業を実装する／対象ブランチへ反映させる依頼も該当する
allowed-tools: Read, Grep, Glob, Skill, Bash(git *), Bash(gh *), Bash(mktemp *), Bash(rm *), Bash(test *), Bash(uv run *), Bash(./scripts/ci/*), Write(docs_draft/superpowers/**), Edit(docs_draft/superpowers/**), Write(tmp/agents/**), Edit(tmp/agents/**), Write(reviews/*/*/*/verified/**), Edit(reviews/*/*/*/verified/**), Write(reviews/*/verified/**), Edit(reviews/*/verified/**), Write(public/reviews/*/verified/**), Edit(public/reviews/*/verified/**), Bash(mv *), Bash(sha256sum *), Agent
---

# レビュー指摘の選別と修正計画

複数モデルのレビュー結果から、**現行 HEAD でまだ生きている指摘**を選び、指摘ごとに**この PR で直すか**を決め、Spec と承認を経て修正計画にする。

**中核原則:**

- レビューは過去の HEAD に対する助言である。現行コードで再現しない指摘は指摘ではない。
- 妥当性と採否は別に決める。妥当な指摘でも、この PR で直すのは「判断の規則」の基準を満たすものだけで、それ以外は理由とともに記録して持ち越す。
- 指摘が 0 件になることは終了条件ではない。巡は「巡の終え方」で終え、どの巡の判断も次の巡のために PR に記録する。

## PR 修正ループの private planning request

`LOOP_CONTEXT_V1=` と controller request / canonical parent main root の両方を含む指示だけがこの private 分岐に入る。この分岐は今の経路のまま: manifest とレビュー成果物を読み、`findings/`・`verified/` は読まず、review-verify も修正の確認も実行しない（Issue #547。loop への組み込みは別の Issue で扱う）。marker が無い standalone planning は以下の承認ゲートを含む従来手順をそのまま使う。

1. controller が提示した `python -m tools.herdr_pr_review.loop_worker request-inspect --request "$REQUEST" --main-root "$MAIN_ROOT"` を含む完全な `uv run ...` command を最初に実行する。成功 JSON の role=`planner` と run/round/phase/repository/PR/HEAD を marker・依頼と照合する。不一致、stale、所有者検証失敗なら停止し、レビューdirectoryの探索や user approval で代替しない。
   - 成功 JSON の `repository_root` と `context.head_sha` を使い、指摘の根拠となる各 source/test を COMMITTED（コミット済み）対象コードから読む。各対象 path ごとに、値を埋めた次の 1 行の command で読む。変数代入や複数行の command にしない。reviewer の助言だけで採否を決めない:

     ```bash
     git -C '<request-inspect の repository_root>' show '<request-inspect の context.head_sha>:<finding が指す repository 相対パス>'
     ```

     Never read source/test under verification from working-tree files. 利用者の primary files を編集しない。挙動再現が必要な場合だけ、HEAD が同じと確認できる controller-owned registered repro worktree を使う。所有・登録・HEAD を確認できない repro workspace は使わず停止する。
2. 確認後、request-inspect が返した `manifest_path` の manifest（当該 round の finding の ID・内容・出典）と、そこから参照される当該 round のレビュー成果物だけを使う。全 finding を manifest の順序・ID・source のまま一つずつ分類し、`reason` に元分類の根拠、`decision_reason` に採否の理由を残す。古い review files、別モデルの結果、current request に無い ID を足さない。
   - 採否は下記の「判断の規則」で決める。元分類 `fix` にしてよいのは基準 `H` か `D1` を満たす finding だけで、`decision_reason` の先頭に `H:` か `D1:` を書く。`D1:` では、reviewer の `content` にある再現の記録（コマンド・場所・条件・結果）、利用経路、結果の種類、PR 起因の 4 条件を確かめた結果を書く。「安全性の再評価」で High にした finding は、`H` で「対応する」にした finding だけ（元分類 `fix`）`H: 安全性 <項目の番号>:` で始め、レビューの重大度と、示した経路（入口・入力・環境・渡る先や書き換える先）を書く。既存の問題として `skip` にするものは `H:` で始めない。
   - 元分類 `hold` は「判断の規則」の判断保留の範囲（PR 起因の、数行で除ける潜在バグ）だけにする。`hold_action=fix` で Fix になるため、対応しない・解消済み・検証未完了を `hold` にしない。
   - 成立すれば `H` か `D1` になるのに必要な確認が終わらない finding があれば、分類を作らず、下記の `fail` を `--reason '確認不足: <ID>: <足りない確認>'` で一度だけ実行して停止する（loop の入力には検証未完了の分類が無い）。
   - loop はまだ判断の記録を読み書きしないので、前の巡の判断の引き継ぎと状況コメントの投稿はしない（引き継ぎは別 Issue の対応まで行わない）。
3. Controller request が指定する input JSON は `{"schema_version":1,"findings":[...]}`。各 finding は必ず `id`、`original_disposition` (`resolved` / `fix` / `hold` / `skip`)、`reason`、`decision_reason` を含める。入力キーはこの 4 つと下記の Fix details（`fix_approach`・`change_targets`・`verification`・`verification_argv`）だけであり、`source` などこれ以外のキーを入力に含めない（出典と内容は helper が manifest から付ける）。元分類が `fix` の指摘と、元分類が `hold` でも有効な `hold_action=fix` により最終 Fix になる指摘は、どちらも安全で具体的な `fix_approach`、`change_targets`、`verification`、`verification_argv` を必須とする。`change_targets` は repository 相対パスの配列、`verification` は検証内容を説明する文字列、`verification_argv` は argv 配列の配列とし shell string にしない。対象や関連検証を COMMITTED 対象コードから具体化できない、または安全な検証 command を定義できない場合は、詳細を作り上げず STOP する。最終 disposition が Fix でない指摘に実装 details を付けない。`final_disposition` や Spec path を作らず、Hold 変換と Spec 生成は helper に任せる。
4. incoming path に直接 Write/Edit せず、controller が提示した request-bound `input-write` command に shell-safe に single-quote した JSON の here-string で JSON を標準入力から渡す。input-write は完全な JSON で一度だけ実行する。既存の入力は上書きできないため、拒否されたら再実行せず停止する。stale / invalid / escaping request の拒否は helper に任せ、拒否されたら停止する。その後、controller が提示した `plan-complete --request ... --main-root ... --findings ...` を一度実行する。helper が current manifest coverage / finding order / schema / Hold policy を再検証し、canonical `docs_draft/superpowers/` Spec と typed plan を保存する。結果を controller へ返したら終了する。安全な Fix や検証を定義できない、request-inspect が一致しない、input-write が拒否したなど、成果を作らずに停止するときは、controller が提示した `fail --request ... --main-root ... --reason '<一行の理由>'` を一度だけ実行してから停止する。plan-complete が拒否した場合も、入力を作り直さず再実行もせずに同じ `fail` を一度だけ実行して停止する。helper が既に失敗結果を記録していれば `fail` は拒否されるので、それ以上何もしない。
5. この分岐は自動実装ループが明示的に許可した private phase であり、standalone の「Spec 提示後にユーザ承認まで待つ」手順を適用しない。ただし planner 自身はコードを編集せず commit/push も行わない。採用された Fix を実装するのは別の controller 起動 executor だけである。

## 第1引数の解決

第1引数は、レビューディレクトリのパス、PR 番号（`#<番号>` か `<番号>`。親リポジトリの `origin` の PR）、PR の URL（そのリポジトリの PR）のどれか。手順に入る前に、第1引数（前後の空白を除く）を `ARG` に入れ、親の checkout から次で解決する:

```bash
TOPLEVEL="$(git rev-parse --show-toplevel)"
TARGET_JSON=$(uv run --no-project python "$TOPLEVEL/.agents/scripts/review_target.py" review-dir "$ARG" --for-planning)
```

- **オーナー:** 扱うのは `usaturn` 配下のリポジトリの PR だけである。それ以外のオーナーでは、helper が GitHub に照会する前に終了コード 10 で止まる。対象外と報告して止まり、保存済みレビューも読まず、リポジトリにも触れない。
- 番号・PR の URL では、PR のリポジトリの `<親の main worktree>/reviews/<owner>/<repo>/` の直下にあるディレクトリのうち、名前が `#<番号>-` で開始されるもの（`#<番号>` の直後にハイフンが続くもの。例 `reviews/usaturn/maatlog-poc/#300-fix-issue-299-pr-review-budget/`）だけを見る。別のリポジトリのディレクトリを横断しない。
- 1 件だけ一致したら、そのディレクトリをレビューディレクトリとする。
- 0 件なら、PR は存在するが保存済みレビューが無いと報告して停止する（終了コード 8）。同じ PR の旧配置のディレクトリ（親は `reviews/#<番号>-*`、`usaturn/maatlog` は `public/reviews/#<番号>-*`）があれば、メッセージにそのパスが出る。使うのはユーザがそのパスを渡したときだけにする。保存済みレビューが無いことを理由に、新規レビューや修正を始めない。
- 複数一致したら、候補の完全パスを列挙して停止し、パスでの指定を求める（終了コード 9）。
- パスは従来どおりレビューディレクトリとして扱う。helper はパスの形（`reviews/<owner>/<repo>/#<番号>-*`、旧配置の `reviews/#<番号>-*`・`public/reviews/#<番号>-*`）か `findings/*.json` の `pr` から PR を決め、ディレクトリ名を PR の head ブランチと照合する。PR を安全に決められなければ停止する（終了コード 11）。
- 終了コード 3〜7（PR が無い、リポジトリが無いかアクセス権が無い、認証、API の失敗、親の checkout を使えない）は、標準エラーを報告して停止する。照会の失敗を「PR が存在しない」と扱わない。
- JSON から `REVIEW_DIR`（`.review_dir`）、`PR_REPO`（`.repository`）、`PR_NUMBER`（`.number`）、`PR_URL`（`.url`）、`TARGET_REPO_ROOT`（`.target_root`）を取り出す。ディレクトリ名からリポジトリを自分で推測しない。`TARGET_REPO_ROOT` は、`usaturn/maatlog-poc` なら親の toplevel、`usaturn/maatlog` なら検証済みの `public/` checkout、それ以外の `usaturn` のリポジトリなら `null`（手順 3 と「実装後」で一時 clone を作る）。

## 手順

依頼が承認済み Spec の実装完了／PR への反映のみで、新しい選別を求めていないなら、手順 1–7 を再実行しない。レビュー対象のブランチ／PR を `git` / `gh` で確認してから **実装後** の反映手順だけを実行する。

それ以外は、各項目を TodoWrite のタスクにしてから開始する。

1. **範囲と席を固定する** — 解決したレビューディレクトリの直下にあるレビューファイル（`<model>.md`）をすべて読む。サブディレクトリの `findings/`（候補一覧）と `verified/`（確認済みの一覧）は席として数えない（形式は `.agents/review-findings.md`）。レビュー成果物は gitignore 対象で未コミットのことがある（本リポジトリの `reviews/` がそうである）が、指定ディレクトリ内であれば Git の追跡状態にかかわらず正規の入力である。レビューファイルごとに席を記録する: ファイル名、`- レビュアー:` の行のモデルとランタイム（行の無い旧形式はファイル名・ランタイム `unknown`・その理由）、`## Review history` の最後の行の HEAD と Mode、Merge recommendation。複数世代の HEAD が混在するのが普通である。
2. **現行 HEAD と前の判断を特定する** — レビュー対象のブランチ／PR の現在の先端を `git` / `gh` で確認する。対象 PR のリポジトリは「第1引数の解決」で決まっている: `PR_REPO` はその `owner/name`、`PR_URL` で `gh` の呼び出しをその PR に固定し、Git の操作は `TARGET_REPO_ROOT` で行う。`upsert_pr_comment.py` などのスキル helper は親リポジトリにだけ存在するため、`$TARGET_REPO_ROOT` ではなく `$TOPLEVEL` から解決する。続けて、PR に記録済みの判断を読む（`references/round-records.md` の 1 節）:

   ```bash
   gh api --paginate --slurp "repos/$PR_REPO/issues/$PR_NUMBER/comments" \
     | uv run --no-project python "$TOPLEVEL/.agents/scripts/review_records.py" fold --repo "$PR_REPO" --pr "$PR_NUMBER"
   ```

   失敗したら、判断を引き継げないので停止し、コメント ID と問題を報告する。この巡の番号は、記録済みの巡の最大の番号 + 1（記録が無ければ 1）。この巡のレビュー対象 HEAD は、この巡で再実行した席がレビューした HEAD である。Review history の最後の HEAD が古い席は古い席として扱う: その Approve は現行 HEAD の承認ではなく、判断済みの指摘は引き継ぎ、未判断の指摘だけを検証する。
3. **各指摘を現行 HEAD の「コミット済み」内容で、確認済みの一覧を通して検証する** — 全席の候補は `review-verify` スキルが確かめ、`verified/<HEAD 先頭 12 文字>.json`（`mode: cycle`。形式は `.agents/review-findings.md`）に書く。次のどれかに当たるときは、このセッションで planner 自身が review-verify を実行する（直列のサブエージェントを増やさない）: 現行 HEAD の `verified/<HEAD 先頭 12 文字>.json` が無い／`uv run --no-project python "$TOPLEVEL/.agents/scripts/review_findings.py" validate` に通らない／一覧の `inputs` が、この巡で再実行した席のレビューファイルと一致しない／一覧のファイルが、現行 HEAD のレビューファイルより古い（一覧を作った後にレビューが追加・更新された）。実行し直した一覧は古い一覧と置き換える。そのうえで判定を読む:

   - `confirmed` → 「判断の規則」に進める。再現は確認担当のもので、D1 の記録では `reproduced_by: verifier` とし、その再現を `d1.reproduction` に写す。D1 の条件 1 に使えるのは、確認担当が挙動を実行した再現だけである（コードや文書を読んだだけの記録は再現ではない）。
   - `not_reproduced` → 解消済み（根拠は一覧から引用する）。
   - `unverified` → 採否がその確認で変わるなら検証未完了、成立しても「対応しない」なら「対応しない」（「検証未完了」の節）。

   一覧には、規則に必要な事実（base と比べた PR との関係、別の入力、条件を述べる箇所、安全性の経路）がある。D1 の条件 2・3、重大度、採否は planner が決める。一覧に無い確認が判断に要るときは、planner が同じ方法で確かめる: `git show <HEAD>:<path>` で読む。指摘された path の `REVIEWED_HEAD` にある committed source/test blob は検証根拠として許可する。挙動の確認は、path と reviewed HEAD を別引数にした隔離 worktree で再現する:

   `TARGET_REPO_ROOT` が `null` のときは、`$REPRO_ROOT` を作った直後（`worktree add` の前）に一時 clone を作って使う。後片付けで `$REPRO_ROOT` と一緒に消える:

   ```bash
   uv run --no-project python "$TOPLEVEL/.agents/scripts/review_target.py" clone --target "$TARGET_JSON" --dest "$REPRO_ROOT/repo"
   TARGET_REPO_ROOT="$REPRO_ROOT/repo"
   ```

   ```bash
   REPRO_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/review-fix-planning.XXXXXX")"
   WT="$REPRO_ROOT/worktree"
   git -C "$TARGET_REPO_ROOT" worktree add --detach "$WT" "$REVIEWED_HEAD"
   test "$(git -C "$WT" rev-parse HEAD)" = "$(git -C "$TARGET_REPO_ROOT" rev-parse "$REVIEWED_HEAD^{commit}")"
   ```

   `WT` はメイン checkout 外の一意な一時 path とする。SHA が一致しなければその worktree を根拠に使わず停止する。再現しないものは「解消済み」に落とす。

   あわせて、「判断の規則」に必要な事実を指摘ごとに確かめる: base との比較による PR との関係（PR の base との `git merge-base`、そのコードを入れた commit、base で同じ挙動になるか）、再現した指摘の D1 の条件、Fix に向かう指摘の同じ原因の箇所。確認を終えられないときは、その不足を残し、「再現しなかった」に変えない。

   **検証対象の source/test を working tree のファイルから読まない。** 手元の作業ツリーには誰かの未コミット変更が入っていることがあり、「もう直っている」という誤判定を生む。実際にこの誤判定は起きている。これは検証根拠の制約であり、入力であるレビュー成果物の読み取りには適用しない。

   **閉じ込め:** このセッションが検証のために作る一時ファイル（HEAD メモ、ログ、pytest 出力、スクラッチ）はすべて `$REPRO_ROOT` 配下に置く。`${TMPDIR:-/tmp}` 直下へ `review-fix-planning-*`、`review-fix-planning-*.txt`、ハイフン区切り名（`review-fix-planning-wt` / `review-fix-planning-head` / `review-fix-planning-repro-root`）を作らない。そのルートに置いてよいのは `mktemp` が返したディレクトリだけである。`$REPRO_ROOT` は使い捨て worktree の作業領域なので `/tmp` に置く（CLAUDE.md の「コミットしないファイルの置き場所」）。teardown 後も参照する証跡は Spec に転記し、`$REPRO_ROOT` に残さない。

   **teardown（手順 3 の終わり）:** `$WT` を使う検証がすべて終わったら、このセッションの worktree を外し、続けて親ディレクトリを消す。Spec 作成や承認待ちまで残さない。あとで再検証が必要なら新しい `mktemp` を作る。消したディレクトリは再利用しない。

   ```bash
   git -C "$TARGET_REPO_ROOT" worktree remove --force "$WT" && rm -rf -- "$REPRO_ROOT"
   ```

   `worktree remove` が失敗したら親を `rm -rf` しない（git の worktree 登録が欠けたパスを指す）。停止し、`$WT` と `$REPRO_ROOT` の完全パスを報告する。残りは `.devcontainer/cleanup-workspace.bash` に委ねる。`worktree remove` 無しで `rm -rf` だけを組み立てない。
4. **「判断の規則」に従って全指摘を判断する。** 前の判断を引き継ぐ。
5. **`superpowers:brainstorming` を呼ぶ** — 選別結果を持って経路（spike / bounded / architectural）を判定させ、その経路の作法で設計を詰める。
6. **Spec を書く** — 経路に関わらず必ず書く（下記「Spec は経路に関わらず必須」）。
7. **巡を終える** — 「巡の終え方」で巡の結果を決める。
   - 対応する・判断保留が残る → 承認を得て停止する: Spec を提示し、ユーザが明示的に「進めて」と言うまで実装に入らない（`awaiting_approval`。この時点の状況コメントの投稿は任意）。実装が終わったら **実装後** に従う。
   - `no_fix_needed` か `stopped_` で始まる結果 → この巡の状況コメントをいま投稿し（必須）、終える。承認する対象が無いので、実装の承認待ちにも空の commit にも進まない。

## 実装後

この節は、ユーザが Spec を明示承認し、対応する項目を実装し終えたあとだけ実行する。計画は手順 7 で止まる。後続の依頼が、その承認済み実装を PR に反映するだけの場合もこの節を実行する。実装に入ったら、下記の手順の各段をタスクにする。

**PR への反映 — この順で行う:**

1. PR の head が、計画を作った HEAD のままか確かめる。変わっていたら、変わった範囲を Spec と照らして確かめ直してから進む。確かめられなければ止まる。
2. **実装に関連したテスト** だけを走らせる。Spec の各「対応する」項目に書いた検証方法、変更ファイルをカバーするテスト、今回の Fix で追加したテスト。
3. push の前に、採用した変更に関係する観点だけを自己チェックし、結果を Spec に書く: 宣言した前提を満たさないときに意図した位置で止まるか／途中の手順が失敗したときに誤った対象へ続けないか／同じ種類の修正漏れや、複数箇所の記載の食い違いが無いか／採用していない指摘・機能追加・無関係な改善が混ざっていないか。
4. 失敗したら直す。commit しない。
5. `git fetch origin` し、レビュー対象ブランチの先端を確認する。関連テストが通ったら、レビュー対象ブランチ（既存 PR の head）へ commit する。1 巡の修正は原則 1 commit にする（修正の確認で見つかった問題を直す commit は別に足してよい）。`main` ではない。新しい `*-review-fixes` ブランチでもない。既存の commit を書き換えたり force push したりして commit 数を減らさない。
6. **push 前の修正の確認** — 新しいコンテキストの読み取り専用サブエージェント 1 件に、ローカルの commit に対して `review-verify` を `mode: fix_check` で実行させる。`from` は push 済みの PR head、`to` はローカルの HEAD で、作業ディレクトリ（`TARGET_REPO_ROOT`。下の一時 clone ではその clone）・レビューディレクトリ・Fix の ID・確認済みの一覧を渡す。報告された問題は「判断の規則」で判断する。確認担当が新たに見つけた問題（`sources` が空）は、判断の記録で `fix-check#V-<n>@<to 先頭 12 文字>` と参照する（review-records 2.1 節）。push を止めるのは「対応する」になるものだけである。あれば、この巡のうちに直し、関連テストを通し、新しい commit を足して（push 前の commit を書き換えない）、修正の確認をやり直す。2 回目の修正の確認でも「対応する」が残れば push しない: 止まって、残った問題とローカルの commit の場所を報告し、この巡の状況コメントを `outcome: stopped_other`（`stop_reason` に理由）で投稿する。サブエージェントを起動・停止できないランタイムでは planner 自身が修正の確認を行い、そのことを Spec に書く。
7. そのブランチを **既存 PR** へ `git push` する。push の成功を確認する。reject されたら rebase または merge し、関連テストを再走してから再度 push する。新しい PR を開かない。`finishing-a-development-branch` のメニューを出さない。
8. 完了報告の前に、`outcome: fixes_pushed` と push した `commit` で **作業終了前の PR 投稿** を実行する。続けて `verified/<HEAD 先頭 12 文字>.planning.json`（`kind: "planning"`）に、決める・直す・各修正の確認にかかった秒数、修正の確認のファイル、巡の結果、コメント ID を書く。

**親に checkout の無い `usaturn` のリポジトリ**（`TARGET_REPO_ROOT` が `null`）: 承認の後に PR の head ブランチの一時 clone を作り、上の手順をそこで行う。承認の前には作らず、承認を待つ間 clone を持たない。シェル変数は承認待ちをまたいで残らないので、「第1引数の解決」のコマンドをレビューディレクトリのパスで実行し直して `TARGET_JSON` を設定し直す。

```bash
LAND_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/review-fix-planning.XXXXXX")"
uv run --no-project python "$TOPLEVEL/.agents/scripts/review_target.py" clone --target "$TARGET_JSON" --dest "$LAND_ROOT/clone" --checkout-branch
```

`$LAND_ROOT/clone` で commit し、修正の確認には作業ディレクトリとしてそれを渡し、`git -C "$LAND_ROOT/clone" push origin HEAD` で push する。fork からの PR では clone が止まる（終了コード 12）ので、報告して止まる。push とこの巡の状況コメントが成功したら `rm -rf -- "${LAND_ROOT:?}"` で消す。途中で失敗したら消さずに、その完全パスを報告する。

レビュー対象ブランチに open な PR が無いなら、作らず停止して報告する。ユーザが作れと言うまで作らない。コメントの投稿もしない。

**時間:** 調査 → デバッグ → 実装 → レビューを、別々のサブエージェントへ直列に渡さない。サブエージェントに任せるのは、修正の確認（独立性のため）と、互いに独立した「対応する」項目の並行実装だけにする。

**この節が commit / push の常設指示である。** 二度目の「commit」「push」を待たない。「進めて」は実装の承認であり、この手順が PR への反映である。

**commit / push の条件にしないもの:** レビュー対象リポジトリの full verifier（`usaturn/maatlog` では `./scripts/ci/verify.sh full`、`usaturn/maatlog-poc` では `./scripts/ci/verify-devenv.sh`。既存 PR の CI がまだ走る）、スイート全体、`superpowers:verification-before-completion` のフルスイート、`superpowers:finishing-a-development-branch`。

例: Spec の検証が `uv run pytest tests/theme/test_rail.py` —— アプリケーションの変更なので、レビュー対象 PR は `usaturn/maatlog` の #142 で、`TARGET_REPO_ROOT` は検証済み `public/` checkout。そのファイルと、変更した CSS をカバーするテストが通る。`feature/issue-102-author-right-rail` に commit し、`git -C "$TARGET_REPO_ROOT" push origin HEAD` で公開 PR へ反映する。status comment の `PR_REPO` は `usaturn/maatlog`。先に `./scripts/ci/verify.sh full` は走らせない。`feature/issue-102-review-fixes` は開かない。push 後、同じ PR のこの巡の状況コメントを更新する。

親の開発環境 PR も同じ規則が親経路で成立する: `PR_REPO=usaturn/maatlog-poc`、`TARGET_REPO_ROOT` は親の toplevel で、親の full verifier は `./scripts/ci/verify-devenv.sh` であり、これも反映の条件にしない。

## 作業終了前の PR 投稿

この節の目的は後続エージェント・レビュアーへの永続的な記録に限る。次の巡のレビュアーと planner は、このコメントの記録を入力として読む。完了通知待ちの停止（stall）対策ではない。stall は監視側（Monitor / PID）の課題である。

コメントは単体で読めること。PR だけを読む読み手が Spec 無しで判断を理解できるように書く。

**巡ごとに 1 件、その巡の記録を付ける。** 記録は review-records v1（形式は `.agents/review-records.md` の 6〜7 章）。作り方・検査・投稿は `references/round-records.md` に従う。helper が、1 行目にこのエージェントのマーカー `<!-- review-fix-planning:agent:<id> -->`、2 行目に巡のマーカー、末尾に記録のブロックを付ける。planner が書くのは下の本文だけである。ほかの巡のコメントと、ほかのエージェントのコメントは編集しない。

| 巡の結果 | 状況コメント |
| --- | --- |
| `fixes_pushed` | 必須（push の後） |
| `no_fix_needed`・`stopped_` で始まるもの | 必須 |
| `awaiting_approval` | 任意。投稿した場合は、承認・push の後に同じ巡のコメントを更新する |

レビュー対象ブランチに open な PR が無い場合は投稿しない。PR を作ることもしない。チャットで報告して止まる。

**リポジトリ:** レビュー対象 PR を持つ `owner/name` を `PR_REPO` にする。ヘルパーは作業ディレクトリから推測しないため、PR 番号だけで別リポジトリへ投稿されることはない。

**モデル識別子:** ランタイムが提示する正確な識別子を `MODEL_NAME` にする（記録の `planner.model`）。ファイル名や系列名から推測しない。取得できなければ投稿せず確認する。

**コメントは日本語で書く。** 次の3見出しだけをこの順で使う。Spec 全文は貼らない。早期停止では分かる範囲を書き、未実施の節は `未実施` とする。PR への反映のみの依頼でも、承認済み Spec の要旨をレビュー状況と作業判断にまとめる。再検証はしない。追加修正する項目が無く終える巡では「今回の方針で追加修正する項目はない」と書く。対応しないものが残るのに「すべての指摘を解消した」とは書かない。

```markdown
## review-fix-planning（<MODEL_NAME>）

対象 PR: #<N>（`<branch>`） / 巡: <n> / レビュー対象 HEAD: `<sha>` / 現行 HEAD: `<sha>`

### レビュー状況
- 席構成: 表（レビューファイル・モデル・ランタイム・レビュー HEAD・Mode・この巡で再実行・Merge recommendation）
- 入力から外したファイルと理由（この巡で再実行されていない席など）
- 前の巡の判断: N 件（巡 <n> まで）
- 分類: 解消済み N / 対応する N / 判断保留 N / 対応しない N / 検証未完了 N（計 N。うち引き継ぎ N）

### 作業判断
- 対応する: 判断 ID（`@<検出時 HEAD>` まで）— 基準（H / D1 / N）— 一行
- 判断保留: あるなら一行。ユーザが選んだ結果
- 対応しない: 全件を判断 ID・一行の理由・見直す条件で記載する（件数要約のみにしない。引き継いだものは「（引き継ぎ）」、持ち越し先があれば書く）
- 解消済み: 件数と代表根拠
- 検証未完了: 件数と足りない確認
- 同種箇所の確認: Fix ごとの範囲と結果
- 要確認: 既存の Critical / High があれば、影響と持ち越し先（人による確認が必要）

### 作業結果
- このターン: 計画のみ | push 済み | 途中停止
- Spec: `<path>`（gitignore 対象でローカルにしか無い）または未作成
- commit / push: `<sha>` またはしていない
- 巡の結果: <outcome の表示> — 理由
- 次: 承認待ち | 次の巡のレビュー | 完了（今回の方針で追加修正する項目はない） | 停止理由
```

```bash
TOPLEVEL="$(git rev-parse --show-toplevel)"   # 親 checkout で実行する
HELPER="$TOPLEVEL/.agents/skills/review-fix-planning/scripts/upsert_pr_comment.py"
uv run --no-project python "$HELPER" --pr "$PR_NUMBER" --repo "$PR_REPO" --model-name "$MODEL_NAME" \
  --records-file "$ROUND_JSON" <<EOF
## review-fix-planning（$MODEL_NAME）

対象 PR: #$PR_NUMBER（\`$HEAD_BRANCH\`） / 巡: $ROUND / レビュー対象 HEAD: \`$REVIEWED_HEAD\` / 現行 HEAD: \`$HEAD_SHA\`

### レビュー状況
...
### 作業判断
...
### 作業結果
...
EOF
```

ヘルパーは、記録を検査し、PR が open でその head が巡の HEAD（`fixes_pushed` なら `commit`、それ以外は `reviewed_head`）であること、信頼する投稿者のほかの記録と照合して矛盾が無いことを確かめてから、この巡のコメントを作るか、1・2 行目がこのエージェントのマーカーとこの巡のマーカーのコメントだけを更新する。`gh pr comment --edit-last` は使わない。同じ GitHub アカウントを共有する別エージェントのコメントを上書きしてしまう。ヘルパーが失敗したら（終了コード 64）stderr を読み、記録の内容の問題なら直して投稿し直し、それ以外は止まって報告する。`--records-file` の無い投稿や、代替の `gh` 呼び出しに切り替えない。同じ巡のコメントが 2 件以上ある場合も停止する。

## 判断の規則

妥当性と採否を分けて決める。指摘ごとに次を記録する:

| 項目 | 内容 |
| --- | --- |
| 指摘の識別 | `<レビューファイル名>#<指摘 ID>@<検出時 HEAD>`。同じ ID でも別の席の指摘は別のもの |
| 検証の対象 | リポジトリ、PR、現行 HEAD、比較に使った base 側のコミット |
| 妥当性 | 現行 HEAD で成立する／解消を確認した／検証が終わっていない |
| PR との関係 | 持ち込み `introduced`（PR が入れた）／顕在化 `surfaced`（既存コードの潜在的な不具合を PR が表に出した）／既存 `preexisting`／不明 `unknown`。「差分の行に問題があるか」だけで決めない。現在も再現するだけでは PR 起因にしない |
| 変更の種類 | 欠陥の修正／機能追加／仕様変更／任意の改善 |
| 重要度 | レビューの Severity と、再評価した値・理由 |
| 採否 | 状態・基準・理由 |

| 状態 | ここに入れてよいもの | 基準 |
| --- | --- | --- |
| **解消済み**（`resolved`） | 現行 HEAD のコードで検証し、再現しない・成立しないと確認できたもの。根拠（コミット・該当行）を 1 行添える | ― |
| **対応する**（`fix`）・必須 | 現行 HEAD で成立し、PR 起因（`introduced`・`surfaced`）で、Critical か High のもの。再評価した重大度は、影響の根拠を示したときだけ数える | `H` |
| **対応する**（`fix`）・必須 | 下の D1 の 4 条件をすべて満たすもの。重大度の表記を問わない | `D1` |
| **対応する**（`fix`）・追加採用 | 利用者がその指摘を名指しで、この PR に含めるよう指定したもの。採用理由・範囲・検証を記録し、必須の Fix と区別する | `N` |
| **判断保留**（`hold`） | PR 起因で、コミット済みのコードで確かめた潜在的な不具合のうち、数行の修正で除けて、通常の利用経路ではまだ壊れていないもの。これに限る。1 行で提示してユーザに選ばせる | ― |
| **検証未完了**（`unverified`） | 成立すれば `H` か `D1` になるのに、必要な確認を終えられなかったもの | ― |
| **対応しない**（`skip`） | それ以外すべて。一行の理由と、見直す条件を書く | ― |

**「対応しない」が既定である。** `H`・`D1`・`N` を満たさないものは、判断保留か検証未完了の条件にそのまま当たる場合を除き、全てここに入る。

- **Medium・Low・Info** は、PR 起因でも「対応しない」にする（`D1`・`N` と、下の「安全性の再評価」で High にしたものを除く）。「少し直すだけ」「ドキュメントだから」「テストを足すだけ」「複数モデルが指摘した」は採用の理由にならない。
- **包括的な指示は `N` ではない。** 「レビューに対応して」「進めて」は作業の承認であり、すべての指摘や機能追加を取り込む許可ではない。`N` には、利用者が指摘を特定していることが要る。
- **重大度の再評価**は、それを裏付ける影響を示せばしてよい。元の値・新しい値・理由を Spec に書く。採用するためだけに引き上げない。安全性の影響は、指摘ごとの判断ではなく「安全性の再評価」の基準で再評価する。
- **既存の問題**は、現在も再現するという理由だけで対応しない。既存の Critical / High は「対象外」とだけ書いて隠さず、影響と持ち越し先を記録し、状況コメントとチャットで「人による確認が必要」と報告する。
- **機能追加・仕様拡張・将来への備え・任意の改善**は、重大度にかかわらず「対応しない」にし、別 Issue / PR の候補として記録する。PR の範囲を広げるには、その範囲の変更そのものへの利用者の明示的な承認が要る。通常の承認から推測しない。
- **仕様・設計の是非**（「どちらの挙動が正しいか」）は、判断保留にしてユーザに問わない。「対応しない」に置き、論点を Spec に 1 行残す。
- **第三者テーマ・外部利用者の互換性のみに影響するもの**は、公式の経路が一貫していれば対応しない。リポジトリの方針ファイル（CLAUDE.md 等）が既に決着させている論点は「対応しない」に置き、その方針を根拠として引く。
- **誤った記述や、削除された回帰ガードは、それだけでは基準にならない。** その結果の重さで `H`・`D1`・判断保留・対応しないのどれかを決める。
- **持ち越し:** 追跡する価値のある「対応しない」には持ち越し先を記録する（既存の Issue を優先し、無ければ内容・影響・元の指摘・今回対応しない理由を 1 行にした候補）。Issue を作るのは利用者が許可した場合だけである。持ち越し先を作れないことを理由に修正ループを延ばさない。

### 検証未完了

- 検証コマンドの失敗、環境の不足、時間切れ、必要なコードの未確認は、「再現しなかった」「解消済み」とは異なる。
- `unverified` にするのは、採否がその確認で変わる（成立すれば `H` か `D1` になる）ものだけである。成立しても「対応しない」のままの指摘は「対応しない」にし、その旨を理由に書く。
- Medium・Low・Info の指摘で `unverified` になるのは、次の 2 つだけである。
  - 通常の利用経路で機能停止か誤った結果になると主張していて、D1 を決める再現を（レビュアーも planner も）終えられなかったもの
  - PR 起因の指摘が「安全性の再評価」の経路を挙げていて、その経路の確認を終えられなかったもの

  主張そのものが通常の利用経路の外にあるもの、どちらにも当たらない結果の種類のものは「対応しない」にする。
- 解消済み・対応しない・判断保留にしない。`hold_action=fix` の採用対象にもしない。
- 「対応する」の計画と反映は続けてよい。`unverified` が残る間は `no_fix_needed` で終えない。「対応する」が無く `unverified` が残る巡は、足りない確認を示して `stopped_insufficient_verification` で終える。

### D1

利用者が決めた D1（`.agents/review-records.md` の 5 章）: 4 条件をすべて満たす指摘は、重大度の表記にかかわらず「対応する」にする。現行 HEAD のコミット済みの内容で確かめる。

1. **再現の記録がある** — レビュアーの `再現: 実行した` と、そのコマンド・場所・条件・結果、または planner が隔離 worktree で実行した再現。古い HEAD の記録は、関係するパスが変わっていないことを `git diff` で示すか、再現し直したときだけ使える。推論は再現ではない。
2. **利用経路が通常である** — 入口・入力・環境のすべてが普段の利用の範囲にある（文書化された入口、実際の利用で生じる入力、サポートしている環境のそのままの状態。その環境に無い設定は含めない）。
3. **結果が機能停止か誤った結果である** — 遅いだけ、通知が遅れるだけ、ログが増えるだけのものは含めない。
4. **PR 起因である** — `introduced` か `surfaced`。

記録には `d1` を書く（`references/round-records.md` の 3 節）。再現の記録が無い指摘は D1 にしない。

### 安全性の再評価

利用者が決めた #534 の案 C: D1 は変えず、安全性の影響は重大度の再評価で扱う。

レビューの重大度が High 未満の指摘は、現行 HEAD のコミット済みの内容で、通常の利用経路で次のどれかが起きると示せるとき、High に引き上げる（Critical は Critical のまま）。

1. 資格情報・秘密情報が、想定していない相手（子プロセス、ログ、外部サービス、PR のコメントなど）へ渡る
2. 意図した範囲（worktree、対象リポジトリ、指定ディレクトリ）の外を書き換える・削除する
3. 権限の確認や、書き込み前の検査を迂回できる

「示せる」とは、入口・入力・環境と、渡る先・書き換える先（3 では迂回される検査）を挙げ、その経路をコミット済みのコードを読むか実行して確かめたことをいう。再現の実行は必須ではない。経路を挙げない推測は当たらない。この 3 項目では、通常の経路が検査せずに受け付ける入力（計画やレビューが返すパス、README が設定させる環境変数など）を、実際の利用で生じる入力として扱う。

- Spec には、レビューの重大度・`High`・当たる項目・示した経路を書く。判断の記録では `severity` を `High` にし、`reason` に `安全性 <項目の番号>:` と経路を書く。`H` で「対応する」にした判断だけ、`reason` を `H: 安全性 <項目の番号>:` で始める。
- 再評価した High には、ほかの High と同じ規則を当てる。PR 起因なら `H` で「対応する」にする。既存の問題なら「対応しない」にし、影響・持ち越し先と「人による確認が必要」を残す。
- 経路を挙げない主張（推測、将来の変更が前提のもの）と、サポートする環境に無い設定が前提の主張は、再評価せず、元の重大度のまま判断する。
- PR 起因の主張（確かめれば `H` で「対応する」になるもの）で、経路を挙げているが、その確認を終えられなかったものは「検証未完了」にし、足りない確認を書く。再評価は確認が済んでから行うので、`severity` はレビューの値のままにする。
- 既存の主張で経路の確認を終えられなかったものは、レビューの重大度のまま「対応しない」にし、足りない確認と、「確かめられれば既存の High として人による確認が必要」を残す。
- D1 の 4 条件も満たす指摘は、どちらの基準で「対応する」にしてもよい。使った基準を 1 つ記録する。

### 判断保留

判断保留は、ユーザの選択を待つ数行の潜在バグ修正だけに使う。次を判断保留にしない: 重大度が低いことだけで採用しなかった指摘（保守性・文書・性能など）、成立を確かめられていない指摘、機能追加や挙動の是非の判断が要る提案、PR と無関係な既存の問題、「安全性の再評価」に当たる指摘（High として判断する）。loop の `hold_action=fix` は判断保留だけに効くので、判断保留を「対応しない」「解消済み」「検証未完了」の抜け道にしない。

### 同じ原因

- 複数の席が同じ問題を指摘したら、元の ID をすべて残して 1 つの判断にまとめる。票数は重要度の根拠にならない。
- 指摘を直す前に、同じ原因の箇所を探す。範囲は、その原因と直接の影響範囲（PR の差分と、関係する呼び出し元・呼び出し先）に限る。レビュアーの `同種箇所` があれば現行 HEAD で確かめて使い、無ければ性質・範囲・検索のコマンド・結果を planner が決めて記録する。レビューが挙げていない問題を探すのは、この確認だけである。
- 見つけた既存の箇所にも同じ規則を当てる。無関係な不具合の探索や、リポジトリ全体の改善に広げない。

### 修正の計画

- 欠陥を除く変更と、その回帰を防ぐ検証だけを計画する。前提を 1 か所で検査して止められるなら、各処理へ同じ防止処理を足す案より優先する。既存の仕組みの整理・削除で解決できるなら、新しい分岐や仕組みと比べて選ぶ。
- 既存の規則の写しを増やさない。既存の実装に一致させるか、写しを 1 つにまとめる。README・スキル・スクリプトに同じ判定を複製しない。全文書のスクリプト化や共通基盤の新設には広げない。
- 「同じ規則」「同等」と書く変更には、一致を確かめるテストを含める。
- 拒否や検査を足す変更では、受け付け続けるべき実際の入力（改行を含む自由記述、submodule の状態の違いなど）を Spec に書き、テストで確かめる。
- 必要なテストまで省いて変更を小さくしない。同じ種類のケースは、できればパラメータ化して 1 つのテストで確かめる。
- Fix ごとに、原因と対象箇所、採用する変更と今回追加しない変更、検証、同じ原因の箇所の範囲と結果を計画に書く。
- 計画の前に指摘をすべて読み、症状ごとではなく守るべき性質ごと（確認済みの一覧がまとめた単位）に計画する。
- 推奨の修正やレビュアーが指定した文言は仮説として扱う。採用する前に、一覧で `violates` の別の入力すべてで効き、`holds` の入力を壊さないことを確かめる。
- 一覧で `violates` の別の入力と、`inconsistent` の条件を述べる箇所は、すべて Fix の変更対象と受け入れ条件に入れる。`unchecked` のまま残すものは、理由を Spec に書く。
- Fix ごとに、変更の前にテストが失敗し、変更の後に通ることを確かめる（RED → GREEN）。

### 前の判断と再指摘

- `skip` は引き継ぐ。見直すのは新しい根拠（`.agents/review-records.md` の 8.2 節）があるときだけである: 記録に無い実行した再現、記録と異なる利用経路・結果の種類を示す再現、発生条件を変える形でのコードの変更、利用者の指定。表現の違い、別の席が同じ指摘を出したこと、重大度の表記の引き上げは新しい根拠ではない。
- 前の巡の `fix` は、修正後の HEAD で必ず確かめ直す。解消していれば `resolved`（changed）、残っていれば `fix`（inherited。`d1` もそのまま）。
- `resolved` の指摘が再び再現したら、回帰（changed）として扱う。
- 前回の修正が持ち込んだ不具合は、PR 起因の新しい判断として同じ規則で判断する。「二回目以降の指摘だから」で除外しない。

## 巡の終え方

| 状態 | `outcome` |
| --- | --- |
| 対応する・判断保留が残り、ユーザの承認を待つ | `awaiting_approval` |
| 承認された「対応する」を実装して push した | `fixes_pushed` |
| 必要な確認が終わり、この巡で追加修正する項目が無い | `no_fix_needed` |
| 「対応する」が無く、検証未完了か必要な再レビューが残る | `stopped_insufficient_verification` |
| 呼び出し元（ユーザの指示や loop の設定）の修正回数の上限に達した | `stopped_iteration_limit` |
| 進捗が無い: 同じ `fix` が 2 回の `fixes_pushed` の後も解消しない | `stopped_no_progress` |
| それ以外の停止 | `stopped_other` |

- 検証済みの Critical / High（`H`）か `D1` が残る巡は、`no_fix_needed` にしない。
- それらが無くても、重要な未検証の候補、未再検証の指摘、必要な確認の未実施、実質的な未読の範囲が残れば、確認不足として扱う。この巡で再実行した席が `Needs manual verification` なら、その理由のそれぞれに判断があることを確かめる。
- 古い席の Approve は、現行 HEAD の承認ではない。再実行した席の無い巡は `no_fix_needed` にできず、helper は HEAD が PR の head と違う記録を拒否する。
- `fixes_pushed` の後は、修正後の HEAD のレビューが終わるまで「レビュー完了」と報告しない。
- 終えるとは、修正ループを終えてマージの判断へ進めることである。GitHub の承認・CI・その他のマージ条件を満たしたことにはしない。このスキルはマージしない。
- 「対応する」が 0 の巡は、判断と理由を書いた簡潔な Spec を残し、状況コメントを投稿して止まる。新しい修正案を作るための設計を続けない。実装の承認を待たない。commit しない。
- 未選択の判断保留は、ユーザの選択を待ち続ける。黙って対応済み・対象外にしない。
- 上限は呼び出し元のものである。このスキルは独自の回数を数えない。

## Spec は経路に関わらず必須

`superpowers:brainstorming` は bounded / spike 経路では Spec 不要と書いているが、**このスキルではユーザ指示が優先し、3 経路すべてで Spec を書く。**

- 配置: CLAUDE.md の規定に従う（本リポジトリでは `"$(uv run --no-project python "$TOPLEVEL/.agents/scripts/agent_tmp.py" root)/docs_draft/superpowers/"` — 常に親の main worktree。linked worktree から起動したセッションでは `$TOPLEVEL` がその worktree を指すため、`$TOPLEVEL/docs_draft/` へ直接置かない。`$TARGET_REPO_ROOT` 配下へも置いてはならない。`usaturn/maatlog` では `public/`（公開リポジトリの checkout）、ほかのリポジトリでは一時 clone であり、親の開発成果物を置く場所ではない）
- 命名: `YYYY-MM-DD-<topic>-review-fixes-design.md`
- 必須の中身:
  - 全指摘の一覧と状態（1 件も落とさない）、各出典がどの判断に属するか
  - 指摘ごとの PR との関係と根拠（比較に使った base 側のコミット）、変更の種類、レビューの重要度と再評価、状態と基準・理由
  - 必須の「対応する」と、追加採用（`N`、ユーザが選んだ判断保留）の区別
  - 引き継いだ判断と、変えた判断・その理由
  - 検証未完了の指摘と足りない確認
  - 「対応する」ごとの修正方針・検証方法・同じ原因の箇所の範囲と結果・今回追加しない変更
  - 巡の結果と、終えた・止まった理由
  - 別 Issue の候補と既存の Issue
  - 席構成の表、planner のモデル、投稿した状況コメントの URL
  - brainstorming が判定した経路名
  - 入力にした確認済みの一覧のファイル名と、判定ごとの件数
  - Fix ごとの、別の入力と条件を述べる箇所の扱い
  - 修正の確認の回数、そのファイル、それぞれが見つけたもの

## スコープ

解決したレビューディレクトリと、そのレビューが対象とするブランチ／PR だけを扱う。

- **他の worktree やブランチの未コミット差分を読みに行かない。** 見つけても計画に取り込まない
- レビューに挙がっていない問題を新たに探しに行かない。例外は「判断の規則」の限られた同じ原因の確認だけである
- 実装は承認後。計画フェーズでプロダクトコードを編集しない
- 実装後はレビュー対象の既存 PR に載せる。第二の PR を開かない
- 「作業終了前の PR 投稿」が求めるときに、この巡の状況コメントをレビュー対象の既存 PR へ投稿する。第二の PR を開かない

## 移植

「判断の規則」と「巡の終え方」は、このリポジトリに依存しない。依存するのは、手順 2 のリポジトリの対応、レビューディレクトリの場所、Spec の置き場所、例である。別のリポジトリへ移すときは `references/porting.md` に従う。

## 合理化とその実態

| 言い訳 | 実態 |
|---|---|
| 「bounded だから Spec は要らない」 | ユーザ指示がスキルに優先する。3 経路すべてで書く |
| 「レビュアーの推奨の修正で、報告された入力は通るので採用する」 | 推奨の修正は仮説である。確認済みの一覧で `violates` の別の入力すべてで確かめる |
| 「小さな修正なので、修正の確認は手間なだけ」 | 条件を足す修正は、古い条件を述べる文書を残しうる。修正の確認は数分で、見落とせばもう 1 巡かかる |
| 「計画を全文提示したので承認は不要」 | 提示は承認ではない。明示的な「進めて」を待つ |
| 「現行 HEAD で再現するので対応する」 | 再現は妥当性を示すだけ。既存の問題は持ち越し付きで「対応しない」。base で確かめる |
| 「docstring が事実と違うので直す」 | 誤った記述は結果の重さで判断する。Low の文書の指摘は「対応しない」 |
| 「ドキュメント 1 行なら過剰対応ではない」 | ドキュメントも対応。`H`・`D1`・`N` を満たさなければ「対応しない」 |
| 「要設計判断だがテストを 1 本足すだけなら」 | テスト追加も対応。判断が要るなら判断を仰ぐ |
| 「この High は確かめられないので対応しない」 | それは確認不足を隠す。`unverified` にし、「対応する」が無ければ確認不足で止まる |
| 「ユーザが『進めて』と言ったので全部取り込む」 | `N` になるのは、ユーザが名指しした指摘だけ |
| 「Medium だが重いので High と見なす」 | 再評価は影響の根拠を示すときだけ。採用のために上げない |
| 「安全性は D1 の結果の種類に無いので、Medium のまま対応しない」 | 「安全性の再評価」の 3 項目に当たり経路を示せれば High にし、`H` で判断する |
| 「秘密が漏れるおそれがあるので High にする」 | 入口・入力・環境と渡る先を挙げられなければ再評価しない。元の重大度のまま判断する |
| 「`../` が来たときだけ起きるので、判断保留の潜在バグ」 | 通常の経路が検査せずに受け付ける入力は、実際の利用で生じる入力である。範囲の外への書き込みは項目 2 で High |
| 「別 worktree に既に差分があったので活かす」 | 誰の何か分からない差分は範囲外。指定された範囲だけを見る |
| 「4 モデルが指摘しているので当然対応する」 | 根拠は基準とその証拠であり、票数ではない |
| 「brainstorming は自分で設計できるので省く」 | 経路判定と承認ゲートを持つのは brainstorming 側 |
| 「working tree を見たら直っていたので解消済み」 | それは誰かの未コミット差分かもしれない。`git show <HEAD>:<path>` で確かめる |
| 「前の Approve がこの HEAD にも効く」 | 古い席の Approve は古い HEAD についてのもの。いまは何も承認していない |
| 「残りが無いので、すべての指摘を解消した」 | 「今回の方針で追加修正する項目はない」と書く。「対応しない」は残っている |
| 「必須テンプレートの仕様を直せば根本解決する」 | 第三者互換の作り込み。方針ファイルが決着させているなら対応しない |
| 「仕様の是非なのでユーザに聞こう」 | 判断保留は潜在バグの数行修正だけ。仕様論点は「対応しない」＋ Spec に 1 行 |
| 「進めては実装許可であり commit/push の許可ではない」 | この節が commit/push の指示である。関連テストが通ったら PR へ反映する |
| 「関連テストでは足りない。CLAUDE.md は verify.sh full が入口」 | ローカルの commit / push 条件は実装に関連したテスト。full verify は既存 PR の CI |
| 「ユーザが commit と打つまで commit しない」 | このワークフローではこの節がその指示である |
| 「finishing-a-development-branch のメニューを出す」 | 出さない。既存 PR に push する |
| 「レビュー修正は別 PR。#144 がそうだった」 | レビュー対象の既存 PR に push する。`*-review-fixes` の追加 PR はしない |
| 「すでに review-fixes ブランチがある。捨てるのは無駄」 | サンクコスト。レビュー対象 PR の head ブランチに載せる |
| 「チャットに計画を書けば十分」 | 次の巡は PR の記録を読む。終える巡は投稿が必須 |
| 「実装していないので投稿不要」 | `no_fix_needed`・`stopped_` の巡は投稿が必須。任意なのは `awaiting_approval` だけ |
| 「push したのでコメントは不要」 | PR に結果を残すことも反映の一部である |
| 「記録付きの投稿が失敗したので、記録なしで投稿する」 | 切り替えない。記録を直すか、止まって報告する |
| 「--edit-last で十分」 | 同じ GitHub アカウントを共有する別エージェントのコメントを上書きする。このエージェントのこの巡のコメントだけを更新する |

## Red flags — 止まって手順に戻る

- 修正の確認をせずに、または 2 回目の修正の確認でも「対応する」が残るのに push しようとしている
- 確認済みの一覧が扱う指摘について、一覧の判定ではなくレビューの記述だけで判断している
- Spec ファイルのパスを言えない
- 「対応する」に入れた項目の再現手順を言えない
- 解決した review directory 外から持ち込んだ finding / review artifact、または未コミットの source/test ファイルが検証根拠になっている（解決した review directory 内のレビュー成果物は追跡状態にかかわらず正規の入力である）
- ユーザの「進めて」を受け取らないまま実装を始めようとしている
- Fix / 対応する に置いた finding ごとに、`H`・`D1`・`N` のどれを満たすかと根拠を示せない
- 既存の問題が「対応する」にある、または `D1`・`N`・安全性の再評価の無い Medium・Low・Info が「対応する」にある
- 安全性を理由に High にした指摘で、当たる項目と経路（入口・入力・環境・渡る先や書き換える先）を言えない
- 検証未完了の指摘を、解消済み・対応しない・判断保留に置いている
- 「解消済み」の根拠が working tree のファイルである
- 判断保留に、仕様・設計の質問、機能追加、重大度が低いことだけで残した指摘が入っている
- 「対応する」・判断保留・検証未完了が残るのに `no_fix_needed` を記録しようとしている
- 「対応しない」が残るのに「すべての指摘を解消した」と書こうとしている
- `./scripts/ci/verify.sh full` や `./scripts/ci/verify-devenv.sh` を commit/push の条件として走らせようとしている
- レビュー修正のために新しい PR を開こうとしている、または `*-review-fixes` ブランチへ push しようとしている
- `finishing-a-development-branch` のメニューを出そうとしている
- 実装に関連したテストが通ったあと、二度目の「commit」「push」を待っている
- 実装に関連したテストが失敗したまま commit しようとしている
- `${TMPDIR:-/tmp}` 直下へ `review-fix-planning-*` を書こうとしている
- `worktree remove` を飛ばして `rm -rf` だけしようとしている
- 手順 3 のあと `$REPRO_ROOT` を残そうとしている
- mktemp ではなくハイフン区切り名（`review-fix-planning-wt` / `-head` / `-repro-root`）を使おうとしている
- レビュー対象に open な PR があるのに、状況コメントを投稿せずに `fixes_pushed`・`no_fix_needed`・`stopped_` の巡を終えようとしている
- helper が記録を拒否したあと、`--records-file` の無い投稿や手で組んだ `gh` 呼び出しをしようとしている
- `gh pr comment --edit-last` を使おうとしている
- 他エージェントの PR コメントや、ほかの巡のコメントを編集しようとしている
