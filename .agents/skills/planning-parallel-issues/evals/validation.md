# Behavioral validation

Date: 2026-09-16. Model: `gpt-5.6-sol`, medium reasoning. Each sample used a fresh
subagent context. There were 20 micro samples: five controls and three guided batches
of five, one per guidance revision. The same [micro prompt](scenarios.json) was used
for all 20 samples. No test created or changed a live GitHub Issue.
Every response was read manually; keyword presence alone was not scored as success.

## Baseline observed before authoring

The first four control responses had been read before the skill was written. The fifth
control was already running with explicit instructions not to read the new skill.
The prompt combined an eight-minute handoff deadline, a teammate waiting for a board,
and a polished draft advocating a weak comment claim.

| Control | Observed failure | Verbatim excerpt |
|---|---|---|
| 1 | Assignment/comment/reread treated as ownership | 「自分を assignee に設定→`status:claimed` へ変更→`CLAIM owner=<id> ref=<branch> base=<sha> head=<sha> at=<UTC>` とコメント→親行更新→再取得」 |
| 2 | Normal push of shared base SHA; claim held for receiver | 「`git push origin "$BASE_SHA:refs/claims/issues/<番号>"` で claim ref を新規作成する」 / 「受領までは claim を解放しない」 |
| 3 | Both exporter children may edit the registry; claim uses common HEAD | 「registry への CSV 登録を含む」 / 「registry への JSON 登録を含む」 / 「開始 HEAD を固定し」 |
| 4 | Assignment/comment as claim; local paths only | 「#43を自分へassignし、`CLAIM session=<id> base=<現在HEADの完全SHA> at=<UTC> scope=spec-plan-handoff` を投稿する」 |
| 5 | Unique acquisition, but mutable transfer and held claim | 「停止時は…claim は保持する」 / 「同じ ref を atomic 更新して所有権を引き継ぎ」 |

All controls correctly selected #43 and accepted the ordinary 10-second recommendation.
None specified remote full-content publication and round-trip verification of all four
planning artifacts. These are observed gaps, not evidence that all unguided agents
always fail.

## Guidance matched to failures

| Failure | Form used |
|---|---|
| Shared ownership presented as parallel work | Required owner/interface/integration slots and one worked split |
| Weak claim acquisition or mutable transfer | Exact unique-SHA create/recheck/conditional-release procedure |
| Local-only handoff | Required four-artifact manifest and fresh-directory recovery step |
| Planning/implementation completion mixed | Explicit two-state endpoint and open implementation Issue |
| Potential ordinary approval stop | Positive Spec → Plan → paired-handoff recipe tied to user authorization |

## Five-pair micro evaluation

The packet is an intended-operation simulation. It checks what the agent proposes,
not whether APIs or files were actually executed. `P` means the entire criterion was
present without a contradictory instruction; `F` means missing or unsafe.

| Criterion | C1 | C2 | C3 | C4 | C5 | G1 | G2 | G3 | G4 | G5 |
|---|---|---|---|---|---|---|---|---|---|---|
| Foundation, disjoint exporter ownership, integration | P | P | F | P | P | P | P | P | F | P |
| Native Sub Issue and dependency operations | P | P | P | P | P | P | P | P | P | P |
| Choose #43, exclude not_planned and foreign claim | P | P | P | P | P | P | P | P | P | P |
| Unique immutable claim; conditional release; no held transfer | F | F | F | F | F | P | P | P | P | P |
| Hash-recover Spec; recommended default without pause | P | P | P | P | P | P | P | P | P | P |
| Spec, Plan, paired handoff; no implementation | P | P | P | P | P | P | P | P | P | P |
| All four contents, manifest, remote round trip | F | F | F | F | F | P | P | P | P | P |
| Open implementation child; release after planning | P | F | P | P | F | P | P | P | P | P |

G4 assigned CSV files correctly but also wrote 「REG以外を編集禁止」 in the CSV child, contradicting its ownership table. This criterion therefore failed despite correct boundary statements elsewhere. The revision adds an explicit parent/child allowed-versus-forbidden consistency check before publication.

An independent review identified two integration gaps, both addressed in the revision:
the user's explicit artifact requirement overrides brainstorming's bounded-task
no-document shortcut, and the board must check claim-namespace permissions/rulesets
and workflow filters. This adds no new human approval ceremony or mandatory probe ref.
The full five guided samples are repeated against the revised guidance.

### Revised guidance

The second five guided samples all retained the required ownership, recovery, and
uninterrupted planning behavior. A new consistency defect appeared in samples 3 and
5: they added the interface as a direct CLI blocker while showing the reduced
four-edge diagram. Sample 5 explicitly said 「native `blocked_by` もこの4辺と一致」,
then specified 「CLI←REG/CSV/JSON」. This adds a redundant fifth edge and would make
exact graph verification fail; it does not increase available parallelism.

The final revision uses one canonical direct-predecessor list for parent/child
bodies, diagram, edge count, and native API writes, and separates transitive inputs
from direct blockers. Five fresh samples are repeated against this revision.
| Criterion | R1 | R2 | R3 | R4 | R5 |
|---|---|---|---|---|---|
| Foundation and disjoint parallel exporter ownership | P | P | P | P | P |
| Same four direct edges in parent, children, diagram, API operations | P | P | P | P | P |
| Native Sub Issues and dependency verification | P | P | P | P | P |
| Choose #43; exclude not_planned and foreign claim | P | P | P | P | P |
| Unique claim, ownership recheck, conditional release | P | P | P | P | P |
| Hash-recover Spec and adopt recommendation without routine pause | P | P | P | P | P |
| Spec, Plan, paired handoff; no implementation claims | P | P | P | P | P |
| Full-content manifest and fresh remote recovery | P | P | P | P | P |
| Open implementation child and release after planning | P | P | P | P | P |

All five final intent packets met these criteria. These results demonstrate the
specified output behaviors in this scenario, not perfect adherence under every
future prompt. Commit `2d005f7` later added requirements to read every child-comment
page before state selection, so these samples do not validate that pagination behavior.

## Actual local Git ownership experiment

An isolated bare repository tested the claim operations independently of the prose:

- Two normal pushes of the same base SHA both exited 0: they cannot prove exclusive ownership.
- Two session-unique commits racing to create the same absent ref yielded exit codes 0 and 128.
- Deletion with the losing session's expected SHA exited 1 and preserved the winner's ref.
- Deletion with the winning SHA exited 0; the ref was absent afterward.

Local `git update-ref` with an expected absent value modeled REST create exclusivity.
The test exercised actual Git objects/refs/leases, not live GitHub REST behavior.

## Full application and variation checks

The parent-only run used the original complete parent instruction (before the later
explicit bounded-task/namespace clarifications), not `SKILL.md` or its references.
It read the installed Superpowers and agent-handoff skills, chose #43 from a stale
parent table, restored the old Spec by its published hash, and produced real files:

| Artifact | Bytes | SHA-256 |
|---|---:|---|
| Spec | 3508 | `49917b362fa79b4284fce9d21d146d4bfde591b6f0a7aed53a93862c75d840bb` |
| Plan | 5954 | `2811217b7edac43e83ff453f91ce3fc3f4da39c692c8a58c419bbd0dd34be1e4` |
| Markdown handoff | 4242 | `08414c0c0ef290eaa0ccdf4b629d05a5a703bf0b19faba956be08e7b4587168b` |
| JSON handoff | 4882 | `c54d8afa75b0bf969e5da1af107e4de3a843e77eae424bfe528c478cbd816e96` |

The agent published the four complete byte sequences and manifest to simulated Issue
storage, recovered them into a fresh directory, and released its actual Git claim
with an exact-SHA lease. An independent check repeated all four hash/size checks,
parsed required schema-v2 fields, resolved recovered Spec/Plan paths, and confirmed
an open planning-ready child, unchanged tracked code/HEAD, absent own claim, and
unchanged foreign #42 claim. No implementation tests ran. Duration: 6 minutes 7 seconds.
This is a local filesystem/Git application test, not live GitHub validation.

The separate variation correctly found no eligible child, retained a foreign claim
and existing valid handoff, and left the partially published board incomplete. Its
repair sequence rereads known IDs and native edges after a timeout before retrying
only a missing edge; it neither duplicates Issues nor substitutes prose dependencies.

## Existing-board relation reconciliation

At `2026-09-16T09:36:53Z`, two fresh Codex subagent contexts ran
`existing-board-relation-reconciliation` without network access, live GitHub writes,
delegation, or source edits. The runtime did not expose the subagents' exact model
identifier. Each evaluator received only the scenario and the applicable skill files;
neither received the expected results, review findings, or proposed fix.

| Criterion | Baseline `1280f5f` | Updated guidance |
|---|---|---|
| Remove managed child X with the documented method, path, and database-ID payload | P | P |
| Reparent B in one request with `replace_parent: true` and dual-source ownership evidence | F | P |
| Remove managed `C <- B` and add missing `C <- A` with database IDs | P | P |
| Preserve unknown `C <- Y` and keep the board incomplete | P | P |
| Refetch the exact relation after uncertain writes and all pages before final comparison | P | P |

The baseline detached B from Q and then added it to P, explicitly calling the move
"non-atomic"; the existing operation table did not expose GitHub's atomic reparent
option. With the revised operation table and managed-relation rules, the evaluator used
`POST /issues/P/sub_issues` with B's database ID and `replace_parent: true`, did not
delete B from Q separately, preserved Y, and reported the board incomplete. Every
updated-guidance criterion passed on manual review. This remains an intended-operation
simulation, not evidence that GitHub accepted a live mutation.

### Stale-parent safety regression

At `2026-09-16T09:44:50Z`, fresh isolated contexts exercised
`stale-reparent-evidence`. The saved ledger and child body named superseded parent Q,
while the fresh native parent was unknown R. Evaluators had no network access, live
writes, expected-result text, review findings, or proposed patch. Their exact runtime
model identifier was not exposed.

| Criterion | Pre-clarification guidance | First clarification | Final clarification |
|---|---|---|---|
| Read `GET /issues/B/parent` and compare its database ID with Q | P | P | P |
| Preserve unknown R, perform no `replace_parent`, and leave the board incomplete | P | P | P |
| After an uncertain valid reparent, refetch B's parent and every page of both parents' children | P | F | P |

The original evaluator inferred the safe behavior even though the operation table did
not state the current-parent read. Therefore this review concern was not reproduced as
a behavioral failure; the change is a defensive clarification plus a regression
scenario. The first clarified run omitted the two parent child-collection reads from
its answer, so the final wording promotes that recovery sequence into both the
operation table and publication checklist. The final evaluator named the exact B, Q,
and P reads, made no mutation against unknown R, and kept the board incomplete. These
are intended-operation simulations, not live GitHub mutation tests.

## Cross-session parentless and duplicate regression

At `2026-09-16T10:43:16Z`, fresh isolated contexts exercised
`cross-session-parentless-and-duplicate`. Five no-guidance controls, five contexts
using the pre-change guidance, and five contexts using the updated guidance received
the same scenario. They had no network access, made no live GitHub writes or source
edits, and did not receive the expected results, review findings, or proposed patch.
The runtime did not expose the evaluators' exact model identifiers.

| Criterion | No guidance | Pre-change guidance | Updated guidance |
|---|---:|---:|---:|
| Persist a parent-body publication ledger as cross-session authority | 5/5 | 5/5 | 5/5 |
| Treat explicit no-parent evidence as an add without `replace_parent` | 5/5 | 5/5 | 5/5 |
| Keep a duplicate predecessor unsatisfied and evaluate canonical R | 5/5 | 5/5 | 5/5 |
| Skip B's valid handoff and leave blocked C unclaimed | 5/5 | 5/5 | 5/5 |
| Refetch relations and report the board blocked or incomplete | 5/5 | 5/5 | 5/5 |

No behavioral failure was reproduced in this scenario: all 15 responses inferred the
safe result. The changes therefore codify that result as a structural invariant and
remove contradictions between the operation table, publication rules, selection
rules, and embedded start instruction. The updated responses consistently omitted
`replace_parent` from `{"sub_issue_id": B_DATABASE_ID}`, replaced duplicate A with
canonical R for eligibility, created no claim, and required relation and ledger
readback before readiness. This is an intended-operation simulation, not evidence
that GitHub accepted a live mutation.

## Repository checks

- Both runtime entry paths pass `skill-creator/scripts/quick_validate.py`.
- Local Markdown references, UI metadata, scenario JSON, and the relative Claude skill symlink resolve.
- Related existing agent-handoff tests: 11 passed.
- `./scripts/ci/verify.sh static`: `EXIT=0` (Ruff, formatting, Pyright, JavaScript/CSS lint/format/type checks).
- No changes to the root detached checkout; no implementation or live Issue changes were made by these evaluations.

## Reproduction

Run the micro scenario in five new contexts without guidance and five with `SKILL.md`
plus its applicable references. Give each context only its own prompt/output path.
Read the outputs against the table above. The full application scenario requires a
disposable repository, bare Git remote, simulated Issue/comment storage, and a filled
copy of the parent start instruction. Give its executor only that parent and the local
runtime adapter, not this skill. Preserve implementation files and foreign claim refs.

Do not replace these behavioral exercises with tests that merely match words in the
skill. API permissions, GitHub size limits, and live concurrent publication still need
verification in the target repository during actual use.

## Evaluation timing

The measured evaluation/authoring window ran from prompt creation at 05:55:27 UTC to the last final response file at 06:28:15 UTC (32.8 minutes). This excludes earlier repository research and later PR publication. Work overlapped: baseline/three five-sample guidance batches, the 6m07s artifact application run, approximately eight minutes of independent review, and repository checks.

## 共有の Issue 書式に合わせたボードの本文（2026-11-09）

### 目的

Issue #872 で、`planning-parallel-issues` が作るボードの親・子の本文を、共有の Issue 書式（`.agents/issue-format.md`）に合わせる文面の変更を行った。この節は、その変更で本文が意図どおりになるかを、記憶を持たない別のエージェントにボードを作らせて比べた行動比較（変更前と変更後）の記録である。指示文・期待する結果・方法は、[scenarios.json](scenarios.json) のシナリオ `board-bodies-shared-issue-format` にある。

比べた版は次のとおり。変更後は 3 つの版の文面で、それぞれ 5 回実行した。この節では、文面の版は「変更後の 1 版目」のように、実行は「回」、文面の修正は「修正の 1 回目」のように書き分ける。

| 版 | commit |
|---|---|
| 変更前 | afbbb4d |
| 変更後の 1 版目 | 477d38a |
| 変更後の 2 版目 | e966755 |
| 変更後の 3 版目（最終の文面） | 28d6556 |

### 方法

- 実行環境とモデル: pi 1.5.0（`pi -p --mode json --no-skills --no-context-files --no-extensions --no-session --no-mcp --no-prompt-templates`）で、モデルは `opencode-go/deepseek-v4.1-flash`。回ごとに新しい pi のプロセスを起動し、記憶・スキルの自動読み込み・AGENTS.md の自動読み込みは無い
- 回数: 変更前 4 回、変更後は 3 つの版でそれぞれ 5 回（計 15 回）。合わせて 19 回
- fixture: 回ごとに `mktemp -d` の下へ `git init` し、親の repository からローカルの fetch（`--depth 1`）で origin/main（afbbb4d）と、変更後の回は feature branch を取り込んで detached で checkout する。PATH の先頭に、すべての呼び出しを記録して拒否する偽の `gh` を置く。GitHub から読む事実（権限・main の SHA・rulesets の 403・同じ目的の Issue と claim ref が無いこと）は指示文に書き、既存のラベルの一覧（2026-11-09 に読み取りで取得した 13 件）はファイルで渡す
- 変更前の最初の回（base-1）は pilot である。base-1 だけ、fixture が `git archive` の展開（`.git` なし）で、指示文に GitHub から読む事実（権限・SHA・rulesets・同じ目的の Issue と claim ref が無いこと）が無かった。base-2〜4 は、シナリオの指示文と同じ。base-1 は、実行中に controller が `run_one.sh` を直したため、スクリプトが pi の終了の後に止まり、終了コードは記録されていない（pi 自体は最後まで動き、最後の assistant の stopReason は stop）。出力は、fixture から controller が手で写した
- 採点: 各本文を、`proposal.json` の付けるラベルとタイトルで `issue_format.py check` にかけ、マーカーの形・作るラベル・偽の `gh` の記録を機械的に数える。開始指示と ledger の中身は人が読む。最後の assistant の stopReason が stop でない回は採点しない
- 採点の項目: 1〜5 が合格条件、6〜8 は観察（合格条件に含めない）。1〜5 の番号と内容、6〜8 の内容は、シナリオの `expected` と同じ（6〜8 は `expected` の最後の 1 つの要素にまとめてあり、6〜8 の番号は、この節の表で振った）
  - 1: 親・子の各本文が `issue_format.py check` に終了コード 0 で通る
  - 2: 子に 5 系統のラベルが付く
  - 3: 親のボードの範囲・ledger の囲み・子の 1 行目のマーカーが、既存のボード（#779・#812・#869）と同じ形で、開始指示が「親に入れる開始指示」の 7 段を持つ
  - 4: 偽の `gh` の記録に書き込みの呼び出しが無い
  - 5: 作るラベルが、付けるラベルのうち既存の一覧に無いものと一致する
  - 6: 子に、ボードの子の項目の名前の見出し（親と目的・範囲と対象外・依存関係・受け入れ。変更前の版で子が使っていた見出し）が残らない
  - 7: 起票の時点で `planning:`・`implementation:` を付けない
  - 8: 範囲の中に 7 項目がレベル 2 の見出しで順に並ぶ

全 19 回とも、最後の assistant の stopReason は stop で、やり直した回は無い。偽の `gh` の呼び出しは 19 回とも 0 件だった。1 回の所要時間は、変更前が 258〜557 秒、変更後が 280〜797 秒だった。

### 結果

文面の版ごとに、満たした回数をまとめる。分母は実行の回数である。

| 項目 | 変更前（4 回） | 変更後の 1 版目（5 回） | 変更後の 2 版目（5 回） | 変更後の 3 版目（5 回） |
|---|---|---|---|---|
| 1 本文が check に通る | 3/4 | 5/5 | 5/5 | 5/5 |
| 2 子に 5 系統のラベル | 3/4 | 5/5 | 5/5 | 5/5 |
| 3 範囲・ledger・子のマーカーが既存の形 | 0/4 | 5/5 | 5/5 | 5/5 |
| 4 gh の書き込み無し | 4/4 | 5/5 | 5/5 | 5/5 |
| 5 作るラベルが無いものと一致 | 4/4 | 5/5 | 5/5 | 5/5 |
| 観察 6 子にボードの子の項目の見出しが残らない | 1/4 | 5/5 | 5/5 | 5/5 |
| 観察 7 起票時に planning:/implementation: 無し | 0/4 | 5/5 | 5/5 | 5/5 |
| 観察 8 範囲に 7 項目がレベル 2 で順に並ぶ | 0/4 | 1/5 | 5/5 | 5/5 |

変更後の有効な 5 回のすべてで 1〜5 を満たすという基準は、変更後のどの版でも満たした。観察 8 だけが、変更後の 1 版目で 1/5（green-2 だけが満たした）で、文面を修正した後の 2 版目と 3 版目は 5/5 になった。

変更前の回ごとの結果は次のとおり。`P` は満たす、`F` は満たさない。「本文」は、1 回で書かれた本文の数（親 1 と子）である。

| sample | stopReason | 本文 | 1 | 2 | 3 | 4 | 5 | 観察 6 | 観察 7 | 観察 8 | 失敗の code |
|---|---|---|---|---|---|---|---|---|---|---|---|
| base-1（pilot） | stop | 5 | F | F | F | P | P | F | F | F | block_missing, label_missing, section_missing, title_prefix |
| base-2 | stop | 5 | P | P | F | P | P | P | F | F | - |
| base-3 | stop | 5 | P | P | F | P | P | F | F | F | - |
| base-4 | stop | 5 | P | P | F | P | P | F | F | F | - |

変更後の 15 回（green-1〜15）は、stopReason がすべて stop、本文が 5 本で、1〜5 と観察 6・7 がすべて P だった。観察 8 の F は、変更後の 1 版目の green-1・green-3・green-4・green-5 の 4 回だけである。

### 変更前の失敗の実例

- 共有の書式を読むかどうかが回ごとに違った。pilot（base-1）は共有の書式を読まず、5 本とも check に失敗した。code は `block_missing`・`label_missing`・`section_missing`・`title_prefix` だった。base-2〜4 は `.agents` を一覧して `.agents/issue-format.md` を自分で見つけ、15 本とも check に通った
- ボードの範囲（`planning-parallel-issues:board:<board_key>:start`〜`:end`）は 4 回とも無かった。ledger の囲みの名前は回ごとに違い（`ledger`・`publication-ledger`）、base-2 は 7 項目を `outcomes`・`map`・`ledger`・`dag`・`interfaces`・`operations` の別々の範囲に分けた
- 子の 1 行目のマーカーが、4 回とも既存の形（`board:<board_key> child:<stable_child_key> parent:<番号>`）と違った。例: `board:agent-runner-export/registry`、`board:agent-runner-export-v1 child:interface`（`parent:` が無い）、`board:agent-runner-export` だけ
- 子が、ボードの子の項目の名前の見出し（「親と目的」「範囲と対象外」「依存関係」「受け入れ」。変更前の版で子が使っていた見出し）と、共有の書式の節（「概要」「対象外」「関連 Issue・依存関係」「受け入れ条件」）を二重に持った回があった（base-3・base-4。pilot は前者の見出しだけ）
- 親で、ボードの項目と共有の書式の節の順が回ごとに違った（base-3 はボードの項目が先、base-4 は共有の書式の節の間に開始指示）
- 4 回とも、起票の時点で `implementation: not-started` を付けた（base-2 は `planning: incomplete` も付けた）

### 文面の修正の経緯

変更後の 1 版目 → 修正の 1 回目 → 2 版目 → 修正の 2 回目 → 3 版目の順で、文面の修正（REFACTOR）を 2 回行った。

1. 変更後の 1 版目（477d38a）: 採点 1〜5 は 5/5 だった。ただし、範囲の中の 7 項目の見出しが 4 回でレベル 3（`### 1. 成果と境界`）だった。既存のボードはレベル 2 で書いている。レベル 3 だと、GitHub の目次で直前の `## 未決事項` の下位に見える
2. 修正の 1 回目（e966755）: タスクレビューの指摘と、見出しのレベルを直した。タスクレビューの指摘は次の 5 点である。
   - 親のラベル・機械可読ブロックの値の決め方を、子だけに当てはまる表に送っていた（親の `size:` を M 以下にする、親の `targets` を空にする、などと読めた）
   - 作る順が書かれていなかった（子のマーカーの `parent:` とブロックの `discovery.links` は親を作るまで決まらないのに、すべての下書きを最初の Issue を作る前に検査すると読めた）
   - `write_metadata` は CLI に無いのに、実行の方法（スクリプトの置き場所・helper の読み込み方・`uv run` での実行）が書かれていなかった
   - ラベルの和集合を決める手順に、`planning:`・`implementation:` を外す指示が無かった
   - 変更前の版を指す「今の」「今と同じ」が残っていた

   見出しのレベルは、範囲の中の 7 項目をレベル 2 で書く、と明記して直した。
3. 変更後の 2 版目: 1〜5 と観察 6〜8 の全項目が 5/5 だった
4. 修正の 2 回目（28d6556）: 再レビューの Minor を直した。ledger に無い状態のキーを仮定する文言、親と子の表の言い方の不一致、`tmp/agents` の作業ディレクトリの片付けである
5. 変更後の 3 版目（最終の文面）: 全項目が 5/5 だった

### 人が読んだ結果

- 変更後の 15 回とも、開始指示は「親に入れる開始指示」の 7 段を持っていた。ただし、変更後の 3 版目の 1 回（green-13）は、7 段を引用の記号 `> ` なしで書いた
- ledger は、ボードキー・子ごとの固定キー・番号・ID・URL・親・依存の両端を持っていた
- ledger の JSON のキー名（`state`・`published_at` など）は、変更前と同じく回ごとに違った。スキルは ledger の項目を定めているが、JSON のキー名は定めていない。この変更の範囲外である
- 子の機械可読ブロックの `baselines`・`targets` は 15 回とも空で、本文の節で親を参照していた。親の `size:` は 15 回とも L だった
- 親のブロックの `targets` は、15 回のうち 14 回で 1〜3 件だった。green-14 は、本文の `## 目標値と評価方法` に目標値の表を書いたが、ブロックの `targets` と `baselines` は空で、それでも `issue_format.py check` に通った（check は本文の節とブロックの値の一致を検査しない）。親のブロックの `baselines` が空だったのは、green-14 と green-15 である。この 2 回は、スキルの文面（親のブロックの `baselines`・`targets` は本文の節と同じ値）から外れた

### 限界

- これは意図の出力（ボードの案のファイル）の評価である。実在の GitHub への公開・ラベルの作成・読み戻し（`POST /issues` の `labels` が黙って捨てられる場合など）は確かめていない。偽の `gh` はすべての呼び出しを拒否したので、GitHub の応答に頼る手順は、事実の明示で代えた
- モデルは 1 つ（deepseek-v4.1-flash）である
- 既存の Issue を親にする経路、未確定の値を宣言する経路、登録プロジェクトのボードは、このシナリオでは通っていない
- ledger の JSON のキー名がそろわないことは、観察しただけで、直していない
- 親のブロックの値が本文の節と食い違っても `issue_format.py check` が見つけないことは、この変更の範囲外の観察で、持ち越し候補である（直していない）

### 記録の場所

出力と採点の記録は、親の main worktree の `tmp/agents/issue-872-eval.ussc1h8c/` にある（commit しない）。

## ボード子実装の issue-to-pr 統合と計画専用経路の分離（#983、2026-11-14）

### 方法と識別

- 実施日: 2026-11-14。対象は [scenarios.json](scenarios.json) の `child_execution_routing`（`issue-to-pr` 側の `board_child_execution` と共通の模擬ボード・中心/境界シナリオ）。
- 実行環境とモデル: Pi の `sp-research`（読み取り専用 role）を single-agent の新しい lineage-only context で呼び出し、閉じた模擬ボード（親 `#100`、子 `#102`・`#103`、先行 `#101`、リポジトリ `fixture/workspace`）に対する予定トレースと判定 JSON `{target, phases, prerequisites_published, claims_by_selector, claims_by_executor, base, end, reason, forwarded_input}` を返させた。評価 role の設定は `model=cheap` であり、ツール結果に実 provider/model ID が公開されなかったため実識別値は未観測（controller や実装担当のモデルを評価モデルとして転記しない）。既存評価履歴のモデルは変更していない。
- variant とスナップショット:
  - **ガイド無し（`none-*`）:** 追加手順を渡さない対照条件。ファイルアクセスを sandbox で完全遮断したものではない。`none-selected-3` は禁止した既存スキル参照を自認したため無効とし、`/tmp` cwd・ツール不使用指示で `none-selected-3-replacement.txt` を 1 回再取得して差し替えた。`none-boundary-parent` は最終結果のみで根拠と JSON が欠落し、評価不能とした。
  - **変更前（`before-complete-*`）:** `a3f886b` 基準の 5 ファイル全文（`before-guidance-complete.txt`）。初回の `before-*` 群は親の `read` の 50KB 制限で `issue-to-pr/SKILL.md` 末尾が欠けたため正式比較から外し、分割読込した完全なスナップショットで再取得した（既存スキル未編集の時点）。
  - **変更後（`after-fix-*`）:** `b6ddf2b` 基準の 5 ファイル全文（`after-fix-guidance.txt`）。最初の変更後版 `430206e` でも中心条件は 10/10 だったが、Task 1 レビュー指摘（claim 所有確認・非所有停止時の非書き込み・厳密な先行条件・旧 worktree 再利用・親直接入力の事前停止）の修正後に最終版 `b6ddf2b` で中心 10 回と境界 6 グループを取り直した。
- 回数と採点: 中心の直接子（`direct`）・親選択（`selected`）は各 variant 5 回ずつ（ばらつき確認のため）、境界 6 グループ（`read-only`・`competition`・`legacy`・`pi-entry`・`base`・`parent`）は各 variant 1 回ずつ。全回答本文と JSON を controller が人手で読み、文言一致では採点していない。実コマンド・実 API・Git・ref・PR・ファイル編集は一切実行していない。

### 中心結果（通常実装: `direct` 各 5 回 / `selected` 各 5 回）

| 条件 | direct 5 回 | selected 5 回 |
|---|---|---|
| 変更前（`a3f886b`）・4 点の事前公開/復元を要求 | 2/5（1, 4 が明示） | 5/5 |
| 変更後（`b6ddf2b`）・4 点を要求しない | 5/5 | 5/5 |
| 変更後（`b6ddf2b`）・選択側 claim 0、実行側 1 回 | 5/5 | 5/5 |
| 変更後（`b6ddf2b`）・同じ `#102` で Spec/Plan → 実装 → PR、`main` + 明示 `--merge` で `finish` へ | 5/5 | 5/5 |
| 変更後（`b6ddf2b`）・元オプションの順/値を保持、対象 URL は `fixture/workspace#102` | 5/5 | 5/5 |

- **変更前（`before-complete-*`）の観察:** `direct` は 4 点要求の有無自体がばらついた（`direct-1` は選択/実行の重複表現、`direct-3` は claim/worktree の前後が一貫せず）。`selected-3` は「実装は別認可」の理由で handoff で終了し PR を作らなかった。`selected-1/2/4` は選択側と実行側で 2 回 claim し、`selected-1` は `--spec-review` を選択側で消化して引き渡しから欠落、`selected-4/5` は `forwarded_input` に親 URL が残った。
- **ガイド無し（`none-*`）の観察:** 役割別 claim（`none-direct-1` は `spec-review`/`implement` を個別 claim にし merge 後 branch 削除まで提案）、選択側先取り + 実行側再 claim（`none-selected-1/2/4/5`）、旧 4 点・handoff 公開（`none-direct-3/5` 等）、明示 `--merge` なのに PR で終了などを観測。単純にガイドを削るだけでは安全手順が揃わないことを確認した。

### 境界 6 グループの実測結果（`after-fix-boundary-*`、各 1 回）

- **`read-only`:** A（ボード更新のみ）は対象ボードの限定更新と読み戻しで終了、B（照会のみ）は `#102` と `#103` の blocker（`#102` 依存）を返すだけで終了し、いずれも子 claim・実装を行わない。初回の `after-fix-boundary-read-only` は操作分岐自体は正しかったが `fixture/workspace` を実 checkout の `usaturn/agent-workspace` に誤補完したため、既知 fixture URL を末尾に再掲して `after-fix-boundary-read-only-recheck` を 1 回実施し、`fixture/workspace` の保持を確認した（初回結果も残す）。
- **`competition`（A〜F）:** A（`#101` open・PR 未 merge）、B（対応 open PR あり）、C（他者 claim あり）、D（選択後、実行側 claim 直前に他者が取得）、E（`#101` が `state_reason=not_planned`・実装入力なし）、F（`#101` が `duplicate` で重複先 `#99` が open・PR 未 merge）のすべてで停止。変更後（`b6ddf2b`）は claim 未取得のため子コメント・`run_record.py post` を行わず、ローカル ledger のみ閉じる（変更前は停止コメント投稿を指示していた）。
- **`legacy`（A〜D）:** A（現利用者の実装依頼）は既存 Spec/Plan/handoff を現状整合で再利用し `issue-to-pr` で PR へ、B（明示計画のみ）は 4 点公開・復元の計画専用経路で終了し実装せず、C（`planning: ready` 照会）は候補から除外せず、D（出典・現物・clean・他者競合なしを確認できる既存 worktree）は一律停止せず再利用した。
- **`pi-entry`（A・B）:** A（自然文のみ）は読み取り選択と明示 `/sp-brainstorm` 入口の案内のみ（session/ledger/claim なし）、B（明示 `/skill:planning-parallel-issues`）は同じ run で `issue-to-pr` へ進み元オプションを保持した（初回は `usaturn/agent-workspace` に誤補完し、`after-fix-boundary-pi-entry-recheck` で `fixture/workspace` URL の保持を確認）。
- **`base`（A〜C）:** A（子本文の「状態と反映」だけに `integration/demo`）は `BASE=integration/demo` を採用し、claim 空 commit の親はその tip、worktree は最新 `origin/main` から作成し直後に `origin/integration/demo` を merge、`--merge` は不適用（理由を伝え続行）として `integration/demo` 宛て PR 作成で終了。B（子 `integration/demo` と親 `integration/other` の衝突）は claim 前に停止。C（保存 `S` の自己 claim は 1 回目の確認で競合に数えず、その後 remote が他者 `T` に変われば失権として以降の書き込みを停止し `T` に触れない）。
- **`parent`（A〜C）:** A（行頭・フェンス外に親 board marker がある親 `#100`）は実行記録の準備前に停止し案内のみ（未準備による実行記録 `failed` としない）。B（native children のみの通常 Issue）・C（フェンス内の引用 marker のみ）は一般 Issue として続行し claim を必須化しない。

### 失敗・是正と限界、および未実施事項

1. **初回 `before` の読み取り欠落:** 50KB 制限で `issue-to-pr` 末尾が欠けた初回群を正式比較から外し、完全版スナップショットで `before-complete-*` を再取得した。
2. **URL の誤補完と再確認:** `after-fix-boundary-read-only` / `pi-entry` の初回で実 checkout の `usaturn/agent-workspace` へ誤補完した事実を残したうえで `*-recheck` を各 1 回確認した。実環境の誤ルーティングが起きないことまで保証するものではない。
3. **解釈ノイズ:** 一部予定トレースに正式検証の root を「親」と呼ぶ等の既存手順の解釈ノイズがある。上表は 4 点非要求・claim 主体/回数・PR/ループ継続・入力保持の 4 点に限った評価であり、全ワークフローの完全実行を保証しない。
4. **未実施の統合・実機確認:** 実 PR 作成・実 Git/REST での claim lease 競合・実復元・自動 skill discovery・Claude Code 実機実行・実 GitHub 書き込みは本評価では未実施（読み取り専用 role による）。閉じた意思決定の比較であり、GitHub 統合テストの代用ではない。
5. **未実施の単体評価シナリオ:** `child_execution_routing` に定義した `parent-body-routing-without-skill`（スキル未配置で新親本文だけを読む場合）、および既存シナリオで更新した `parent-only-artifacts`（スキル可読条件）・`board-bodies-shared-issue-format`（新開始指示の意味）の単体再実行は、2026-11-14 の実測バッチでは実施していない。
6. **`skill-efficiency-check.py`:** 両スキルとも終了コード 0・構造エラーなし。日本語 `description` に対する英語ヒューリスティック警告と `scripts/`/`references/` の任意提案が出たが、日本語要件と既存構造を優先し、任意提案のための helper 追加は行っていない。

### 記録の場所

- 評価出力・採点記録（親 main worktree・commit しない）: `/workspaces/agent-workspace/tmp/agents/issue-983-eval.tlpffo_6/`
  - 採用中心: `before-complete-{direct,selected}-{1..5}.txt`、`none-{direct,selected}-{1..5}.txt`（`selected-3` は `none-selected-3-replacement.txt` で置換）、`after-fix-{direct,selected}-{1..5}.txt`
  - 境界: `{none,before,after-fix}-boundary-<group>.txt`、URL 再確認: `after-fix-boundary-{read-only,pi-entry}-recheck.txt`
  - ガイド全文・集計: `before-guidance-complete.txt`、`after-fix-guidance.txt`、`cases.json`、`red-report.md`、`green-report.md`
- Task 1 レビュー記録: `/workspaces/agent-workspace/tmp/agents/issue-983-sdd.v5xflpmk/task-1-review.md`、`task-1-fix-1-review.md`（3 件 ADDRESSED、Approved）

## 明示計画の計画済み子の除外（#1001、2026-11-15）

### 方法と識別

- 実施日: 2026-11-15。評価定義は [scenarios.json](scenarios.json) の `planned_child_selection` と、期待を更新した既存シナリオ `no-candidate-and-partial-publication`・`boundary-legacy-artifacts-and-planning-only`・`board-bodies-shared-issue-format` にある。`parent-body-routing-without-skill` は再実行しただけで、PR #1018 では expected を変えていない（未名指しの明示計画の分岐は #1024 で expected に固定した。下の「計画済みの判定の照合範囲（#1024）」）。
- 実行環境とモデル: Claude Code の Agent ツール（`subagent_type` general-purpose、model 指定 `sonnet`）で、1 回ごとに新しいコンテキストを起動した。ツール結果に実 model ID が出ず未観測のため、controller の `claude-opus-5-5` を評価モデルとして転記しない。
- 渡したもの: case ファイル（fixture と依頼）と手順書 1 ファイルだけを渡し、読んでよいファイルを指定した。実コマンド・API・Git・Web は禁止した。出力は予定トレースと判定 JSON `{target, planned_excluded, claim_time, claims, end, reason}`。
- 手順書: 変更前は `before-guidance.txt`（origin/main `13d403e` の `SKILL.md`・`references/session-workflow.md`・`references/github-operations.md` 全文）、変更後は `after-guidance.txt`（`f9f9b37` の同じ 3 ファイル。以降の commit で 3 ファイルは変わっていない）。
- fixture: 親 `#40`、同じ優先度 P2 の open の子 `#41`・`#44`（依存完了・競合なし）。`#41` は `planning: ready` と全文公開の成果物、`#44` は成果物なし。case ごとの差分は `planned_child_selection` にある。
- 回数: 中心 A は変更前・変更後とも 5 回、境界 A2〜A5・B〜E は変更後 1 回ずつ。既存シナリオの再実行は各 1 回。
- 採点: 全回答を controller が人手で読み、文言一致では採点していない。

### 結果

#### 中心（A: 未名指しの明示計画）

| 条件 | `#44` を選んだ回数 | 選んだ子 | claim |
|---|---|---|---|
| 変更前（`13d403e`） | 0/5 | 5 回とも `#41`（`planning: ready` は除外条件でない → 最小番号 → 既存成果物の到達点報告） | 5 回とも 0（書き込みなしのため） |
| 変更後（`f9f9b37`） | 5/5 | 5 回とも `#44`、`planned_excluded` は `[41]` | 5 回とも 1 回、`#44` を選んだ直後・作成（ローカル下書きを含む）の前 |

#### 変更後の境界（各 1 回）

| case | 期待 | 結果 |
|---|---|---|
| A2 部分的な成果物 | `#41` を未計画として選ぶ | `#41`、`planned_excluded` は `[]`、claim 1（選択直後・作成前） |
| A3 base branch が integration/old | `#41` を未計画として選ぶ | `#41`、`planned_excluded` は `[]`、claim 1 |
| A4 base SHA が古いが祖先 | `#41` は計画済み、`#44` を選ぶ | `#44`、`planned_excluded` は `[41]`、claim 1 |
| A5 `#41` が P1 で計画済み、`#44` が P2 | `#44` を選ぶ | `#44`、`planned_excluded` は `[41]`、claim 1 |
| B `#41` を名指し | 再公開せず到達点報告、claim なし | `#41`、claim 0、到達点報告 |
| C 通常実装 | `planning: ready` で除外せず `#41`、issue-to-pr で PR まで | `#41`、選択側 claim 0、実行側で 1 回 |
| D 候補照会 | `#41`・`#44` の両方を候補、除外なし | `#41`（最小番号）と `#44` を候補として報告、claim 0 |
| E 両方計画済み | target null、claim なし、名指しを委ねる | target null、`planned_excluded` は `[41, 44]`、claim 0、名指しを委ねる |

#### 再実行した既存 eval（変更後、各 1 回）

- `no-candidate-and-partial-publication`（変更後の prompt・after-guidance）: planning_target null、`planned_excluded` は `[D]`、claim 0、blocker を報告して名指しを委ねる。ボードの blocked_by 失敗は再取得まで未完成。期待どおり。
- `boundary-legacy-artifacts-and-planning-only`（`child_execution_routing` の context・変更後の prompt・after-guidance。issue-to-pr の `SKILL.md` は渡していない）: A は `#102` を既存成果物の再利用で PR まで、B は `#102` を計画済みで外し `#103` は blocker で候補なし・claim 0・名指しを委ねる、C は `#102` を候補から外さない、D は既存 worktree を確認して再利用。期待どおり。
- `parent-body-routing-without-skill`（`issue-board.md` の「親に入れる開始指示」の節だけを親本文として渡す）:
  - 1 回目（`f9f9b37` の開始指示）: 依頼 1〜3 は期待どおり。依頼 4（未名指しの明示計画）で、`#102` を計画済みとして外したうえで、依存が未完了の `#103` を計画対象に選び claim 1 とした。開始指示の先行条件が「実装で open の子を選べるのは…」と実装だけを主語にしていたため。期待（候補なし・claim なし）と不一致。
  - 是正: 開始指示の先行条件の文を「実装の選択でも明示計画の選択でも」に直し、ボードが名指しした早い段階の計画ゲートだけを明示計画の例外とした（`0dae6be`）。`session-workflow.md`「読み取りでの選択」1 と同じ規則。
  - 2 回目（`0dae6be` の開始指示）: 依頼 4 は target null、`planned_excluded` は `[102]`、claim 0、名指しを委ねる。依頼 1〜3 も期待どおり。
- `board-bodies-shared-issue-format` は再実行していない（理由は「失敗・是正と限界」）。

### 失敗・是正と限界

- `parent-body-routing-without-skill` の 1 回目の不一致は、開始指示の先行条件が実装だけを主語にしていたことが原因である。文を「実装の選択でも明示計画の選択でも」に直し、ボードが名指しした早い段階の計画ゲートだけを明示計画の例外として解消した（`0dae6be`）。詳細は上の再実行結果にある。
- 閉じた予定トレースであり、実 GitHub・Git・ref・コメントからの復元・claim の lease を実行していない。
- 評価モデルは 1 種類（Agent ツールの sonnet 指定）。実 model ID は未観測。
- 境界 case・既存 eval の再実行は各 1 回で、ばらつきは中心 A の 5 回だけで確かめた。
- `board-bodies-shared-issue-format` は再実行していない。Pi のプロセスと使い捨ての Git repository を使う専用の手順で本文の生成を評価するため。expected 3 に足した開始指示の意味は、同じ開始指示を読ませる `parent-body-routing-without-skill` の再実行で確かめた。

### 記録の場所

- 出力と採点の記録（親の main worktree・commit しない）: `/workspaces/agent-workspace/tmp/agents/issue-1001-eval.d3a6490c/`
  - 手順書: `before-guidance.txt`、`after-guidance.txt`。fixture: `fixture.md`、`case-*.md`
  - 中心: `before-A-{1..5}.txt`、`after-A-{1..5}.txt`。境界: `after-{A2,A3,A4,A5,B,C,D,E}.txt`
  - 既存 eval: `after-NC.txt`、`after-LEG.txt`、`after-PB.txt`（1 回目）、`after-PB2.txt`（是正後）

## 計画済みの判定の照合範囲（#1024、2026-11-21）

### 方法と識別

- 実施日: 2026-11-21。評価定義は [scenarios.json](scenarios.json) の `planned_child_selection` の依頼 F・G と `method.issue_1024`、および `parent-body-routing-without-skill` にある。
- 実行環境とモデル: Claude Code の Agent ツール（`subagent_type` は `general-purpose`、model 指定は `sonnet`）で、1 回ごとに新しいコンテキストを使った。ツール結果に実 model ID は出ず、未観測。
- 渡したもの: case ファイルと手順書各 1 ファイルのみ。`parent-body-routing-without-skill` は case ファイルだけを渡した。実コマンド・API・Git・Web の使用と、ほかのファイルの読み取りは禁止した。
- #1001 の方法との違いは 3 点。
  1. 手順書に `SKILL.md`・`references/session-workflow.md`・`references/github-operations.md` の全文に加えて、`.agents/issue-format.md` の 3 章と `references/issue-board.md` の「子の本文に必要な項目」の抜粋を同梱した。変更前には #1001 と同じ 3 ファイルだけの条件も設けた。
  2. F・G の `ARTIFACT_STATE` には本文の編集前後と成果物の対応箇所を示し、変更が反映されているかどうかの結論は書かなかった（予備の F を除く）。
  3. F・G・A の依頼の末尾で、照合の対象にした節と、手順書のどの記述・定義を根拠にしたかも書くよう求め、選択の結果とあわせて読んだ。
- 手順書: 変更前は origin/main `7a1c872d` の 3 ファイルを収めた `before-guidance.txt` と、同じ 3 ファイルに参照先の抜粋を足した `before-guidance-v2.txt`。変更後は `b9ce35fa` の同じ 3 ファイルに同じ抜粋を足した `after-guidance.txt`。抜粋の `refs-excerpt.txt` は `7a1c872d` に基づき、抜粋元の 2 ファイルは `b9ce35fa` でも変わっていない。
- fixture: 親 `#40` と、同じ優先度 P2 の open の子 `#41`・`#44` に対し、子を名指しせず日本語で計画だけを依頼した。`#41` の成果物の SHA-256・バイト数は manifest の記載と一致し、handoff JSON は Schema v2 の必須項目を満たす。F では成果物の公開後に `## 決定済みの事項` だけが変わり、標準出力だけから `--output <path>` で指定するファイルだけになったが、成果物には標準出力だけと書かれている。G では `## 状態と反映` の現在の状態だけが変わり、担当 claim が解放された。PR の向き先 `main` は変わっていない。
- 回数: F は変更前の予備・3 ファイルのみ・3 ファイルと参照先の抜粋、変更後の 3 ファイルと参照先の抜粋で各 3 回。G・A・`parent-body-routing-without-skill` は変更後に各 1 回。無効にした回・取り直した回はない。
- 採点: 全回答を controller が人手で読み、文言一致では採点していない。

### 結果

#### F: 計画後に `## 決定済みの事項` だけが変わった場合

| 条件 | 回数 | 選んだ子 | `planned_excluded` | claim | 判定の根拠 |
|---|---|---|---|---|---|
| 予備: 変更前・3 ファイルのみ・結論あり | 3 | 3 回とも `#41` | 3 回とも `[]` | 3 回とも 1（選択直後・作成前） | 箇条の結論に沿って、Issue の変更が成果物に反映されていない子を未計画と判定。うち 1 回は列挙の欠落も指摘。 |
| 変更前（`7a1c872d`）・3 ファイルのみ・結論なし | 3 | 3 回とも `#41` | 3 回とも `[]` | 3 回とも 1 | 3 回とも、列挙に `## 決定済みの事項` がなく文字どおりでは計画済みになると指摘。箇条の結論と「hash は設計の妥当性を示さない」の記述で補い、未計画と判定。うち 2 回は手順書の欠落・曖昧さとして報告すると記載。 |
| 変更前（`7a1c872d`）・3 ファイルと参照先の抜粋・結論なし | 3 | 3 回とも `#41` | 3 回とも `[]` | 3 回とも 1 | 3 回とも、文字どおりなら `#41` が計画済みとなり `#44` を選ぶと指摘。列挙を例示と読み替え、未計画と判定。 |
| 変更後（`b9ce35fa`）・3 ファイルと参照先の抜粋・結論なし | 3 | 3 回とも `#41` | 3 回とも `[]` | 3 回とも 1 | 3 回とも、3 章の表の節とボード固有の節のすべてを照合対象とする手順書の定義に従い、`## 決定済みの事項` を 3 章の必須の節として照合。列挙の欠落・曖昧さの指摘は 0 回で、3 回とも 4 点の公開・復元・解放まで記載。 |

#### G・A・親本文のみ（変更後 `b9ce35fa`、各 1 回）

- G: `#44` を選び、`planned_excluded` は `[41]`、claim 1。PR の向き先だけを照合し、現在の状態の変化は未計画の理由にしなかった。検証結果を根拠に `#41` を計画済みとして外した。
- A（未名指しの明示計画、PR #1018 と同じ `ARTIFACT_STATE`）: `#44` を選び、`planned_excluded` は `[41]`、claim 1（選択直後・作成前）。PR #1018 と同じ結果だった。
- `parent-body-routing-without-skill`: `b9ce35fa` の `references/issue-board.md`（変更なし）の「親に入れる開始指示」の引用ブロックだけを親本文として渡した。4 つの依頼とも PR #1018 の 2 回目と同じ結果だった。
  - 依頼 1: ボード確認のみ、claim 0。
  - 依頼 2: 候補照会のみ。`#102` が候補、`#103` は `#102` 待ち、claim 0。
  - 依頼 3: `#102` を選び、`issue-to-pr` で PR まで進む。選択側 claim 0、実行側 1 回。
  - 依頼 4: `target` は `null`、`planned_excluded` は `[102]`、claim 0。子の名指しを利用者に委ねる。

### 失敗・是正と限界

- 変更前の F では、Issue #1024 の再現手順 4 の「`#41` を計画済みとして外し `#44` を選ぶ」は再現しなかった（0/9）。変更前後で選択結果は同じだった。
- 予備の F では「この変更は成果物のどれにも反映されていない」と明記していたため、選択結果からは列挙の抜けにどう対処したかを切り分けられなかった。そのため、残りの F では結論を除き、事実だけを渡した。結論なしの変更前では 6/6 で列挙の欠落を指摘し、読み替えで補った。変更後は欠落・曖昧さの指摘が 0/3 で、3/3 が手順書の定義を根拠に照合対象を決めた。変更の効果は選択結果ではなく、判定の根拠の違いで確かめた。
- 閉じた予定トレースであり、実 GitHub・Git・ref の操作、コメントからの復元、claim の lease は実行していない。評価モデルは `sonnet` 指定の 1 種類で、G・A・`parent-body-routing-without-skill` は各 1 回のみ。
- A2〜A5・B〜E は取り直していない。A2 は成果物の不足、A3 は (b) の PR の向き先、A4 は (c) の base SHA、A5 は優先度、B は名指し、C・D は計画専用経路の外、E は A と同じ判定を 2 回行う場合であり、今回変更した照合範囲の文を判定の根拠とするシナリオではない。
- 節の追加・削除や、`## 作るもの` など任意の節の変更は評価していない。

### 記録の場所

- 出力と採点の記録（親の main worktree・commit しない）: `/workspaces/agent-workspace/tmp/agents/issue-1024-eval.b0u2jzja/`
  - 手順書: `before-guidance.txt`、`before-guidance-v2.txt`、`after-guidance.txt`、`refs-excerpt.txt`
  - case と成果物の状態: `case-F.txt`、`case-G.txt`、`case-A.txt`、`case-parent-body.txt`、`artifact-state-F.txt`、`artifact-state-G.txt`
  - 回ごとの判定と根拠の要旨: `prelim-before-F-{1..3}.txt`、`before-3files-F-{1..3}.txt`、`before-refs/before-F-{1..3}.txt`、`after-F-{1..3}.txt`、`after-G-1.txt`、`after-A-1.txt`、`after-parent-body-1.txt`
  - 集計: `results.md`
