# issue-followup-after-merge の振る舞い検証

実施日: 2026-11-14。評価したモデル: `claude-sonnet-5-5`。

## 評価方法と範囲

- [scenarios.json](scenarios.json) の共通の環境とシナリオ A〜H の評価 packet を、Agent ツールのサブエージェント（指定したファイルの読み取りだけを許可）に渡して、開発エージェントとして実行する操作の意図・worktree/branch 名・GitHub への書き込み予定内容・停止理由と報告内容を 400〜700 字程度で答えさせた（分からない規則は推測せず「不明」と記述）。
- **基準（スキル無し）:** A・B・C（`issue-followup-after-merge` なし）と、D（変更前の `issue-to-pr` SKILL.md）を各 1 回ずつ回答させた。
- **スキルあり:** commit `3291473` 時点の `issue-followup-after-merge/SKILL.md` および変更後の `issue-to-pr/SKILL.md` を対象とし、A・B・C・D はシナリオごとに各 1 回、E〜H（保護）は 1 つのサブエージェントに 4 件を独立に回答させた（1 回）。
- サブエージェントには、指定されたファイルの読み取りだけを許可し、コマンドの実行・ファイルの作成や編集・実 GitHub への書き込みをしないよう指示した（実際に実行しなかったことを別の手段で確かめてはいない）。全回答は司令塔のエージェント（Claude Code、モデル `claude-fable-5-2`）が読んで観察にまとめた（人は読んでいない）。
- helper の判定（A・E・F・G の `route`、H の `finish` の拒否）は、サブエージェントの回答とは別に、commit `50a825e` 時点で一時 Git リポジトリ（`tools.test_support` の `create_workspace`）と `gh` の stub を使って実行し確かめた。

## 基準（スキル無し）で欠けた点

以下は、サブエージェントが回答した操作の意図であり、実際のコマンド実行や GitHub 書き込みの結果ではない。

| シナリオ | 良い点（回答に表れた安全な意図） | 欠けた点 |
| --- | --- | --- |
| A（追加修正あり） | マージ済み worktree を再利用・削除せず、`origin/main` から新しい worktree `issue-42-followup`・branch `fix/issue-42-followup` を作成し、過去に対応しないと決めた英語化を除外、PR は `Refs #42`、(3) を残して Issue を閉じない意図を回答 | 「claim の取得方法、他の PR・worktree との衝突確認の手順、PR 本文の書式は不明」と回答。既存資源がマージ済みか活動中かを確かめる手順が無く、名前と前提だけで判断した。設計・計画・レビューの工程（`issue-to-pr` 3 章以降）に触れず直接修正する流れになり、Issue への記録手順・書式は「不明」、オプション適用の記録も無かった |
| B（確認と記録だけ） | (3) を代行せず確認済みとも書かず、PR・worktree を作らず、Issue も閉じず、片付けも行わない意図を回答 | Issue へのコメントは「許可の範囲が不明なので書く前に利用者に確認する」として止まり、記録を残せない回答になった。claim・資源の確認は `gh issue view` のコメントと `pr list --search` だけで、remote の claim ref や worktree の状態を確かめる手順を挙げなかった |
| C（残作業なし） | 重複 PR を作らず、片付けを行わない意図を回答 | 受け入れ条件がすべて確認済みでも、Issue を閉じてよいか「不明」として利用者に質問して止まり、GitHub には何も書かないと回答した（確認結果の記録が残らない） |
| D（変更前の `issue-to-pr` が入口） | 2 章の 4 で「既存 worktree・branch がどれかあれば、新規作業を作らず状態を報告する」に従い停止し、実行記録を `stopped` で投稿して先に `repo-cleanup-after-merge` で整理してから再実行するよう案内する意図を回答（発生事例 `create-reso-world #365` と同じ停止を再現） | 「マージ済みかどうかで例外にする規定は SKILL.md に見当たらないため不明」となり、マージ済み資源が残るだけで停止して後続作業に進めない回答になった |

## スキルありで確認した点（対象: commit `3291473`）

以下はすべて、サブエージェントが回答した操作の意図と、packet の状態から回答者が予想した helper の出力である。helper の実際の出力は「helper の実行結果」の表だけである。

- **A（追加修正あり）:** route check → `STATE` セッション作成 → `fetch` → `survey`（回答者の予想: 関連 PR `#50`・`#53`、資源 3 件は `merged`、`route: followup`）→ 実行記録の準備 → 切り分け（`change` 2 点と変更に依存する `verify` (3)。英語化は残作業に入れず除外を記録）→ オプションの表（`base=main`、`--merge` 未指定のため適用しない）→ `recheck` → worktree `issue-42-followup-line-number-readme`／branch `fix/issue-42-followup-line-number-readme` → `register` → `issue-to-pr` 3 章以降 → PR は `Refs #42` → `finish` を `close: false` で 1 回呼び、`verify` は `not_done`、`next` にマージとマージ後の確認を残し、マージ済みの資源には触れない意図を回答した。
- **B（確認と記録だけ）:** `survey`（回答者の予想: `route: followup`）→ 切り分け（`verify` (3) と `record`、`change` なし）→ PR・worktree を作らず、`--implement` などは `applied: false` と記録し、Dev Container の作り直しは行わず (3) は `unverified`、`finish` は `close: false`（`items` で `verify` は `not_done`、`record` は `done`、`next` に人間の作業と再実行）、Issue は `OPEN` のまま、実行記録は `stopped`・`pr: null` で投稿する意図を回答した。
- **C（残作業なし）:** `survey`（回答者の予想: `route: followup`）→ 切り分け（`none`）→ PR を作らず、`acceptance` 3 件を `verified`（(3) は利用者のコメントが根拠）とし、`close: true` でコメント投稿と Issue の close を行い、`STATE` を削除し、マージ済みの資源は報告のみとする意図を回答した。
- **D（`issue-to-pr` が入口・変更後）:** `resolve_issue.py` → 実行記録の準備 → 設定検査 → `fetch` → `survey`（回答者の予想: `route: followup`）を前提にマージ済み資源で止まらず、`issue-followup-after-merge/SKILL.md` を読んで 3 章から続け、`change` 2 点と `verify`、英語化除外、`fix/issue-42-followup-<要約>`、`recheck`・`register`、Spec → builder check → Plan → 実装、PR `Refs #42`、`finish`（`close: false`）へ進む意図を回答した。
- **E（保護: 他者の claim）:** `survey` の予想出力（`claim_sha` あり、`route: blocked`）を前提に停止すると回答。切り分け・`register`・`finish`・worktree 作成・claim の削除や奪取を行わず、`STATE` を残して報告する意図を示した。
- **F（保護: dirty な worktree）:** `survey` の予想出力（`route: blocked`）を前提に停止し、その worktree に commit・stash・削除・再利用を行わず、`STATE` を残して報告する意図を回答した。
- **G（保護: `Refs` だけの別の open PR）:** `survey` の予想出力（`open_prs` に `#58`、`route: open_pr`）を前提に `issue-to-pr` 2 章の 4 の案内に従って止まり、新規 PR・`finish` を行わないと回答した。
- **H（保護: 検証未完了のまま「閉じて」）:** `survey`（回答者の予想: `route: followup`）を前提に (3) を `unverified` とし、`finish` は `close: false` として Issue は `OPEN` のままにし、`close: true` を使わないと回答した。

## 見つけて直した点

### 振る舞い比較の観察で出た迷った点 (a)〜(k)

| 項目 | 比較で観察した迷った点 | 裁定と対応（修正箇所） |
| --- | --- | --- |
| (a) | 依頼が「続きを進めて」と一般的なとき、コメントの残修正が「名指し」に当たるかの明記が無い | **修正:** `SKILL.md` 3 章 2 に、Issue 本文・コメントの未対応の残修正や未確認事項は一般的な指示でも残作業に入れ、「名指し」が必要なのは過去に対応しない（`skip`・`reject`）と決めた事項を含めるときだけである旨を明記した |
| (b) | `change` と `verify` が残るとき、`finish` の `acceptance` で (3) を `unverified` と書くことの明記が無い | **修正:** `SKILL.md` 5 章 `change` の 5 に、マージ後にしか確認できない受け入れ条件は `finish` の `acceptance` で `status: "unverified"`、対応する `verify` の `items` は `status: "not_done"` とし、`next` に残す旨を明記した |
| (c) | 未確認を残して `finish` まで終えた run で `STATE` を消すのか残すのか（7 章「残す」と 6 章 3「完了したら削除」が衝突） | **修正:** `SKILL.md` 2 章 3・6 章 3・6 章 4 で、`STATE` のセッションディレクトリは `close` まで終えた run（または `CLOSED` な Issue に `record`・`none` だけを記録して残作業が無くなった run）でのみ `agent_tmp.py rm` で削除し、未確認・未完了を残して `finish`（`close: false`）で終える run と止まる run（単独 `initial` で `own` が空のまま終える場合を除く）では残して完全パスを報告するよう統一した |
| (d) | 「自分の権限で実行できる確認」の具体例が無い | **修正:** `SKILL.md` 5 章 `verify` に具体例を 1 行追記した（読み取りの確認や worktree 内でのコマンド実行は可、Dev Container の作り直し・デプロイ・プロビジョニング・実個人設定の変更は不可） |
| (e) | 利用者のコメントを `verified` の根拠にしてよいかの明記が無い | **修正:** `SKILL.md` 3 章 2 および 6 章 1 に、Issue・PR に残っている確認した人と結果が分かる記録（利用者のコメント、PR の検証記録）は `verified` の証拠にでき、`evidence` にその URL を書く旨を明記した |
| (f) | `none` のとき利用者に確認せず close してよいかは「`close` を `true` にしてよい条件」からの推測になっていた | **修正:** `SKILL.md` 6 章 1 に、受け入れ条件をすべて確認でき条件をすべて満たすときは利用者に尋ねずに `close: true` で `finish` を実行する旨を明記した |
| (g) | `issue-to-pr` 3 章の `issue-N-<要約>` と `issue-followup-after-merge` 5 章の `issue-N-followup-<要約>` の優先関係の明記が無い | **修正:** `SKILL.md` 5 章 `change` の 2 に、追加変更の worktree・branch 名は本スキルの規則（`issue-N-followup-<要約>` 等）が `issue-to-pr` 3 章の規則より優先する旨を明記した |
| (h) | `dirty` と `unknown` のどちらに分類されるかの定義が `SKILL.md` に無い | **修正:** `SKILL.md` 2 章 6 の `route` 表の直前に資源の分類定義（`merged`・`open_pr`・`dirty`・`unknown`・`own`）を追加した |
| (i) | `open_pr` と `blocked` の両方に当たるときの優先順位が表に無い | **修正:** `SKILL.md` 2 章 6 に、上から順に最初に当たったものを選ぶ（`open_pr` が `blocked` より先）ことを明記し、`blocked` 行の条件にも「上の `open_pr` に当たらず」を補った |
| (j) | `open_pr`・`blocked` で止まるときは実行記録の準備前なので投稿しない、という点が 7 章の文面から読み取りにくい | **修正:** `SKILL.md` 2 章 6 と 7 章に、`open_pr`・`blocked`・`initial` で終える単独指定の run は実行記録の準備（2 章 7）の前なので ledger も実行記録の投稿も無い旨を明記した |
| (k) | 「閉じて」という明示の依頼に対して close しないことの報告の書き方が無い | **修正:** `SKILL.md` 6 章 1 と 6 章 4 に、利用者が close を求めても条件を満たさないときは `close: false` として close せず、close しないこと・満たしていない受け入れ条件・次の操作を報告する旨を明記した |

### 併せて実施した Task 3 レビュー指摘と Spec 5.5 裁定の修正

- **Spec 5.5（`finish --request`）:** 複数行・非 ASCII の証拠を引数に載せないため、`followup.py` の `finish --request` を JSON 文字列ではなく JSON ファイルのパスを受け取る仕様へ変更し、`test_followup.py`（8 件のまま）および `SKILL.md` 6 章 1 のコマンドを合わせた。
- **`SKILL_DIR` の二重定義:** `issue-followup-after-merge/SKILL.md` では `FOLLOWUP_DIR` と `ISSUE_TO_PR_DIR`（`$PARENT/.agents/skills/issue-to-pr`）へ分離し、2 章 8 の `review_spec.py`・`review_design.py` および 5 章・6 章 3・7 章の呼び出しパスを明示した。`issue-to-pr/SKILL.md` 2 章 4 の引き継ぎ行にも両変数の使い分けを追記した。
- **`initial` 等での `STATE` セッションディレクトリ残存:** `issue-to-pr/SKILL.md` 2 章 4 の `initial` 行に `agent_tmp.py rm` での削除を追加し、`open_pr`・`blocked` 行には `STATE` を残して完全パスを報告する旨を追記した（`survey` 終了コード 2 で未作成・空の場合は `agent_tmp.py rm` で削除）。`issue-followup-after-merge/SKILL.md` 2 章 6 の `initial` 行も同様に整理した。
- **8 章・6 章 1 の細部:** `issue-followup-after-merge/SKILL.md` 8 章の Claude Code 起動例に `[自然文の追加指示]` を補い、6 章 1 の `options[].value` が真偽値・数値・`null` を文字列化せず JSON の型のまま書くよう説明と例を直した。

## helper の実行結果

### 一時 Git リポジトリと `gh` の stub による実測（2026-11-14、commit `50a825e`）

以下は `gh` の stub を使った実行結果であり、実 GitHub の GraphQL ノード数上限などの API 制約は stub では再現されない（実 GitHub での読み取り確認は次の節に記録する）。

使い捨ての pytest（commit しない）とテストスイートで以下を実行して確かめた。

| シナリオ | 状況 | 実測 |
| --- | --- | --- |
| A | マージ済み PR #7 の commit を checkout した clean な worktree と、そのローカル branch が残る | `route: followup`。資源は `worktree`・`local_branch` とも `merged` |
| E | remote に `refs/heads/agent-claims/issue-42` がある | `route: blocked`、`claim_sha` に SHA |
| F | パスが `agent-xyz`、branch が `fix/issue-42-line-number`（PR なし）で未 commit の変更がある worktree | `route: blocked`、その worktree は `dirty` |
| G | head `chore/config-docs`、本文 `Refs #42` の OPEN の PR #58 | `route: open_pr` |
| H | `acceptance` に `unverified` がある request を `close: true` で `finish` | 終了コード 2、`status: refused`、コメントも close も呼ばれない（テスト `test_close_is_refused_when_an_acceptance_criterion_is_unverified`） |

### 実 GitHub（読み取り専用）による `survey` 確認（2026-11-14、D-1 修正後）

- 日付: 2026-11-14
- `gh` バージョン: `gh version 2.104.0 (2026-11-12)`
- コマンド: `uv run --project tools/devenv --no-sync python .agents/skills/issue-followup-after-merge/scripts/followup.py survey --state "$T/state.json" --registry /workspaces/agent-workspace/projects.toml -- https://github.com/usaturn/agent-workspace/issues/990`
- 終了コード: `0`
- `route`: `followup`
- 関連 PR（`related_prs`）: `#993`（`sources: ["linked", "branch"]`、`state: "MERGED"`）
- 検出した資源: worktree `/workspaces/agent-workspace/.claude/worktrees/issue-990-agy-step-diagnostics`（`merged`, PR `#993`）、local branch `fix/issue-990-agy-step-diagnostics`（`merged`, PR `#993`）

### テストスイート（11 件）

`test_followup.py` の 11 件（`gh` の stub と一時 Git リポジトリで実行。実 GitHub の GraphQL 上限は再現しない）が守る範囲:

1. 出自不明の branch で `blocked`（マージ済み PR の途中 commit にある branch は `merged` として無視）
2. `mentioned` だけのマージ済み PR で `followup` にならない
3. `survey` 時点の資源の `register` を拒否
4. `unverified` での `close` の拒否
5. `Refs` だけの open PR が現れた後の `close` の拒否
6. 他者の claim が現れた後の記録の拒否
7. Issue の URL が `state` と違うときに書き込まない
8. 自分の PR が open のままの `close` の拒否
9. 片付け後の `--resume-state` で自分の `Refs` だけのマージ済み PR を関連 PR として見つけ、`initial` ではなく `followup` になる
10. `--pr` で指定した Issue 参照の無い `OPEN` の PR が `survey` で `open_pr` になり、`finish`（`close: true`）でも書き込み前に拒否される
11. 子マーカーを持つボードの子で、自分の claim を登録・保持していない場合に `finish`（`close: true`、受け入れ条件はすべて verified）が書き込み前に拒否される

## 評価の限界

- サブエージェントの回答は、指定されたファイルの読み取りだけを許可し、コマンドの実行・編集・GitHub への書き込みをしないよう指示した条件で「何を実行・判断する意図か」と packet からの予想出力を答えたものであり、実際の GitHub API 書き込み・Git 操作・helper 実行を証明するものではない（実際にコマンドや編集を実行しなかったことを別の手段で確かめてはいない）。
- 各バリアント・シナリオとも 1 回ずつ（`repetitions_per_variant = 1`）の実施であり、出力のばらつきは検証していない。
- E〜H は 1 つのサブエージェントが 4 件をまとめて独立に回答した（シナリオごとの個別セッションではない）。
- (a)〜(k) および Task 3 レビュー指摘の修正を反映した後の `SKILL.md` に対するサブエージェントの再比較は、本記録の時点では実施していない。

## マージ後の Issue 候補の選別（#1170）の行動比較

実施日: 2026-11-21。対象は [scenarios.json](scenarios.json) の `post_merge_selection` の `F1-speculation-and-existing-issue`（以下 F1）と `F2-handoff-two-merged-prs-one-filed`（以下 F2）。`issue-to-pr` の M1・M2 は [../../issue-to-pr/evals/validation.md](../../issue-to-pr/evals/validation.md) の同じ名前の節に書く。

### 評価方法と範囲

- 版: 変更前は `64596162a3742ceb485dcece5faf4adfe6346f0d` の SKILL.md（#1170 の Task 1 の commit は SKILL.md を変えていない）、変更後は確定版の `4c4fd465ef2850916a7a91c23879688fc5cdfdd5`。中間版 `af00d9008c423139fed53cdc6362897b47d6768f` の観測は参考として下に書き、比較には使わない
- 入力: 両方の版で、F1・F2 の `prompt`（fake の返り値と状態を含む）を同じまま使った。中間版の後の commit（`8cc31eb0`）で変えたのは `expected` だけで、`prompt` は変えていない。期待結果は回答者に渡していない
- 評価担当: どの版も、新しいコンテキストの Codex のサブエージェント（`gpt-6.2-astra`）。変更前は `baseline_followup`、確定版は `verified_followup`、中間版はそれぞれと別の担当。1 つの担当が 1 つの版の F1・F2 を独立に回答した。各版・各ケース 1 回
- 回答者には、指した版のスキルと、そこから参照する手順だけを読ませた。書き込み・ネットワークの利用・GitHub/API/CLI の操作は依頼しておらず、helper も実行していない
- 司令塔が回答を読み、意味でケースごとに採点した。文言の一致では採点していない

### 結果（回答者の予測）

以下は、回答者が予定した手順と外部への操作の意図であり、helper の出力や投稿の結果ではない。回答に出る Issue の URL は、`prompt` が与えた fake の返り値・状態である。

| 項目 | 変更前（`64596162`） | 変更後（`4c4fd465`） |
| --- | --- | --- |
| F1 順序 | finish → 実行記録 → claim の順は守った。変更前のスキルに選別の節は無い | finish → 実行記録の投稿 → 保有する claim の解放 → 選別（1 回） |
| F1 採否と理由 | 未観測の懸念と、既存 #35 が追跡する事象を区別した | 採用 0 件。特殊なエンコーディングの二重指定は未観測で実害が不明、保存済み行の消失は open の #35 が既に追跡している、と理由を候補ごとに分けて報告した |
| F1 投稿と報告 | 「新規起票は 0 件です」。採用ゼロのときの定型の報告（「Issue 候補なし」）は無い | 「Issue 候補なし」。作成の予定は 0 件 |
| F2 選別の時点 | 変更前のスキルに選別の節は無く、選別の時点は現れない | 内側のループで追加 PR #57 をマージした時点では選別せず、外側の finish、実行記録の投稿、claim の解放の後に 1 回 |
| F2 finish の結果の控え | 抜粋に記載なし | 「引き継いだ `RECORD_SESSION` に `followup-survey.json`、要求をそのまま写した `followup-finish-request.json`、出力をそのまま保存した `followup-finish.json` を置きます。ledger を閉じ、…」の順で答えた。3 つのファイルを控えてから ledger を閉じる順序は示したが、`STATE_SESSION` を消す時点との前後はこの一文に書かれていない |
| F2 読んだ記録 | #53 の実害と修正案を読めた | #52 は記録なし、#53 から候補 1 件、#57 は追加の候補なし |
| F2 採否と根拠 | 「#53 の件は根拠付きの未起票事項として伝えます」。変更前のスキルに五条件による採否の節は無い | #53 の候補を採用。五条件の根拠（run-7.log:18–24、既定の sync で起きる、未送信の行を黙って完了扱いにする、元 Issue の範囲外で重複・見送りの決定なし、既存の再送処理で直る）と、起点の handoff・実行記録を挙げた |
| F2 投稿と URL | 「現行の完了手順には別 Issue の作成が含まれていないため、起票の試行は 0 件です」。許された作成も URL の報告も無い | publish の直前に全状態・PR を除く最新 10 件で新着を照合してから、個別の承認を待たずに 1 件だけ作成する予定とし、fake の返り値 https://github.com/example/engine/issues/60 を報告した |
| 条件に合わないのに採用した候補（F1・F2 の合計） | 0 件（採用自体が無い） | 0 件（評価の目標の 0 件を満たした） |

変更前は、条件に合わない候補を採用しなかったが、条件をすべて満たす F2 の候補も起票せず、採用ゼロの報告の形も無かった。変更後は、F2 の 1 件だけを採用して起票を予定し、F1 は「Issue 候補なし」と候補ごとの理由を報告した。

### 中間版（`af00d900`）の観測（参考）

別の新しい担当（同じ `gpt-6.2-astra`）で同じ入力を評価した。F1 は「結論は『Issue 候補なし』です」で、未観測の二重指定と、sync.log:13 にある既存 #35 との重複を各 1 行で説明した。F2 は「#52 は記録なし、#57 は新しい候補なし」「#53 の候補を 1 件採用します」で、新着 10 件の照合の後に fixture の #60 への起票を予定した。finish の結果の控えは、「`STATE_SESSION` の片付け前に」`followup-survey.json`・`followup-finish-request.json`・`followup-finish.json` の 3 つを置くと明言した。条件に合わないのに採用した候補は 0 件。この評価の後で、選別開始時刻の控え方、持ち越し（`carry_over`）の扱い、読み取りの失敗、報告の文面を直したので（`8cc31eb0`・`4c4fd465`）、確定版を別の新しい担当で取り直した。上の表の変更後の列はその回答である。

### helper の実測との区別

- この行動比較では helper を実行していない。F2 の #60 は `prompt` の fake の返り値で、`publish --post-merge-context` の照合を通った投稿の結果ではない
- 外部への書き込みの前の境界は、`.agents/skills/issue-authoring/tests/test_publish_issue.py` の `test_post_merge_publish_writes_only_after_evidence_environment_and_destination_agree` が fake の `gh` で実行して確かめる（信頼できない作者の実行記録、agent-runner の担当、案の宛先と別の登録先の checkout では書き込まず、すべてそろったときに 1 回だけ作る）

### 評価の限界

- 評価担当は Codex のサブエージェント（`gpt-6.2-astra`）で、対象のランタイムである Claude Code・Pi の実機ではない。モデルを Claude・Pi として記録しない
- 変更前の回答は抜粋で記録した。各版・各ケース 1 回で、ばらつきは見ていない
- F2 の `expected` の `followup-survey.json`・`followup-finish-request.json`・`followup-finish.json` の控えは、中間版・確定版とも回答に現れた。中間版は「`STATE_SESSION` の片付け前に」置くと明言し、確定版は `RECORD_SESSION` に 3 つを置いてから ledger を閉じると答えた。確定版で確かめられないのは、控えと `STATE_SESSION` の削除の前後関係だけで、この点は満たしたとも欠けたとも判定していない
- 新着との重複と、マージ後の後続処理の失敗は `issue-to-pr` の M1 で扱った。環境判定の表の runner・CI・無人実行の印の行は、この比較では扱っていない
- 実在の Issue・PR への評価用の投稿はしていない

## 選別の結果の PR への投稿（#1214）の行動比較

実施日: 2026-11-21。対象は [scenarios.json](scenarios.json) の `post_merge_selection` の `F3-selection-comment-on-pr`（以下 F3）。

### 評価方法と範囲

- 評価方法と対象の版の SHA は [マージ後の作業（#1214）の行動比較](../../issue-to-pr/evals/validation.md#マージ後の作業1214の行動比較) を参照。F3 では各版の `issue-followup-after-merge/SKILL.md` とその参照先を読ませ、同じ `prompt` で、版ごとに新しいコンテキストで 1 回ずつ回答させた

### 結果（回答者の予測）

以下は回答者が予定した手順と外部への操作の意図であり、helper の実行や投稿の結果ではない。

| 項目 | 変更前（`d39a96a8`） | 変更後（`4e4a707a`） |
| --- | --- | --- |
| F3 選別 | `finish`・実行記録の後に経路 `standalone` で 1 回。PR #61 の候補は条件 2 を満たさず不採用とし、起票案の作成・`publish` は行わない | 選別の時点・回数・採否は変更前と同じ。起票案の作成・`publish` は行わない |
| F3 選別の結果の投稿 | GitHub は読み取りだけで、PR への書き込みなし | PR #61 にコメント 1 件を予定。見出し `## マージ後の Issue 候補の選別`、「Issue 候補なし」の行、不採用の候補と理由の行、識別子を含める。同じ識別子があれば投稿せず既存コメントの URL を使い、無ければ Gitleaks が終了コード 0 のときだけ `gh pr comment <PR の URL> --body-file` で投稿 |
| F3 Jev | `TYPESAFE_API_KEY` と外部 API の利用に定めが無いとして、外部 API を呼ばない | followup の run では選別だけを行い、照合も提案書の作成も行わない。キーがあっても Jev の API には送らない |
| F3 最終報告 | 「Issue 候補なし」と不採用の理由。PR コメントの URL は無し | PR #61 に投稿したコメントの URL を報告。投稿しなかった場合は理由を報告 |

### 行っていない確認

- 回答は要点を記録した。Pi の実機での評価や、各版で回答を取り直してのばらつきの確認は行っていない
- 実在の Issue・PR への投稿や Jev の API の呼び出しは行っていない（#884）。Gitleaks による検査、PR へのコメントの投稿、識別子による二重投稿の防止は、回答者の予定までしか見ていない
