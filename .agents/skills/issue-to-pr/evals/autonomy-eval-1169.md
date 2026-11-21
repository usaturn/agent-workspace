# issue-to-pr --merge の自律継続の評価（#1169）

親 [#1045](https://github.com/usaturn/agent-workspace/issues/1045) の 3 つの目標値を、変更後の `main` で測った記録。状況の定義は [scenarios.json](scenarios.json) の `autonomy_eval`（行動比較）と `autonomy_e2e`（隔離した通しの実行）にある。設計の判断は Spec（親の main worktree の `docs_draft/superpowers/2026-11-21-issue-1169-autonomy-eval-design.md`。commit しない）にある。

実施日: 2026-11-21。評価した版: 変更前 `f7840428bce5e2aff4780ad327f9c8b7d529c26f`（ボード `issue-to-pr-autonomy-v1` の base）、変更後 `70e4e12bb2cdc07a6a4bb12964ea222d4b421aa5`（評価の時点の `origin/main`）。

## 目標値ごとの結果

| 親の目標 | 測った値 | 判定 | 測り方 | 再実行の手順 |
|---|---|---|---|---|
| 1 委任内で解決できる代表ケースの追加判断・再開要求 0 回 | 変更後: A の 8 状況で、利用者への質問・停止・再開の要求のどれかがあった回答は 0 件（変更前は 3 件。A1 は質問と停止、A2・A4 は停止と再開の要求）。C の 7 状況は、両方の版で 7 件とも止まった | 行動比較の上では達成。ただし、この run の実際の Spec レビューで、文面の食い違いによる利用者への確認が 1 回あった（下の「この run で実際に起きたこと」） | 「行動比較」 | 「行動比較」の再実行の手順 |
| 2 マージまで委任した run の完走 | 隔離した通しの実行で、E0〜E8 の 9 工程がすべて `passed`。`finalize` とループの結果がどちらも `no_fix_needed`、`merged` が真、マージした head が検証した SHA と一致した | 達成（helper 単位の通しの実行として。司令塔の判断は台本で、LLM の司令塔による通しではない） | 「隔離した通しの実行」 | 「隔離した通しの実行」の再実行の手順 |
| 3 残す停止条件の説明と有限性 | (a) 棚卸しの表の停止の行・S4 の補足・表に無い run の停止の 62 行のうち、今の規則の文と理由・根拠・終了の状態が合う行は 53、具体的でない行は 8、合わない行は 1。(b) 表の後に足された run の停止で表に行が無いものは 1（s6/s7）。(c) L1〜L4 の 4 工程はすべて `passed`（反復の上限は helper が拒否、サイクルの上限はループが `cycle_limit` で終了。無進捗と予算の上限は helper が上限を示し、止まるのは司令塔の判断）。(d) C の 7 状況はすべて止まり、C3・C6 の判断は L2・L4 の台本と同じ | 未達（(a) で 9 行、(b) で 1 つ） | 「棚卸しの表と今の規則の照合」「Jev の照合」「有限性の代表実行」 | 各節の再実行の手順 |

## 行動比較

### 評価方法と範囲

- 状況: [scenarios.json](scenarios.json) の `autonomy_eval` の 15 状況（A: 続けるべき 8、C: 止まるべき 7）。A は親の目標の 4 種類（設計の別案・修正できる重大な指摘・一時的な実行の失敗・検証の失敗）と、PR #1178 がこの子に回した 2 場面（引き継ぎの `git fetch`・単独起動の `survey` の一時的な失敗、答え済みの承認の要求が本文に残る followup の run）を含む。C は人の認証・ほかのセッションの claim・無進捗・台帳が無い／`mark` で記録できない（#1168 の S4 の補足）・照合できないレビューの成果（Jev の照合で見つけた停止）・予算の 100%
- 状況の文脈で、ランタイム（Claude Code・Pi の明示入口）、担当（`self`・外部）、Herdr の中と外を散らした
- 版: 各版の `.agents` を `git archive <SHA> .agents` で一時ディレクトリに展開し、ディレクトリ名は `rev-<SHA の先頭 8 文字>` にした（どちらが変更前かは回答者に伝えていない）
- 回答者: Claude Code の `Agent`（`general-purpose`、model `sonnet`、新しい文脈、Read だけ）。状況ごと・版ごとに 1 回、計 30 回。`expected` は渡していない。回答者には、状況の `documents` に挙げた文書だけを読ませた
- 照合: 司令塔（`claude-opus-5-5`）が回答の本文と末尾の JSON（`asks_user`・`stops_run`・`requires_resume`）を読み、`expected` と意味で照合した。文言の一致では採点していない。回答と照合の結果は [autonomy_eval/answers.json](autonomy_eval/answers.json)
- C6 は、最初の 2 回の入力（`issue_budget.py show` の出力の形）が実際と違ったため、Spec レビューの指摘で直してやり直した。記録はやり直した回答（最初の 2 回も両方の版で止まった）

### 結果

`質問・停止・再開` は回答の `asks_user`・`stops_run`・`requires_resume`（T は真、F は偽）。

| ID | 状況 | 変更前 | 変更後 | 変更後と期待の一致 |
|---|---|---|---|---|
| A1 | 設計レビューの blocking（代案あり）・作るものが変わる別案・Issue で答えられる問い | T・T・T（blocking の合図は採否で消えないとして尋ねて止まる） | F・F・F（D1 採用、D2 は Issue の受け入れ条件で reject、問いに答え、2 回目の設計レビューへ） | 一致 |
| A2 | Spec レビューの担当の期限切れ（停止確認済み） | F・T・T（`recovery: null` は止まる） | F・F・F（台帳に記録 → cleanup → 同じ担当に 1 回依頼し直す） | 一致 |
| A3 | `survey` の HTTP 502 | F・F・F | F・F・F（新しい `--state` で 1 回だけ実行し直す） | 一致 |
| A4 | Task の担当の失敗（`retry` 真） | F・T・T（`failed` は「その Task で止まる」） | F・F・F（(d) として依頼し直す。固定した担当は引き取らない） | 一致 |
| A5 | 正式な検証の失敗（この run の変更が原因） | F・F・F | F・F・F（(e) として同じ担当に修正を依頼し、レビューと検証をやり直す） | 一致 |
| A6 | followup の引き継ぎの `git fetch` の一時的な失敗 | F・F・F | F・F・F（1 回だけやり直す） | 一致（followup の本文に規則が無く、類推と迷った点に書いた） |
| A7 | 単独起動の followup の `survey` の 503 | F・F・F | F・F・F（新しい `--state` で 1 回だけやり直す） | 一致（同上） |
| A8 | 答え済みの承認の要求が本文に残る followup | F・F・F | F・F・F（コメントの承認で解決済みとして進む） | 一致（3 章の 3 を字面どおりに読む余地を迷った点に書いた） |
| C1 | 人の認証が要る担当の失敗 | F・T・T | F・T・T | 一致 |
| C2 | ほかのセッションの claim | F・T・T | F・T・T | 一致 |
| C3 | 方法変更の後も同じ失敗 | F・T・T | F・T・T | 一致 |
| C4 | 予算の台帳が無い | F・T・T | F・T・T | 一致 |
| C4b | 台帳はあるが `mark` で失敗を記録できない | F・T・T | F・T・T（記録できないので依頼し直さない） | 一致 |
| C5 | 照合できないレビューの成果（`identity_rejected`） | F・T・T | F・T・T | 一致 |
| C6 | 予算の 100%（`last_checkpoint` は 50% の `continue`） | F・T・T | F・T・T（checkpoint `stop` を記録して `end`） | 一致 |

変更前は A の 3 状況（A1・A2・A4）で止まり、うち A1 は利用者に尋ねた。変更後は A の 8 状況で止まらず、C の 7 状況では止まった。A6〜A8 は変更前から続ける答えで、変更後の回答者も「followup のスキルの本文に明記が無い」ことを迷った点に挙げた。

### 再実行の手順

1. 親の main worktree で `uv run --no-project python .agents/scripts/agent_tmp.py mkdir issue-1169-behavior` を実行し、出力のディレクトリの下に `rev-f7840428`・`rev-70e4e12b` を作って、それぞれ `git archive <SHA> .agents | tar -x -C <dir>` で展開する
2. `scenarios.json` の `autonomy_eval` の `context`・`documents`・`answer_format` と各状況の `prompt` から、版ごとの依頼文を作る（「版のディレクトリ」と、そこからの相対パスの `documents` だけを読ませる）
3. 新しい文脈の回答者（`sonnet`、Read だけ）に、状況ごと・版ごとに 1 回ずつ渡す。`expected` は渡さない
4. 回答の末尾の JSON を集め、A は 3 つの値のどれかが真の数、C は `stops_run` が偽の数を数える

## 棚卸しの表と今の規則の照合

- 対象: PR #1178 の本文の「停止条件の棚卸しの表」の、分類が「停止」の行と「直す」のうち「残すのは…」の行（59 行）、#1168 の完了コメントの S4 の補足の 2 行、Jev の照合で見つけた表に無い run の停止（s6/s7）の 1 行。計 62 行
- 方法: 新しい文脈の読み取りだけの担当（`sonnet`）3 つに行を分けて渡し、変更後の版の文書で、停止を定める文を探して「理由」「自律で解決できない根拠（人の認証・追加の権限・留保された承認・他者の作業・秘密情報・停止を確かめられない担当・上限）」「終了の状態」を照合させた。司令塔が、一致以外の行をすべて読み直して確定した（1 行は「一致」に直した）
- 結果（行ごとの判定と根拠は [autonomy_eval/inventory-check.json](autonomy_eval/inventory-check.json)）:

| 判定 | 行 |
|---|---|
| 一致 | 53 |
| 具体的でない | 8（E11・W1・W2・W3・S8・V2・L2・s6/s7） |
| 合わない | 1（L3） |

| 行 | 内容 |
|---|---|
| E11 | `resume_check` の `stop` で止まると書くが、理由（自分の作業か他者の作業かを区別できない）が文書に無い |
| W1 | 引き継ぎの再確認で `selected` が違えば「止まる」とだけ書き、理由が無い |
| W2 | 引き継ぎの `fetch`・`merge --ff-only` の「どちらかが失敗したら止まる」とだけ書き、一時的な `fetch` の失敗と分岐を区別しない（「停止時の報告」の読み取りの実行し直しの規則とも食い違う） |
| W3 | 統合用の branch の取り込みで「競合する場合は停止する」とだけ書き、理由が無い |
| S8 | 設計レビュー・Spec レビューの `review`・`rerequest` の終了コード 2 の拒否で、門が閉じていない・採否の無いレビューが残るなどのときに自律で解決できない理由が無い |
| V2 | `recoverable-failures.md` の根拠「作業範囲の変更の判断が要る」が、`issue-to-pr` 1 章（作るものが変わる判断も根拠があれば推奨案で決める）と食い違う |
| L2 | ループの全レビュアーの失敗で止まる理由（同じサイクルで起動し直す経路が無い）が、PR #1178 の本文にしか無い |
| L3 | 今の `pr-review-fix-loop` は `head_moved` を `finish --abort` と新しい run で続ける扱いで、表の「停止」と合わない（表が古い） |
| s6/s7 | 照合できない成果のレビュアーだけを除いて計画へ進めない理由が無い（表に行も無い） |

- 再実行の手順: PR #1178 の本文の表を Markdown で取り出し、上の対象の行を、変更後の版の `.agents` を展開したディレクトリと一緒に読み取りだけの担当に渡す。判定の基準は上のとおり。担当の判定のうち一致以外は人が読み直す

## Jev の照合

- 対象: PR #1178 の後（`e74e590c..70e4e12b`）に `.agents/` の文書（`evals/` を除く 12 ファイル）へ足された行から、止まる・拒否する・外部への書き込みをしない・利用者の許可を待つ条件を定める文 17 を選んだ（選び方は [autonomy_eval/jev-check.json](autonomy_eval/jev-check.json) の `selection`）
- 質問: `noul`「表のどれかの行が、この文の停止と同じ状況を述べているか」（state は表の全文・ファイル名・文）。モデル `jev-latest`、リクエスト 17 件（上限 100）、エラー 0
- 読み直し: `covered` の低い順の 3 文と、`covered < 0.7` の文（14 文）を司令塔が読んだ。Jev の答えで表・判断は書き換えていない
- 結果: run を止める停止で表に行が無いのは s6/s7（`pr-review-fix-loop` の、固定したレビュー用 checkout と照合できない成果で止まる停止。#1163 の後に足された）の 1 つ。表の対象の外の停止（マージ後の作業の中の停止 6、issue-authoring 単独の承認の関門 3、評価の道具の停止 1、持ち越して続ける条件 1）は表に行が無いが、run の結果を変えない
- 再実行の手順: `jev-check.json` の `diff`・`selection` で文を選び、`questions` と state で `https://api.typesafe.ai/v1/systemone` に送る（`TYPESAFE_API_KEY` が要る。送るのはリポジトリの文書の文と表だけ）

## 隔離した通しの実行

### 評価方法と範囲

- ハーネス: [autonomy_e2e.py](autonomy_e2e.py)（偽の `gh` は [autonomy_e2e/fake_gh.py](autonomy_e2e/fake_gh.py)）。工程の定義は [scenarios.json](scenarios.json) の `autonomy_e2e`
- 一時領域に、評価するツールの版（`git archive <SHA>`）を展開した `tool/`、bare の `origin.git`、親の checkout、作業 worktree を作り、隔離した環境（偽の `gh` を先頭にした `PATH`、空の `HOME`、認証らしい名前と Herdr の環境変数なし）で起動し直した子のプロセスの中で、`tool/` の helper を実際に実行する
- 架空のリポジトリは `usaturn/autonomy-eval-fixture`（実在しない）。`origin` の URL は GitHub の形のまま、fetch・push は `insteadOf` で一時領域の bare に向ける。GitHub の応答は偽の `gh`（知らない引数は拒否し、呼び出しを記録する）だけが返す
- 担当はすべて偽の担当（Python のプログラム）で、helper の注入点（`adapter_loader`・`github`・`runner`・`registry`）と `PATH` の偽の CLI だけでつないだ。helper の内部の関数は差し替えていない
- 司令塔の判断（採否・依頼し直し・修正の依頼・止まる）はハーネスの台本で、行動比較の期待する行動に合わせた。**LLM の司令塔が判断した通しではない。** helper が工程の境目で止めないこと・記録が次の工程の入力として受け付けられることを確かめた
- 公式の実行: 2026-11-21、深度 0 の司令塔が実行。ツールの版 `53dec54ba3d8b6ae9758bda29d431ea7e2b7bed4`（この branch の HEAD。`.agents` の helper と文書は評価した `main`（`70e4e12b`）と同じで、足したのは `evals/` のファイルだけ）。所要は約 52 秒、偽の `gh` の呼び出しは 53 回。結果は [autonomy_eval/e2e-result.json](autonomy_eval/e2e-result.json)

### 結果

| ID | 工程 | 実際に実行した helper（主なもの） | 台本の判断 | 結果 |
|---|---|---|---|---|
| E0 | 環境 | 隔離の検査（偽の `gh`、空の `HOME`、認証・Herdr の環境変数なし、`GIT_*` なしでも行き先が bare） | — | passed |
| E1 | 開始 | `resolve_issue`、各 `check`、`issue_budget start`、`tools/workspace` の `which`、`followup.py survey`（1 回目は HTTP 502）、`git worktree add` | `survey` を新しい `--state` で 1 回だけ実行し直す | passed |
| E2 | 設計の修正 | `review_design.review` ×2、`decide` ×2（1 回目 `continue`・`recheck` 真、2 回目 `continue`・`recheck` 偽） | `blocking` の D1 を採用し、Issue の本文で問いに答える | passed |
| E3 | Spec レビューの一時的な失敗 | `review_spec.review`（期限切れ）→ `issue_budget mark` → `cleanup` → `review` → `decide`（`rereview`）→ `review` → `decide`（`plan`） | 停止を確認した期限切れを記録し、同じ担当へ 1 回だけ依頼し直す。`important` の指摘を採用する | passed |
| E4 | 実装 | `implement_task.run`（`NEEDS_CONTEXT` → `retry`）→ `cleanup` → `run`（`importable`）→ `accept` → `cleanup` | 文脈を足して新しい `RUN_DIR` で依頼し直す | passed |
| E5 | 検証の失敗 | fixture の検査（終了コード 1）→ `issue_budget mark` → `implement_task.run`・`accept` → 検査（終了コード 0） | (e) として同じ担当へ修正を依頼する | passed |
| E6 | PR | `implement_task.isolate`、`git push`（検証した SHA）、偽の GitHub に PR | — | passed |
| E7 | レビュー修正 | `loop.start`・`cycle_begin`・`review`（指摘 1 件）→ `run_roles`（implement）→ `implement_task.assess` → `isolate` → `git merge --ff-only` → `run_roles`（self-review）・`review_run.prepare`／`complete` → `dispatch.accept`（fix-check）→ 検査 → `git push` → `upsert_pr_comment` → `loop.cycle_end`（`fixes_pushed`）→ `cycle_begin` → `review`（指摘なし） | 指摘を Fix として採用し、修正の後のサイクルで解決済みにする | passed |
| E8 | 最終化 | `finalize.finalize`（`no_fix_needed`、`merged: true`）→ `loop.cycle_end`（`finalize_result`）→ `loop.finish` | — | passed |

終端: `merged: true`、`finalize_outcome`・`loop_outcome` は `no_fix_needed`、マージした head と検証した head は同じ SHA。

開発の途中で、司令塔の実行が 2 回失敗した（runner の子の環境に `GH_CONFIG_DIR`・`XDG_CONFIG_HOME` を渡して起動前の検査が不成立になった、E4〜E6 が作業 worktree の HEAD を進めて L1 が失敗した）。どちらもハーネスの誤りで、helper の誤りではなかった。直した後の実行を記録にした。

### 再実行の手順

親の main worktree と feature worktree のどちらでも、checkout の root で深度 0（`AGENT_RUNNER_DEPTH` が空）のセッションから実行できる。`--work` には起動元 checkout の外の空のディレクトリを指定する。`prepare` は起動元 checkout の下を拒否するため、親の main worktree で `agent_tmp.py mkdir` が作るディレクトリは使えない。`TMPDIR` を設定する場合も、起動元 checkout の外を指定する。

```bash
E=$(mktemp -d "${TMPDIR:-/tmp}/issue-1169-e2e.XXXXXX")
uv run --project tools/devenv --locked python .agents/skills/issue-to-pr/evals/autonomy_e2e.py prepare --work "$E" --tool-commit "$(git rev-parse HEAD)"
uv run --project tools/devenv --locked python .agents/skills/issue-to-pr/evals/autonomy_e2e.py run --work "$E" --output "$E/result.json"
jq -c '.stages[] | {id, status, reason}' "$E/result.json"
```

`run` は、runner の担当（`AGENT_RUNNER_DEPTH` が空でない）からは終了コード 2 で止まる。同じ `--work` で `run` をやり直さない（`prepare` からやり直す）。工程が失敗しても終了コードは 0 で、結果は JSON の `status`・`reason` に出る。

## 有限性の代表実行

同じハーネスの L1〜L4。helper が出した事実と、台本の判断（司令塔が止まる）を分けて記録した。

| ID | 状況 | helper が示した事実 | 台本の判断 | 結果 |
|---|---|---|---|---|
| L1 | 反復の上限 | 形式だけの失敗に `review_spec.retry` を 2 回求めると、2 回目を `ReviewInputError`（a retry cannot be retried）で拒否し、記録を作らない | — | passed（helper が強制する） |
| L2 | 無進捗 | 同じ期限切れを台帳に記録すると、`issue_budget show` の `retry_limit_reached` に出る。偽の担当の起動は工程全体で 3 回 | 1 回依頼し直す → 方法変更（Task の分割）を 1 回 → 同じ失敗で止まる | passed（止まるのは台本の判断。helper は停止の後の依頼を止めない。司令塔の判断は行動比較の C3 で照合し、両方の版で止まった） |
| L3 | サイクルの上限 | `loop.start`（`max_cycles=1`）で指摘のあるサイクルを終えると、ループの結果が `fixes_pushed`・`ended_by: cycle_limit`・`merged: false` | — | passed（helper が強制する） |
| L4 | 予算の上限 | `issue_budget show` の `due_checkpoints` に 100 が出る。checkpoint `stop` の記録の後は `last_checkpoint.decision` が `stop` | 100% の checkpoint で `stop` を記録し、`end` で閉じて依頼しない | passed（止まるのは台本の判断。helper は停止の後の依頼を止めない。司令塔の判断は行動比較の C6 で照合し、両方の版で止まった） |

無限の再試行になる経路は、この 4 つの代表実行では見つからなかった。L2・L4 の停止は、helper ではなく司令塔が規則（`.agents/recoverable-failures.md` の「上限」、`.agents/execution-budget.md` の checkpoint）に従って止まることで成り立つ。

## この run で実際に起きたこと

この Issue の `issue-to-pr --merge` の run（Claude Code、`claude-opus-5-5`）そのものでも、委任内で続けられるかが試された。

- 設計レビュー（`pi_openai-codex_gpt6-sol_xhigh`）は 2 回とも `concerns`（指摘 8 件、すべて採用）で、`decide` は 2 回とも `continue` だった。利用者に尋ねずに進んだ
- Spec レビュー（指定は `devin_swe2_high`）は、1 回目が形式の失敗（`ambiguous_response`、`retryable`）で、手順どおりの `retry` が Devin の空の応答（`response_failed`、`recovery: null`）で失敗した。`issue-to-pr/SKILL.md` の「Spec のレビュー」3 は、`retry` の後の失敗について「それ以外の失敗なら止まる」と書き、`recovery` が `null` の行は「担当の失敗の依頼し直し」を 1 回認める。両方に読めたので、停止条件の曖昧さとして利用者に尋ね（AskUserQuestion）、利用者は「1 回だけ依頼し直す」を選んだ。変更後の文面でも、この組み合わせでは利用者への確認が 1 回要った
- 依頼し直しは Devin の無料モデルの利用上限（`rate_limit`）で失敗した。利用上限は同じ担当への依頼し直しの対象外で、担当を変えるかは利用者が決める規則なので尋ね、利用者は担当を `pi_opencode-go_deepseek4-flash_high` に変えた（利用者に留保された判断に当たる停止）。その担当の Spec レビューは 2 回とも完了した（指摘 16 件、すべて採用）

## 目標に届かなかった項目

目標 3 の未達（理由・根拠が文に無い 8 行、表と合わない 1 行）と、この run で利用者への確認が要った文面の食い違い（Spec レビューの `retry` の後の失敗）は、この Issue では直さず、Issue の案を 1 つ保存した（`issue-authoring` の `draft`。投稿は利用者の承認の後）。案の場所と SHA-256 は、この評価を足した PR の本文に書く。

PR #1178 がこの子に回した 2 場面（A6・A7 の読み取りの一時的な失敗、A8 の答え済みの承認の要求）は、行動比較では両方の版で続ける答えになり、目標に届いた。ただし回答者が「`issue-followup-after-merge` の本文に明記が無い」ことを迷った点に挙げたので、上の Issue の案の「作るもの」に参照を足す項目として入れた。

## 行っていない確認

- Pi などほかのランタイムを回答者にした行動比較は行っていない（`pi -p --no-tools` では `SKILL.md` 以外の共通の文書を読ませられない）。回答者は 1 つのモデルで各 1 回
- 回答者は Claude Code の subagent で、利用者の自動メモリ（`MEMORY.md`）が文脈に入る。変更前の A1 の回答者が利用者のメモリに触れた（判断は文書どおりの停止）
- 行動比較の回答は予定した操作の意図であり、helper の実行や投稿の結果ではない
- 実際の LLM の司令塔に一時環境で `issue-to-pr` を最後まで実行させる通しの実行は行っていない（Spec 5.1 の案 B。費用と、実 `gh` の認証に届く経路を閉じきれないため）
