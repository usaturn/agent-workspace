---
name: review-fix-planning
description: "レビュー結果ディレクトリ・PR番号・PR URLを指定して、指摘の採否や修正計画、複数レビューの統合、レビュー後の実装・反映を依頼されたときに使う。全件確認して既存PRへの修正push、修正不要の最終化、具体的な障害による未完了まで進める。新規PRのレビューや、親Issueから子を選ぶ作業には使わない。"
---

# レビュー後の判断・修正・最終化

1. 全指摘を現行のコミット済みHEADで確認し、妥当性とこのPRでの採用を分ける。ただし、D1条件2の入力の観測だけは実データ記録・Issue・利用者の報告を根拠にする（`.agents/review-records.md` 5章）。
2. 推奨案で続行する。通常の設計判断・Spec/Plan完成は確認待ちの理由にしない。未実施の人間の承認を記録しない。
3. H・D1の必須修正、名指しN、明示選択されたHoldだけを採用する。包括的委任はNやHold選択ではない。
4. 自己レビューの呼出は1回だけ。未確認を成功にせず、権限・環境・外部操作の具体的な障害だけを未完了として報告する。

明示された「計画だけ」「マージ禁止」「編集禁止」は優先する。その制約により終点へ進めない場合は、何の認可が足りないかを `stopped` に残す。通常判断の承認待ちを新しい終点として増やさない。

## 通常入口

親checkoutから、第1引数（前後の空白を除いた値）を `ARG` にする。入力はレビューディレクトリ、親originのPR番号（`#<number>` / `<number>`）、任意の `usaturn` repositoryのPR URL。

```bash
TOPLEVEL="$(git rev-parse --show-toplevel)"
TARGET_JSON=$(uv run --no-project python "$TOPLEVEL/.agents/scripts/review_target.py" review-dir "$ARG" --for-planning)
```

- JSONの `.review_dir` → `REVIEW_DIR`、`.repository` → `PR_REPO`、`.number` → `PR_NUMBER`、`.url` → `PR_URL`、`.target_root` → `TARGET_REPO_ROOT`。repoをディレクトリ名から独自に推測しない。helperは親の `TOPLEVEL` から使う。
- `TARGET_JSON` はシェルの値（JSON文字列）のまま使う。ファイルに保存するときはこのスキルの作業領域（`ROUND_DIR` など）に置き、呼び出し元の記録用の保存先（issue-to-prの `RECORD_SESSION` の `target.json` など）には書かない。
- 番号/URLは親main rootの `reviews/<owner>/<repo>/#<number>-*` だけを探索する。1件なら採用する。旧 `reviews/#<number>-*` / `public/reviews/#<number>-*` は利用者がそのパスを渡した場合だけ扱う。失敗時はstderrと具体的な不足を確認し、次の原因別の手順に従う。「条件」は `.agents/recoverable-failures.md` の「最終停止の条件」を指す。
  - 終了コード 3・4（PR・リポジトリが無い）: 司令塔が組み立てた入力なら元の指定と照合して直す。利用者が渡した入力なら対象を置き換えず、報告して止まる。
  - 5（認証・権限）: 利用者に必要な認証・権限を示して止まる（条件 2）。6（API の失敗）: PR が無いとは扱わず、読み取りの一時的な失敗として間をおいて 1 回だけやり直し、再び 6 なら止まる（条件 1）。
  - 7（親 root の障害）: 親の checkout に実行場所を直して 1 回やり直し、再び 7 なら止まる。
  - 8（保存済みレビュー無し）: 新しいレビュー・修正は始めず、次の操作として `/pr-review <PR の URL>` を案内して止まる（条件 4）。
  - 9（候補が複数）: 出力された各候補の完全パスで `review_target.py review-dir <path> --for-planning` を実行する。head branch の照合を通り、成功した候補がちょうど 1 つなら、その JSON を使い、ほかの候補のパスも記録する。API 失敗などで照合できなかった候補を不一致とは扱わない。照合を通る候補が 0 件、2 件以上、または 1 件に確定できない場合は、候補を示し、どのレビューを使うかは利用者の判断として止まる（条件 2）。
  - 10（対象外の owner）: 対象を変えず、報告して止まる（条件 4）。11（パスの識別・head branch 不一致など）: 利用者が渡したパスなら別のレビューで置き換えず、そのパスと期待する head branch（判明した場合）、拒否理由を報告して止まる。9 の手順で試した候補なら、その候補を外すだけとする。
- `TARGET_REPO_ROOT` は親、確認済みpublic checkout、または他repoならnull。対象repositoryのroot/remoteを確認してから検証する。入力helperの成功はcommit/push/mergeの認可ではない。
- 任意オプション: `hold-action=fix|skip`（通常入口ではHoldだけへの利用者の明示選択）、runnerのtemplateと `implement` / `self-review` / `fix-check` の割当。空欄は設定どおり、未指定を名指し・選択に作り替えない。役割CLIは `references/execution.md`。
- pr-review-fix-loop から呼ばれた場合は、helper が返した `planning.hold_action` をその run の実効方針として Hold にだけ適用する。ループの既定 `skip` を利用者の明示選択と記録しない。保存値が null の旧 run は未選択のまま扱う。単独の通常入口では、未指定の Hold を `skip` に補わない。

単独実行では、`ROUND_DIR` の作成より前に、自分の runtime の登録名を `RUNTIME` として `uv run --no-project python "$TOPLEVEL/.agents/scripts/controller_runtimes.py" resolve --runtime "$RUNTIME" [--model <現在のモデル>]` を実行し、出力を `RESOLVED` に保存する。`--model` には `.agents/review-records.md` 3 章の runtime ごとの取得方法で得た現在の値だけを渡し、得られなければ引数ごと省く（未観測値になる）。終了コード 2（未登録の runtime・不正なモデル）なら、`ROUND_DIR`・状況コメント・役割の起動・予約を作る前に止まる。出力の `model` を `MODEL_NAME` に使い、`model_source`（`declared`・`unobserved`）を状況コメントの本文と最終報告に書く。ループの中では `run.json` の `controller.model` を使い、この `resolve` は実行しない。

単独実行で同じ `ROUND_DIR` の作業を再開するときは、`resolve` をやり直さず、`$ROUND_DIR/controller.json` の `runtime`・`model` を `RUNTIME`・`MODEL_NAME` に使う（状況コメントのマーカーを変えない）。ファイルが無ければ（作成の直後に止まった）状況コメントはまだ投稿していないので、開始時と同じく `resolve` してから同じファイルに書く。planning の `planner` から取らない。

対象のPRが確定し、単独実行なら上の `resolve` を通ってから、記録・最終化と役割の出力先に使う `ROUND_DIR` を指摘の確認より前に一度だけ作る。役割を起動しない `no_fix_needed` や実装前の停止でも、そのサイクルの記録と最終化に使うため必ず作る。

```bash
ROUND_DIR="$(uv run --no-project python "$TOPLEVEL/.agents/scripts/agent_tmp.py" mkdir "review-fix-planning-pr$PR_NUMBER")"
```

単独実行では、作成の記録の前に、開始時の `resolve` の出力の JSON（`RESOLVED`）を `$ROUND_DIR/controller.json` に書く。書けなければ作成の記録を作らずに止まる。

```bash
printf '%s\n' "$RESOLVED" > "$ROUND_DIR/controller.json"
```

作ったらすぐに、作成の記録を PR のレビューディレクトリの `verified/round-dirs/<ROUND_DIR の名前>.json` に 1 ファイルとして残す。再開で `ROUND_DIR` の所有を示す根拠はこの記録だけである（`references/execution.md` の「失敗した run からの復旧（1 回だけ）」）。`ROUND_RUN`・`ROUND_CYCLE` は、ループの中で起動したときは 5. の 7 の条件 3 と同じ方法（`$REVIEW_DIR/loop/lock.json` の `run_dir` が自分の進めている run で、その `run.json` の `state` が `running`、同じ run の番号の最も大きい `cycle-<n>.json` の `state` が `planning`）でループの run を確かめ、その `run_dir` の絶対パスと `n` にする。ループの中で起動したのにループの run を確かめられなければ、単独の値に切り替えず、作成の記録を作らずに止まる。`ROUND_RUN="$ROUND_DIR"`・`ROUND_CYCLE` なし（JSON では null）の単独の値は、ループを使わない単独の起動のときだけ書く。

```bash
ROUND_RECORD_DIR="$REVIEW_DIR/verified/round-dirs"
ROUND_RECORD="$ROUND_RECORD_DIR/${ROUND_DIR##*/}.json"
[[ ! -L "$REVIEW_DIR/verified" && ! -L "$ROUND_RECORD_DIR" ]] && mkdir -p -- "$ROUND_RECORD_DIR" \
  && [[ -d "$ROUND_RECORD_DIR" && ! -L "$ROUND_RECORD_DIR" ]] \
  && ROUND_TMP="$(mktemp -- "$ROUND_RECORD_DIR/.round-dir.XXXXXX")" \
  && jq -n --arg round_dir "$ROUND_DIR" --arg pr "$PR_REPO#$PR_NUMBER" --arg run "$ROUND_RUN" \
    --argjson cycle "${ROUND_CYCLE:-null}" --arg created_at "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
    '{schema: "review-fix-planning/round-dir/v1", round_dir: $round_dir, pr: $pr, run: $run, cycle: $cycle, created_at: $created_at}' \
    > "$ROUND_TMP" \
  && mv -n -- "$ROUND_TMP" "$ROUND_RECORD" && [[ ! -e "$ROUND_TMP" ]]
```

終了コードが 0 でなければ先に進まない。`verified/` か `round-dirs/` が symlink なら作らずに失敗する。完全な JSON を同じディレクトリの一時ファイル（`.round-dir.<ランダム>`）に書いてから `mv -n` で公開するので、書き込みの途中で失敗しても記録は公開されず、一時ファイルだけが残る。同じ名前の記録が既にあれば公開せず失敗する（一時ファイルが残る）。容量・権限・symlink の原因を直してから、同じ `ROUND_DIR` でこのブロックだけをやり直す。残った一時ファイルは記録ではないので読まず、消さない。`review_findings.py stats` は `verified/*.json` だけを読むので、`round-dirs/` の記録は対象に入らない。レビューディレクトリの直下には `*.md` 以外を置かない（`.agents/review-findings.md`）ので、直下には書かない。

## 1. 入力を全件読む

runtimeのTask/Todo、無ければPlanのチェックボックスに作業順を置く。

1. `REVIEW_DIR` 直下の全レビューファイル（`*.md`。単独は `<model>.md`、runner 経由は `<model>--<agent_id>.md`、司令塔の自己レビューは `<model>--self--commit-<fullSHA>.md`）を読む。`findings/`（候補）と `verified/`（確認済み）はレビュアーではない。レビュー成果はgitignored/未commitでも、このディレクトリ内なら有効な入力。
2. ファイル名、レビュアー行のmodel/runtime、最後のReview historyのHEAD/Mode、Merge recommendationを表にする。旧形式はファイル名・runtime=unknown・理由を記録。HEADの違う版を黙って混ぜない。
3. PRの現行HEADとbaseをGit/ghで確認し、前の判断を読む。

```bash
gh api --paginate --slurp "repos/$PR_REPO/issues/$PR_NUMBER/comments" \
  | uv run --no-project python "$TOPLEVEL/.agents/scripts/review_records.py" fold --repo "$PR_REPO" --pr "$PR_NUMBER"
```

`fold` が 65 を返した場合は壊れた記録やほかの PR の記録を保全する。入口では自動で除外・修復・削除せず、無記録投稿にも切り替えない。投稿 helper は確認したコメント ID を更新先として受け取らず、マーカーで選び直すため、壊れたコメントの修復には使わない。コメント ID と問題を示し、利用者にコメントを直す・消す・読まない ID を指定することを求めて止まる（条件 2）。利用者が ID を指定したときだけ `--exclude-comment <ID>` で `fold` をやり直す。読めた履歴の次のサイクルは最大 `round` + 1、無しなら1。古いApproveは現行HEADを承認しない。古いレビュアーの判断済み指摘は継承、未判断だけ現行HEADで確認する。

4. `.agents/review-findings.md` の一覧を検査する。現行 `verified/<HEAD12>.json` が無い、不正、inputsが今回の再実行レビュアーと不一致、またはレビューより古い場合は、司令塔が `review-verify` の通常cycle入口で作り直す。同じサイクルで試せるのは 1 回だけで、この作業の中で数える（ledger や planning には回数を書かない）。作り直した一覧が同じ検査を通らなければ止まる（条件 1）。作り直したことと結果は状況コメントの本文と最終報告に書く。調査→確認→判断を別agentへ順に丸投げしない。
5. `confirmed` は採否へ、`not_reproduced` は根拠付きResolved、`unverified` は採否が不足事実に依存するときUnverified、それ以外はSkip。reviewerの推奨文より一覧の確認結果を使う。一覧が扱わない必要事実は自分で補う。
6. **全指摘、全変更ファイルの全文、関連する呼出元・呼出先・テスト**を読む。差分行だけで条件・例外・通常経路を推測しない。範囲、実行コマンド、結果、未読/未実施を記録する。`Needs manual verification` の理由も全件判断に対応付ける。

## 2. コミット済みコードを根拠にする

対象source/testは `git show <HEAD>:<path>` で読む。他worktreeの未コミット差分を解消済み・仕様・再現の根拠にしない。baseとの比較SHA、introduce/surfaceの根拠、変更の種類も記録する。レビュー成果を読む規則とは別。

実行が必要なら、現在の確認HEADを固定した自分の一意なworktreeで行う。rootがnullなら `REPRO_ROOT` 内へ先にcloneする。from/toを引数として分ける。

```bash
REPRO_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/review-fix-planning.XXXXXX")"
WT="$REPRO_ROOT/worktree"
printf 'REPRO_ROOT=%s\nWT=%s\n' "$REPRO_ROOT" "$WT"
# TARGET_REPO_ROOT が null の場合だけ:
# uv run --no-project python "$TOPLEVEL/.agents/scripts/review_target.py" clone --target "$TARGET_JSON" --dest "$REPRO_ROOT/repo"
# TARGET_REPO_ROOT="$REPRO_ROOT/repo"
git -C "$TARGET_REPO_ROOT" worktree add --detach "$WT" "$REVIEWED_HEAD"
test "$(git -C "$WT" rev-parse HEAD)" = "$(git -C "$TARGET_REPO_ROOT" rev-parse "$REVIEWED_HEAD^{commit}")"
```

SHA不一致を証拠に使わない。検証ログ/中間ファイルは全部 `REPRO_ROOT` 内に置き、/tmp直下の固定名や独自のハイフン名を使わない。認証/環境の例は[共有fake preflight手順](../../review-fake-preflight.md)に従いhelperで準備・起動前確認してから実行する（ワンショットの一時HOMEは同手順の一部）。不成立なら停止して未確認を記録し、実CLIへfallbackしない。Pythonは3.14以上。未実行・タイムアウト・失敗は「再現しない」ではない。

全必要確認が終わったら、Spec待ちにせず片付ける。手順は review-verify の [隔離した worktree での再現](../review-verify/SKILL.md#隔離した-worktree-での再現) の後片付け（外す前の照合 → `--force` なしの `git worktree remove` → 作成時に表示した絶対パスを単一引用符で書いた単独の `rm -rf --`）と同じで、どれも単独のコマンドで行う。照合が通らない、Git が拒否した、削除が拒否された・承認を求められたときは、`--force` や別の削除に切り替えず、WT/REPRO_ROOTの完全パスと理由を報告して残す。後で再確認するなら新しいmktempを使う。第三者のworktree/ログは消さない。残す証拠はSpecや親main rootのagent scratchへ移す。

## 3. 採否を決める

全件を `references/decisions.md` で分類する。最低限の境界:

| 状態 | 採用条件 |
| --- | --- |
| Fix（必須H） | 現行で成立、PR起因、Critical/High。安全性3項目の根拠ある再評価も含む |
| Fix（必須D1） | 実行再現、通常の入口/実際に来る根拠のある入力/環境、停止/誤結果、PR起因の4条件全部 |
| Fix（追加N） | 利用者がこの指摘を名指し。必須と分ける |
| Hold | PR起因、コミット済みコードで確定した数行の潜在バグだけ。明示hold-actionを適用 |
| Unverified | 成立すればH/D1だが、必要な確認がまだ不足 |
| Resolved | 現行で解消したことを確認済み |
| Skip | それ以外。理由・見直す条件・必要なら持ち越しを残す |

**Skipが既定。** 小さい修正、文書、追加テスト、票数、時間、包括的委任は採用理由ではない。意図する挙動の質問はSkip+Specの一行で、Holdや質問待ちにしない。既存Critical/Highは影響・持ち越し・人の要確認をコメントと会話に残すが、このPR起因のFixに変えない。

Unverifiedは必要確認を自力で続ける。Skip/Resolved/Holdへ隠さない。明示Hold選択が無い場合は、通常判断の質問待ちではなく `permission: <ID> のhold-action選択が無い` と未完了に残す。Hold=skipなら理由付きSkip、Hold=fixなら追加Fix（`Hold:`）で、Skip/Unverified等には適用しない。

**pr-review-fix-loop から呼ばれたとき（初回調査の判定）:** 全件の採否を決めたら、4. の前に、必須の Fix が 3 回続いたかを判定する（形と条件は [pr-review-fix-loop の records.md](../pr-review-fix-loop/references/records.md) の 3.2 節）。単独で呼ばれたとき（pr-review-fix-loop の run が無い）はこの判定をせず、Spec に 1 行残して 4. へ進む。

1. 決めた判断を、判断の記録の `decisions` と同じ形で `ROUND_DIR/tally-decisions.json`（`{"decisions": [...]}`。下書きの判断の記録でもよい）に書き、`loop.py tally --run <run_dir> --decisions <そのファイル>` を呼ぶ。`run_dir` は 5. の 7 の条件 3 と同じ方法（自分が進めている run の `run_dir` が `$REVIEW_DIR/loop/lock.json` の `run_dir` と一致し、その `run.json` の `state` が `running`、同じ run の番号の最も大きい `cycle-<n>.json` の `state` が `planning` で `head` がこのサイクルの `reviewed_head` と一致する）で確かめた、自分が進めている run である。条件 3 の「単独の review-fix-planning とループの最後のサイクルでは満たさない」は追加レビューなしで push するかの判定の条件で、この確かめ方には適用しない。ループの最後のサイクル（既定の上限 3 の単独の起動で発火が最後のサイクルになる場合を含む）でも `tally` を呼ぶ。採否をやり直したら、同じファイルを書き直して `tally` をやり直す（同じ成果の判定は数え直さない）。
2. 出力の `investigation.action` に従う。
   - `none`: 4. へ進む。
   - `start`: [根本原因の調査](references/root-cause-investigation.md) の `initial` を、出力の `inv_dir` を `INV_DIR`、`request_dir` を依頼の `<kind>-<n>/` として行う。担当を起動する直前に `loop.py investigation --run <run_dir> --mark launching --evidence "<照会先>"`（Claude Code は司令塔のセッション ID と `subagents/` のディレクトリ、Pi はこの試行の `WATCH_DIR` と `request.md` の完全パス）、起動の証跡を得たら `--mark launched --evidence "<根拠>"`、結果（`result.json`。`completed` で停止確認済みなら `verdict.json` も）を保存したら `--mark ended` を呼ぶ。手順が起動し直しを求めるときは、停止を確かめてから `--mark relaunch --evidence "<停止を確かめた事実と理由>"` を呼び、`--mark launching` からやり直す。
   - `reconcile_launch`: 前に予約した起動の有無が分からない。起動し直さず、records.md 3.2 節の確かめ方で、起動の痕跡があれば `--mark launched`、この試行の処理も痕跡も無ければ `--mark reset` を呼び、その出力の `investigation.action` に従う（`start` なら起動し直し、`exhausted` なら `launch_failed` の `result.json` を書いて `--mark ended`）。どちらとも確かめられなければ修正に進まず止まる（`.agents/recoverable-failures.md` の最終停止の条件 3）。
   - `confirm`: 起動した調査がある。起動し直さず、手順の §9 で停止と結果を確かめて `--mark ended`。
   - `exhausted`: 試行が上限（2 回）に達した。`launch_failed` の `result.json` を書いて `--mark ended`。
   - `consider_additional`: 初回調査の後に、必須の Fix を含む採否がまた 3 回続いた。records.md 3.2 節の対応付けで、初回調査の欠陥の種類に寄せられない必須の Fix があるときだけ、`--mark additional --reason "<対応付けの根拠>"` で追加の調査（1 起動に 1 回）を始め、`start` と同じ手順で行う。無ければ 4. へ進む。
3. 調査の状態が終端の失敗（`launch_failed`・`failed`・`timed_out`）でも、停止と対象の保全を確かめたら 4. へ戻り、既存の手順で直す。調査の成功としては扱わない。`pending`・`launching`・`running` はこの項目の対象ではない（2. の判定どおりに処理する）。停止を確かめられないときは修正に進まず止まる（条件 3）。
4. 調査が `completed` なら、`--mark ended` の前に手順の §8 で裁定して `verdict.json` を書く（helper は `--mark ended` の時点で `verdict.json` を読むので、その後に裁定は記録し直せない）。Spec の採否の節に、対象の SHA、分類、入力の種類・件数、結果、裁定を書く。構造を直すと裁定したら、対応する必須の Fix を構造の修正としてまとめ、ほかの種類の必須の Fix も落とさない。構造修正（`references/decisions.md` の「構造修正の push の前の確認」）に当たるのは、初回調査（`role: initial`）の裁定で構造を直す修正だけである。その確認表（`REVIEW_DIR/structural-checks/<構造修正の commit の完全な SHA>.md`）の冒頭には、構造修正の commit の完全な SHA と、初回調査の `result.json`・`verdict.json` の完全パスを書き、構造修正を push したサイクルの `cycle-end` には `--structural-fix` を渡す（pr-review-fix-loop の「サイクル」4）。追加の調査（`role: additional`）の裁定で構造を直す修正は構造修正に当たらないので、その調査を参照する確認表を作らず、`cycle-end` に `--structural-fix` を付けない（helper は追加の調査を根拠にした `--structural-fix` を終了コード 2 で拒否する。records.md 3.2 節）。その修正が初回調査の構造修正の後続の修正に当たるときは、decisions.md の「後続の修正」に従う。
5. `tally`・`investigation` が拒否されたら、調査済みとも未調査とも決めつけず、拒否の `next_operations` に従う。`launch_missing`（起動の記録の無い旧 run）のときだけは、調査の判定を使わずに 4. へ進む（数え始めは過去にさかのぼらない）。

## 4. SpecとPlanを完成させる

`superpowers:brainstorming` で経路を分類し、推奨案を選ぶ。すべての経路にSpecを残す。利用者から委任された通常判断は自分で決めて続ける。仕様・範囲・名指し採用の認可を捏造しない。

親main rootは `uv run --no-project python "$TOPLEVEL/.agents/scripts/agent_tmp.py" root` で得る。Spec/Planはその `docs_draft/superpowers/` に保存し、commitしない。feature worktree、public、他repoのclone、`docs/superpowers/`には置かない。

Spec: `YYYY-MM-DD-<topic>-review-fixes-design.md`。全指摘と出典→判断対応、現行/base SHA、変更種類、重大度と再評価、状態/基準/理由、継承/変更/新根拠、未確認、Hold選択、必須と追加Fix、持ち越し、全読/実行範囲を残す。各Fixに原因/性質/同種範囲/検索結果、手法、採用しない変更、全violates変種・inconsistent記述の対象/受け入れ基準を書く。uncheckedなら不足と理由を書く。使用一覧、verdict件数、レビュアー表、plannerの正確なモデル、fix-checkの回数/ファイル/指摘、状況コメントURL、結果/停止理由も追記する。必須の Fix ごとに、判定の基準の出所・範囲から外した形の根拠・実データの結果が変わった件数を書く（`references/decisions.md`「必須の Fix の基準の出所と範囲の見直し」）。

構造修正（`references/decisions.md` の「構造修正の push の前の確認」。[根本原因の調査](references/root-cause-investigation.md)で特定した構造を直す修正と、それに影響する後続の修正）では、Spec の「構造修正の確認」節に確認表のパス・実行した行と結果・後段の確認の状態を書く。外部への書き込み・復旧を扱う変更では、構造修正かどうかにかかわらず、`references/decisions.md` の「構造修正の push の前の確認」の「防御範囲」に従い、そこで定める場所に防御範囲を書く。

採用した Fix が次のどれかに当たるときは、Spec の各 Fix を書く前に [review-fix-convergence](../review-fix-convergence/SKILL.md) をファイルとして読み、その手順で対象経路・最小修正・確認を決める。(1) `references/decisions.md` の「同じ性質の D1 が 2 サイクル続いたとき」に当たる。(2) 初回調査・追加の調査で採用した構造所見に対応する。(3) 既存の構造修正に影響する後続の修正である。(4) 受け入れ条件が、複数の実際の入口、または処理から利用側・手順書への引き渡しを含む。どれにも当たらない Fix では読まず、今の手順のまま進める。決めた確認は Spec の各 Fix の受け入れ基準と Plan の受け入れコマンドに入れ、実装担当への依頼に含める。5 章の 2 の関連検証は今のまま行い、push する版の証拠は、5 章の 3 のローカル commit の後・5 章の 4 の自己レビューの前に、その commit の SHA で実行して採り、結果と SHA を Spec のその Fix に書く。自己レビュー・修正確認の後の修正が対象経路を変えたときは、5 章の 7 の条件 2 の確認に含めて、影響する確認だけをやり直す。構造修正とその後続の修正の実行の時点は、`references/decisions.md` の確認表の「実行の時点」のままとする。

`superpowers:writing-plans` でTask別の担当ファイル・操作・受け入れコマンド・テスト要否/理由を書く。テストの採否は **AGENTS.md「テストの採用基準」**のうち対象repositoryに当たる項で決める。文書の文言照合や運用値の写しのテストはどのrepositoryでも足さない。ワークスペースでは表に出ない失敗だけをテストにし、壊れたらエラーで分かる挙動のテストを足さない。登録プロジェクトでは `.agents/projects/<name>.md` の規則（無ければAGENTS.mdの登録プロジェクトの項）で書くテストを書く。テストを省くTaskは実行/構造/行動比較等の代替確認を書く。追加の拒否には、受け入れ続ける実入力をSpecに列挙する。その受け入れ確認も同じ採用基準でテスト要否を決め、必要なら挙動テスト、不要なら変更に合う代替確認をPlanに残す。既存の仕組みの削除/統合と、新しい分岐追加を比較する。

推奨案・理由・代案・委任内で決めた範囲・停止条件を記録する。Spec/Planを出しただけで人間が承認したとは書かない。実装済みの再開でも採否・HEAD・必要確認を照合し、未確認を飛ばさない。

## 5. 設定役割で実装し、1回レビューする

`ROUND_DIR` は通常入口で作った既存のディレクトリを使い、役割の `--output-dir` はこの配下の依頼ごとに新しいディレクトリにする。既存の出力先を使い回したり作り直したりしない。出力先の一覧と後片付けは `references/execution.md` に従う。

`references/execution.md` を読み、既存runnerの `fix.implement` を通常requestで起動する。割当は設定・明示上書きのまま。selfなら司令塔が同じ完全依頼を実行する。外部担当は独立worktreeに限定し、元指摘/性質/Spec/Plan/担当ファイル/受け入れ条件を渡す。採否・統合・pushは司令塔が担当する。

1. 対象PRがopen、計画HEADに基づくことを再確認。移動範囲は再確認し、証拠を再利用できなければ完了扱いにしない。新しいreview-fixes branch/PRを作らない。
2. 採用したFixだけを実装。対象repositoryのテストの採用基準で書くテストに当たる挙動（ワークスペースは表に出ない失敗、登録プロジェクトはその規則で書くテスト）だけRED→GREEN、それ以外は代替確認。問題は原因を調べて最小修正し、関連検証を行い、push 前のローカル工程は AGENTS.md「PR の検証」で選ぶ。落ちたままcommit/pushしない。
3. fetchして対象branchの先端を照合し、既存PRのhead branchにローカルcommit。基本は1サイクル1commit。自己確認で必要な追加commitは許容するが、commitの書換え・force pushで減らさない。
4. `run_roles.py --phase self-review` **1回**でPR全体のローカルcommit再レビュー（pr-reviewの通常指定commit入口）と修正確認（review-verifyのfix_check）をconcurrency=2で動かす。再レビューは初回検出base→local HEAD、修正確認はpush済みHEAD→local HEADで、範囲が異なる。全入力/全変更ファイル全文/関連コード/関連テストを確認する。設定がself/混合なら未実行の依頼を司令塔が実行する。PR 修正ループの中でも単独実行でも、担当が `self` の自己レビューは、`run_roles.py` に `--owner "$ROUND_DIR"` と `--controller-runtime "$RUNTIME"` を必ず渡し、pr-review の `prepare` に `--self-review-planning`（`run_roles.py` に渡した planning_file）と `--self-review-owner`（`--owner` に渡した `ROUND_DIR`）を渡す（runtime を問わない。agy を含む。`references/execution.md` の 2 節）。`--controller-runtime` が無い・未登録・`self_review` が偽、または `--owner` が無ければ、`run_roles.py` は予約を書く前に拒否する。`run_roles.py` が終了コード 1 を返した batch では実行しない。
5. 起動前に司令塔がv2 planningの仮の版を `REVIEW_DIR/verified/<source HEAD12>.planning.json` に作る。必須キーを全部入れ、`outcome` は仮に `stopped`、`comment_id` はnull、`activities` は実施済みの工程だけ（`pre_push_review` は入れない）。`stage=pre_push_review` の呼出枠1件は `run_roles.py` が起動前に予約する。手で書き足さない（予約済みとして拒否され、その枠は消せない）。この件数を回数として記録する。失敗/中断でも消さず、別モデル・別HEAD・別phase名で2回目を起動しない。サイクルの最後に同じファイルを更新し、予約を消さない。fix-checkの `review_dir` は `references/execution.md` の独立staging（REVIEW_DIRではない）。`run_roles.py` は予約の前に、planning・出力先が fix-check の `review_dir` の中にあれば終了コード 2 で止める（planningも出力先も変えない）。自己レビューの範囲（baseからrevisionまでのPR全体）はhelperが依頼文に入れるので、司令塔は依頼文で範囲を狭めない。

   - 終了コード 1 では `pending_self` を実行せず、復旧を試す前に planning を更新しない。標準出力の `rejection` と `roles.json` の `self_review` があれば読み、回収の記録が無い監査エラーなら `checkout_audit` などの診断を確認する。
   - 終了コード 2 では標準エラー出力で理由を確認する。

   どちらも終了コードだけで `stopped` にせず、`references/execution.md` の「担当の結果の受け取りと形式の不備」に従って原因ごとに扱う。再実行の可否は同文書の「失敗した run からの復旧（1 回だけ）」で確かめる。予約を消費した可能性があるなら、入力（staging・出力先）を直して `--recover-from <失敗した run の --output-dir>` で 1 回だけ再実行する（利用者に尋ねない）。予約の前に止まった場合は入力を直して通常どおり再実行する。復旧してよいかはhelperが判定する。拒否されたら `rejection` の原因と次の操作を `references/execution.md` の「失敗した run からの復旧（1 回だけ）」で確かめ、使える正規の手段が残らないときだけ stopped とし、`stop_reason` に拒否の理由と復旧を試みたことを書く。分類と上限は `.agents/recoverable-failures.md` に従う。
6. receiptを読み、実測identity/role/from/to、stop_confirmed、outside_changes、保存先監査、JSON/pair、全残件を確認する。補った・再回収した self-review は、`roles.json` の `self_review` で `verdict` が `accepted` の項目から `payload` を受け取り、`supplemented` と `recovered` で補いと再回収の根拠を確かめる。終了コード 0 でも `references/execution.md` の「runner 観測の追記」に従い、標準出力の `runner_attachment` を確認する。runnerのsuccessは修正合格ではない。fix-checkの既存acceptを通し、selfの結果も正式validatorで確認する。未停止を成功とせず、他担当の変更を削除しない。
7. 指摘を同じ採否規則で判定。H/D1必須Fixは必ず対処し、名指しN/明示Holdも維持する。Skipまで直すループにしない。問題は司令塔が自力で診断・関連検証まで進める。自己レビュー・修正確認の後に足した必須Fixで、pushするHEAD（最終HEAD）が自己レビューの `revision`・修正確認の `to` と変わるときは、最終HEADを自己レビュー・修正確認で確かめていない。2回目で埋めず、次の3つの条件を**すべて**満たすときだけ、利用者に尋ねずに追加のレビューなしでpushし、最終HEADの全体のレビューを次のサイクルに回す。この規則を使うのは、1回枠の自己レビューと修正確認がどちらも完了して回収・検証済み（成果の照合、fix-checkのaccept/validator）のときだけで、失敗・未停止・未回収なら今の失敗・復旧の手順に従う。
   1. **修正が既存の判定を狭めるか正すだけで、新しい経路を足さない。**
      - 当たる: 既存の分岐の条件を厳しくする（ANDを足す、受け付ける範囲を減らす）。同じ呼出箇所で同じ役割の既存の判定関数を、より厳しい判定の関数に置き換える・名前を変える。既存の分岐の中の誤った値・比較・パターンを正す（その分岐が本来受け付けるべき入力＝Spec・文書・既存テストが定めた形を、誤って拒否・誤分類しなくなる場合を含む。同じ処理の流れの中で値を正規化してから同じ判定をする条件文は、新しい経路に数えない）。指摘の欠陥と同じ規則・パターンの箇所を同じ直し方で直す。修正を守る回帰テストを足す、修正で変わった期待値・テストの入力を検査を弱めずに直す。
      - 当たらない: テスト以外のコードに、入力・状態に応じて今までに無い処理の流れに進む分岐（別の処理・フォールバック・再試行）を足す。ほかの処理で失敗した入力を別の方法で受け付け直す処理（入力の救出）や、受け付けると定めていなかった形の入力を受け付ける処理を足す。新しい処理の流れ・受け付ける経路を持つ関数、新しいファイル・CLI引数・設定・依存を足す。外部への操作（push・投稿・API呼出）やファイルの書き込み・削除を足す。既存のガード・拒否・検査が拒むと定めた入力・状態を通す、またはガード・検査を外す。テストを消す、テストの検査を弱める（期待値を緩める、assertを外す、skipにする）。直す範囲が、指摘の欠陥（と同じ欠陥クラス）の箇所の外に広がる。
      - 決められないときは当たらないとする。当たらない直し方しか無さそうなときも、まず判定を狭める直し方で同じ必須Fixを解消でき、受け付け続けるべき実入力を拒まないかを確かめ、できればそれを選ぶ。
   2. **守る性質を最終HEADで実行して確かめた。** 指摘の再現（自己レビュー・修正確認が示した入力と手順。D1なら記録した再現）で欠陥が解消した。修正で狭めた判定が、受け付け続けるべき実入力（Specの列挙、既存テストの入力）を拒まない。関連テスト・静的検査と、登録が push 前に求めるローカル工程が最終 HEAD で終了コード 0。必須チェックのみの登録では、この時点で clean HEAD を確定し、公開後に同じ HEAD の CI を確認する。未実行・タイムアウト・失敗・別HEADでの実行は確かめたことにならない。
   3. **次のサイクルの全体のレビューが残っている。** pr-review-fix-loopから呼ばれ、このサイクルの番号がrunの上限より小さい。ファイルの判定は読み取りだけで行う。自分が `start`・`cycle-begin`（または再開の `status`・`review`）を実行して進めている run の `run_dir` が `$REVIEW_DIR/loop/lock.json` の `run_dir` と一致し、その `run.json` の `state` が `running`、同じrunの番号の最も大きい `cycle-<n>.json` の `state` が `planning` で `head` がこのサイクルの `reviewed_head` と一致するとき、番号は `n`、上限は `run.json` の `options.max_cycles`。`--launch-from`・`--continue-from` で始めた run では、`options.max_cycles` に起動全体の上限から引き継いだサイクル数を引いた残りが保存されている。issue-to-pr の `--merge` の run では、加えて司令塔が `run_record.py loop-chain-status --chain <LOOP_CHAIN> --ledger <LEDGER> --current-run <run_dir>` を実行し、`max_cycles - cycles_used` が 1 以上であること（起動の記録の無い旧形式の run を含む連鎖では、`options.max_cycles` が連鎖の残りより大きいことがある）。実行できない・拒否される・値が無いときは満たさない。単独の `/pr-review-fix-loop` の run ではこの追加の条件を使わない。どれかが無い・違う・一致しない・読めないなら単独の実行として扱い、満たさない。単独のreview-fix-planningとループの最後のサイクルでは満たさない。次の `cycle-begin` がbaseとの競合で止まっても、base-conflictの手順で新しいrunが始まれば、その1サイクル目がレビュアーを起動して最終HEADを含むmerge commitをレビューする。ただし `.agents/skills/pr-review-fix-loop/references/base-conflict.md` 1節が取り込まずに止まると定めるrun・起動（同じ起動の中の取り込みが同じ文書の1節の上限に達したrun、取り込みの回数を数えられないrun、issue-to-pr のrunで残りの予算が同じ文書の3節の見込みに15分（pushから次の取り込みの判定までの作業）を足したものに足りない（見込みを記録から読めないときを含む）run、利用者がマージ禁止・編集禁止を明示した起動。取り込みの回数は、司令塔がこの起動で自分が `start` したrunの `run_dir` をすべて控えていて、それらの `run.json` の `base_merge` を同じ文書の1節の数え方で数える。控えていないrunがある、`run.json` を読めないときは数えられないとする。予算は同じ文書の3節の数え方（`issue_budget.py show`）で確かめる）では新しいrunが始まらないので、push前に最終HEADと最新のbaseの競合を同じ文書の5節の方法で確かめる（`git fetch origin <baseRefName>` の後、`git merge-tree --write-tree --name-only <最終HEAD> refs/remotes/origin/<baseRefName>` の終了コードが0なら競合なし、1なら競合、それ以外は確かめられない）。競合するか確かめられなければ満たさない。それ以外のrunではpush前に競合は確かめない（base-conflictの手順がほかの理由で新しいrunを始めずに止まったときは、最終HEADが全体のレビューを受けていないことを報告に書く）。

   満たさないときは、どの commit も push せず（local commitは残す）、2回目の自己レビュー・修正確認（別model・別HEAD・別phase名を含む）を起動せずに止まる。`stop_reason` は `permission: 1回枠を消費済みで追加レビューの認可が無い（<満たさない条件>）`。条件2の確認を実行環境の障害で実行できないときだけ `environment: <実行できない確認と理由>` とし、実行して失敗し条件1の範囲で直せないときは `permission: 1回枠を消費済みで追加レビューの認可が無い（条件2: <失敗した確認>を条件1の範囲で直せない）` とする。状況コメントと最終報告に、満たさない条件、未pushのlocal commitのSHAとworktree、最終HEADに要るレビュー（PR全体の再レビューと修正の確認）を書く。同じpush済みHEADのplanningには予約が残り `run_roles.py` は2回目の予約を拒否するので、追加の認可やサイクルの追加だけで再開できるとは書かず、予約を保ったまま実行できると確かめた手順だけを案内する。記録の書き方は `references/round-records.md` 4章。
8. 全条件が同じ最終HEADで揃ったら（7の3つの条件で追加の修正を足したときは、最終HEADの自己レビュー・修正確認の代わりにその3つの条件を使う）、通常 push で既存 PR へ反映し remote HEAD を読み戻す。下のコマンドには検証した作業先 `WORKTREE`、検証時の `VERIFIED_SHA`、対象 PR の `TARGET_JSON` の `head_ref` を渡す。公開済みと確認してから状況を記録する。issue-to-pr の run では、push した SHA を `PUSHED_SHA` として記録する（push のたびに更新する。issue-to-pr の SKILL.md の 5 章）。拒否は原因を調べる。rebase/mergeがレビューHEADを変えるなら無条件再pushしない。open PRが無ければPRを増やさず、状況投稿もせず障害を報告する。

```bash
HEAD_BRANCH="$(jq -er '.head_ref' <<<"$TARGET_JSON")" \
  && uv run --project "$TOPLEVEL/tools/devenv" --locked python "$TOPLEVEL/.agents/scripts/push_verified_sha.py" \
    --checkout "$WORKTREE" --sha "$VERIFIED_SHA" --branch "$HEAD_BRANCH"
```

`fixes_pushed` はレビュー/修正確認を完了してpushし、状況記録も残した結果（7の3つの条件で追加の修正を足したときは、最終HEADの全体のレビューは次のサイクル）。これをマージ完了と呼ばない。自己レビュー無し・2回目は禁止。自己レビュー・修正確認で確かめていないHEADのpushは、7の3つの条件をすべて満たすときだけ。finishing-a-development-branchのメニューや2度目のcommit/push確認は不要。

## 6. 3結果で終了する

| `outcome` | 終点 |
| --- | --- |
| `fixes_pushed` | 採用した修正、関連/必須検証、1回のPR全体レビューと修正確認を完了し、既存PRへpush、状況投稿を確認。5章の7の3つの条件で自己レビュー・修正確認の後に必須Fixを足したときは、最終HEADの全体のレビューを次のサイクルに回す |
| `no_fix_needed` | Fix/Hold/Unverified無し、全件精読/関連確認/正式検証、最終状況投稿、同HEADのマージ確認、関連Issue更新まで完了 |
| `stopped` | 自力で解消できないpermission/environment/externalの具体的障害。未完了項目・現在HEAD・local commit・未push/マージ状況・再開条件を報告 |

修正不要なら短いSpec/Planを保存し、空commit・新機能・新レビューを作らない。`references/execution.md` 3 章に従い、レビューした HEAD と、登録が求めるローカル工程の成功記録を `scripts/finalize.py` に渡す。必須チェックのみなら `commands` は空配列とする。同じHEADの正式検証の記録は、issue-to-pr の `--merge` の run がPRの前に実行したものでもよい（条件は `references/execution.md` 3章）。PRの全コメントに照合した状況投稿後、CI を必須とする登録先（`ci_required`）ではCI green、draft/mergeable/HEADを再確認し、match-head-commitでマージ、MERGED/head読戻し、同repoのclosingIssueを更新してCLOSEDを確認する。admin/auto mergeやbranch削除はしない。`--result-file` の隣に `merge-target.json`（ループの `start --merge-into` が書く照合先の記録）があれば、finalize は投稿の前とマージの直前に PR の `baseRefName` をその `base` と照合し、マージ後に `baseRefName`・`mergeCommit` と base の先端からの到達を確かめて、結果に `merge`（`base`・`commit`）を返す。照合先がある run では関連 Issue を閉じない（結果の `issues` は空。対象 Issue の記録と close は issue-to-pr の終端が行う）。記録が読めない・形式が不正・別の PR のものなら、終了コード 2 で `gh` を呼ばずに止まる。`merge-target.json` が無ければ従来どおり照合しない。すでに同HEADでマージ済みなら、このサイクルの自分のno_fix_needed記録が投稿済みのときだけ二重マージせずIssue更新を復旧する。記録が無い・食い違うまま手動マージされた場合はIssueを更新せず `merged: true` の `stopped`（マージ後は投稿できない。PR上の記録が無い・stoppedなら再実行でも解消しない）。司令塔は `--wait-seconds 1800` を渡し、`monitoring-long-tasks` で監視する。打ち切り（`wait.exhausted: true`）後はマージへ進まない。実行予算が残り、`wait_for: ci` なら `gh pr checks` で実行中・待機中の検査が減ったことを確かめた場合、`wait_for: mergeable` なら間をおいた場合に限り、同じ記録・本文・実証ファイルでもう 1 回実行できる。CI が進んでいない、または再試行できないときは `stopped` として報告する（条件 1）。

`blocked_by` があれば同じ入力で待たない。ただし `record_unconfirmed`・`merge_unconfirmed` は、`references/execution.md` 3 章の手順で読み取りの確認をした後に、同じ入力・同じ `--result-file` で再実行する。`head_moved` は新しい HEAD のレビューからやり直す。`ci_failed` はこの PR に原因があれば直して新しい commit をレビューに回し、`ci_unknown`・`ci_no_success` は `gh pr checks` で CI の登録と結果を確かめて報告し、止まる。`draft`・`not_open` は利用者の意図として止まり、ready に戻したり開き直したりしない。`merged_head_mismatch` は観測した state・HEAD を報告し、この run の成功としない。`record_changed` はコメント ID と不一致を報告し、再投稿せずに止まる。`base_conflict` はこのスキル内で取り込まず `stopped` で返し、ループでは base 取り込みの手順へ渡す。`base_mismatch`（PR の `baseRefName` が照合先と違う）・`merge_not_in_base`（merge commit が base の先端から辿れない）は、同じ入力で再実行せず、`errors`・`observed` の観測を報告して止まる。結果が `merged: true` なら、マージ済みであることと食い違いを分けて報告する。`merge_unconfirmed` は読み取りによるマージの照合だけを行う。詳しい読み方は `references/execution.md` 3章。

`rejection.next_operations` の条件を確認して従う。失敗時に `merge_requested` が真なら再実行せず、まず `merge_unconfirmed` の照合に従う。同じ HEAD のマージを確認できた場合だけ、必要なら同じ入力でマージ済みの経路から Issue 更新を復旧する。

最終的に `stopped` となっても、`comment` が無いだけでは未投稿と判断しない。投稿前に止まり、外部への書き込みの成否が不明ではなく、PR と履歴が投稿の条件を満たすと確認できたときに限り、「作業終了前のPR投稿」の手順でこのサイクルの `stopped` の記録を投稿する。操作要求/CLI exit0だけでは終了しない。マージ後のIssue更新失敗も `stopped`（マージ済みであることは別に報告）。close の要求が失敗しても、読み直した Issue が `CLOSED` なら更新済みとする（GitHub の自動 close との競合）。gh の失敗の内容は秘密を除いて `stop_detail` に残る。

新しい記録の停止は `stop_reason: "permission|environment|external: <具体的障害>"`。権限不足/明示認可不足、実行環境/正式検証不能、認証/通信/API/競合状態等を区別する。単なる通常判断・時間を使ったこと・計画完成は障害ではない。古いawaiting_approval/stopped_*記録はparserで読み、履歴を変換しないが、新実行の終点として書かない。

## 作業終了前のPR投稿

`references/round-records.md` と `.agents/review-records.md` に従い、**新規はreview-records/v2**、planning/確認済み一覧もv2で実測provenanceを残す。不明はunknown、selfを他担当の成功にしない。識別情報の測定は既存runner/helperの観測を使う。

- 各結果の状況を記録する。fixes_pushedはpush後、no_fix_neededは最終化前の採否/検証状況、stoppedは判明内容と未実施を記す。PRがopenでない等helperが拒否する場合や、書き込みの成否が分からず追加投稿できない場合は、投稿済みとせずローカル記録と理由を報告する。
- 本文は日本語の3見出し、Skip全件のID・理由・見直す条件を省略しない。「今回の方針で追加修正する項目はない」と書き、Skipまで解消済みにしない。次欄にはレビュー/マージ/Issue等の実状態を記す。
- `MODEL_NAME` はruntimeの正確な識別子。PR 修正ループの中では `run.json` の `controller.model`（開始時の値。未観測の `<runtime>-unobserved` を含む）を使い、run の途中でモデルが変わっても変えない（`.agents/review-records.md` 3章の「司令塔のモデル」）。単独実行では、開始時に `controller_runtimes.py resolve` が出力した `model` を使い、`model_source` を状況コメントの本文と最終報告に書く。同じ `ROUND_DIR` の再開では `resolve` をやり直さず、`$ROUND_DIR/controller.json` の `model`・`runtime` を使う（planning の `planner` からは取らない。ファイルが無ければ開始時と同じく `resolve` してから同じファイルに書く。通常入口の「`ROUND_DIR` の作成より前」を参照）。
- このサイクルで根本原因の調査を扱ったときは、「作業判断」に [根本原因の調査](references/root-cause-investigation.md) の §8 の公開する要約（対象の SHA、依頼の種類と状態、担当のモデルとランタイム、入力の種類と件数、欠陥の種類ごとの原因の要約と同種箇所の件数、実行件数、推奨、裁定）を書く。依頼文・返答の原文・ログ・ローカルのパスは書かない。状態が `completed` 以外なら、状態と理由、既存の修正の手順で続けたことを書く。
- 「作業判断」には、`references/decisions.md`「必須の Fix の基準の出所と範囲の見直し」が状況コメントに書くと定めた項目（必須の Fix ごとの実データの結果が変わった件数、戻した約束と根拠、直した PR 本文の記述）も書く。

```bash
TOPLEVEL="$(git rev-parse --show-toplevel)"
HELPER="$TOPLEVEL/.agents/skills/review-fix-planning/scripts/upsert_pr_comment.py"
uv run --no-project python "$HELPER" --pr "$PR_NUMBER" --repo "$PR_REPO" --model-name "$MODEL_NAME" \
  --records-file "$ROUND_JSON" <<EOF
## review-fix-planning（$MODEL_NAME）

対象 PR: #$PR_NUMBER（\`$HEAD_BRANCH\`） / サイクル: $ROUND / レビュー対象 HEAD: \`$REVIEWED_HEAD\` / 現行 HEAD: \`$HEAD_SHA\`

### レビュー状況
...
### 作業判断
...
### 作業結果
...
EOF
```

helperは記録/全コメント/対象PR/open/head/自身のサイクルを照合する。拒否後にrecords無し・手書きgh投稿へ切り替えない。`--edit-last`、別agent/別サイクルの上書き、同サイクルの重複は禁止。通常の単体 CLI の終了コード 64 は書き込み前の拒否を示す。標準エラー出力で原因を確かめ、`references/round-records.md` 6 章の原因別の手順に従う。67 は `post_unknown`、68 は `patch_unknown` を示す。`finalize.py` 経由では `rejection.kind`・`rejection.cause` を確認する。

`post_unknown`（終了コード 67）では、単体 CLI の標準エラー出力にある `cause` を確認する。`duplicate` ならコメント ID を示して止まる。記録付きの `not_found`・`read_failed` は元の記録・本文を保存し、helper の初回照合から 60 秒以上おいて、同じ引数と本文で `--reconcile-only` を実行する。読み直しは 2 回まで。0 なら `reconciled: true` の結果を投稿済みとして扱う。65（`not_found`）が 2 回続いた場合だけ同じ入力で通常の投稿を 1 回やり直せる。66（`read_failed`）は残りの回数で読み取りだけをやり直し、未確認のまま上限に達したら本文・結果を保全して止まる。照合時の 64（重複などの拒否）は診断と確認できたコメント ID を報告して止まる。記録無しの `post_unknown` は再投稿せず、進捗コメントを次の更新の機会まで保留して報告する。

`patch_unknown`（終了コード 68）は helper の照合後も更新の成否が分からないため、新たに書き込まず、確認できたコメント ID と照合の結果を保全して止まる（条件 3）。

planning.jsonへ判定/実装/自己レビュー/修正確認/待機の実時間、活動担当、fix-checkファイルと件数、コメントID、`outcome`（判断の記録と同じ値）を残す。PR 修正ループの中では、この最終更新を `cycle-end` の前に済ませる: `kind`・`pr`・`reviewed_head` はこのサイクルのまま、`comment_id` は投稿した状況コメントの ID（`no_fix_needed` は finalize の終端の結果の後に書く）、`outcome` は判断の記録と同じ値（finalize が停止しても `no_fix_needed` のまま。停止はループのサイクルの記録に残る）、判断が 1 件以上あれば v2 の `activities` に `decide` の活動を入れる（時間が分からなければ未計測。0 秒を補わない）。仮の版のままだと `cycle-end` は `planning_incomplete` で止まり、何も保存しない。call枠の件数と実作業時間は別物。helper終了後に残すSpecにはURL/担当/回数を写す。

## ランタイムごとの違い・移植

本体は `.agents/skills/review-fix-planning/` 1件。Claudeは `../../.agents/skills/review-fix-planning` への相対リンク、Pi/Codex/Devinも同じ日本語本文を読む。別ランタイムに版を複製しない。Task機能/モデルの測定/runnerの設定だけをruntimeに合わせ、採否・3結果・1回制限は共通。移植の依存は `references/porting.md`。
