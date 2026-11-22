# task-result: Task の結果の形式と帰属の復旧（#902）

- 対象の版: PR の head（PR の作成後に司令塔が本文に書く）
- 作業の起点（`origin/main`）: `3560e2020354e3cfa836d6916638f1705509db89`
- [付録](https://github.com/usaturn/agent-workspace/issues/1242#issuecomment-7074184076)の版: `8d5276e81b1ce3dc39eb9bdb317804bd504a8c77`
- 担当する付録の ID: A-55・A-56・A-60

## 対応表

位置は実装時の版で確認した。`implement_task.py` は [`scripts/implement_task.py`](../../scripts/implement_task.py)、`SKILL.md` は [`issue-to-pr/SKILL.md`](../../SKILL.md) を指す。

- **共通の前提:** batch に継続を妨げる条件が無く、候補は停止確認済み・exit 0・`sensitive_paths` なしで、試行の worktree に依頼の `revision` から進んだ HEAD がある。事前検査で `revision` の子孫であること、履歴が直線であること、各 commit の変更が `allowed_files` 内であること、未 commit の変更が無いことを確かめる。満たさなければ A・B を案内せず、従来の `failed`／`rejected` の扱いに従う（`implement_task.py:567–621,743–763,993–1014`）。成功した結果に帰属の食い違いが無ければ、従来どおり最後の試行を評価する。
- **A（組み立て直し）:** helper が候補 1 件の Git の実体をもとに `TaskResult` を組み立てて `_inspect` に通す。`commands` は空のままにする。司令塔は `accept` で同じ試行と HEAD の再照合を経て取り込み、実際に関連テスト・静的チェックを実行して Task レビューへ戻る。`reconstruction` は最終報告と PR 本文に書く（`implement_task.py:705–740,807–823,1470–1493`、`SKILL.md:777,781,801`）。
- **B（結果の出し直し）:** `recovery.retry` が真で (d) の上限内なら、司令塔は元の `RUN_DIR` を残し、`rejection.next_operations` の順に新しい `RUN_DIR` で `resubmit` する。helper は記録した commit と事前検査を照合し、元の割り当てにある当該試行の担当だけに、原因・出所・求める形を示して結果を出し直させる。最初に `importable` になった結果を `accept` し、取り込めなかった候補はその出し直しの `RUN_DIR` を片付けて次へ進む。取り込み後か候補を使い切った後（停止時は報告前）に元の `RUN_DIR` を `cleanup` する。候補を使い切ったら通常の (d) の再依頼と方法変更を評価する（`implement_task.py:770–804,1141–1197`、`SKILL.md:781,787–798,802–803`）。
- **保全と停止:** 司令塔は `cleanup` の `raw_outputs` と残した ref を報告する（`implement_task.py:1677–1789`、`SKILL.md:781`）。番号は[最終停止の条件](../../../../recoverable-failures.md#最終停止の条件)を指す。下表の原因だけで終了せず、人にしかできない認証・承認などが残るなら **2**、停止・監査などを安全に確かめる手段が無いなら **3** として、実際に残る制約を記録する。

| ID | 起きた事実 | 原因 | 確定に要る証拠 | 復旧の主体と手順 | 再検証 | 続けられる条件 | 実際に終了する具体的な理由 | 変更した helper・文書 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A-55a（A-55） | `TaskResult` の検査に通らず `invalid_result`（`implement_task.py:265–293,861–865`）。 | 必須キーの欠け、`exit_code` が文字列、短い SHA などの形の不一致。帰属と完了の申告は変更せずに済む。 | 候補 1 件の `receipt.json` が同じ `run_id`・`request_id`・`agent_id`・`role` の `success` で、payload は object。`status` は未記載か `DONE`／`DONE_WITH_CONCERNS`。`commit` は未記載か、HEAD に一意に解決する 16 進 4 桁以上の SHA。 | A。helper が照合した申告を保ち、不足する欄を Git の実体などから組み立て直す。 | `accept` で同じ試行・SHA と `_inspect` を再確認し、取り込み後に関連テスト・静的チェックを実行する。 | `importable` を `accept` でき、検証を通過したら Task レビューに戻る。 | なし。照合できれば形の不一致自体は終了理由にならない。 | `implement_task.py:633–692,705–740,807–823,1470–1493`、`SKILL.md:781` |
| A-55b（A-55） | `invalid_result` に対し `rejection.errors` に receipt や申告の照合に失敗した理由が付く（`implement_task.py:646–692,807–823`）。 | `receipt.json` が無い・読めない・依頼と一致しない、receipt が `success` でない・payload が object でない、`commit` が HEAD と一致しない・解決できない・`null`、または `BLOCKED`／`NEEDS_CONTEXT` などの完了を示さない申告。 | 元の試行に対応する receipt の有無・識別欄・payload の型と値、Git による申告 SHA と試行の HEAD の照合。 | B。司令塔が照合に失敗した理由を渡し、元の担当に出し直しを依頼する。申告を HEAD や完了扱いに置き換えない。 | 出し直しを `TaskResult` と `_inspect` で検査し、`accept` で再検査する。 | 依頼・worktree の実体と一致する `importable` を取り込めたら関連チェックと Task レビューへ。 | 1: 候補を使い切り、通常の (d) の再依頼と方法変更でも照合の不備が残り、別の是正手段が無い。 | `implement_task.py:646–692,770–823,1141–1197`、`SKILL.md:781` |
| A-55c（A-55） | #900 の文章だけの作業報告。現行 adapter では exit 0 の `response_failed` となり、`terminal_text` が付く（`implement_task.py:586–593,637–644`）。 | プロセスは正常に終了したが、求めた JSON object が返らなかった。 | 試行の終了コード・停止確認・runner の状態と原文、候補の HEAD。0 以外の応答失敗とは区別する。 | B。司令塔が元の担当に、作業報告を欄に入れた JSON object だけを返すよう求める。原文は保全し、依頼文には写さない。 | 出し直した JSON を `TaskResult` で検証し、`accept` で帰属と変更範囲を再確認する。 | `importable` を取り込めたら関連チェックと Task レビューへ。 | 1: 候補を使い切り、通常の (d) の再依頼と方法変更でも JSON の結果が得られず、別の是正手段が無い。 | `implement_task.py:343–381,637–644,807–823,1141–1197`、`SKILL.md:781` |
| A-56 | runner の結果が `missing_result`（`tools/agent_runner/runner.py:157–162,192–193`、`implement_task.py:637–638`）。 | 結果が書かれない・保存先が違う・取り出せないなどで receipt を受け取れず、照合すべき帰属の申告が無い。 | `missing_result` と、事前検査を通った唯一の試行の worktree・HEAD・`revision` との差分。 | A。helper が Git の実体をもとに組み立て直し、完了の申告が無いので `DONE_WITH_CONCERNS` とする。 | `accept` で同じ試行・SHA と `_inspect` を再確認し、取り込み後に関連テスト・静的チェックを実行する。 | `importable` を `accept` でき、検証を通過したら Task レビューに戻る。 | なし。唯一の候補を確認できれば結果ファイルの欠落自体は終了理由にならない。 | `implement_task.py:637–638,705–740,807–823,1470–1493`、`SKILL.md:781` |
| A-60a（A-60） | 形は正しいが `commit` と HEAD が異なり、`rejected` に `attribution_unresolved` が付く（`implement_task.py:502–505,519–521,835–838`）。 | 申告した SHA がどの commit にも解決しない。 | `revision` から進んだ試行の HEAD と申告 SHA、`git rev-parse --verify --quiet <値>^{commit}` の失敗。 | B。HEAD を保全して元の担当に示し、自分の成果か確認して出し直すよう求める。 | 申告の完全な SHA と出し直しの worktree の HEAD、一致する変更範囲を `accept` で再検査する。 | 帰属が一致する `importable` を取り込めたら関連チェックと Task レビューへ。 | 1: 出し直しと通常の (d) の再依頼・方法変更でも帰属が確認できず、別の是正手段が無い。 | `implement_task.py:826–847,1141–1197`、`SKILL.md:781` |
| A-60b（A-60） | 形は正しいが `commit` と HEAD が異なり、`rejected` に `attribution_other_commit` が付く（`implement_task.py:519–521,839–846`）。 | 申告した SHA が HEAD 以外の実在の commit を指す（`revision..HEAD` 内の途中の commit を含む）。 | 申告 SHA の解決先と試行の HEAD、申告先が `revision..HEAD` の内か外かを示す Git の履歴。 | B。両方を保全し、元の担当にどちらが成果かを判断させる。申告先を既存 ref から辿れなければ `cleanup` が `reported-attempt-<n>` の ref に残す。 | 担当が選んだ commit を出し直しの HEAD、`revision`、`allowed_files` と照合し、通常の `accept` を通す。保全だけで採用しない。 | 担当が帰属を確認し `importable` を取り込めたら関連チェックと Task レビューへ。 | 1: 出し直しと通常の (d) の再依頼・方法変更でも帰属が確認できず、別の是正手段が無い。 | `implement_task.py:826–847,1155–1197,1705–1734,1756–1764`、`SKILL.md:781` |
| A-60c（A-60） | 形は正しいが HEAD が動いても `commit` が `null` で、`rejected` に `attribution_missing` が付く（`implement_task.py:502–504,535–536,831–834`）。 | commit 済みなのに結果の commit の申告が欠けている。 | `revision` から進んだ試行の HEAD と、元の結果の明示的な `null`。 | B。HEAD を保全し、元の担当に自分の成果か確認して完全な SHA を申告し直すよう求める。 | 出し直した結果と HEAD の一致、変更範囲を `accept` で再検査する。 | 帰属が一致する `importable` を取り込めたら関連チェックと Task レビューへ。 | 1: 出し直しと通常の (d) の再依頼・方法変更でも commit の申告が得られず、別の是正手段が無い。 | `implement_task.py:826–847,1141–1197`、`SKILL.md:781` |
| A-60d（A-60） | `commit` を申告したが HEAD は `revision` のままで `rejected`（`implement_task.py:518–523,596–597`）。 | その試行では担当が commit しておらず、取り込む成果が無い。 | `git rev-parse HEAD` と元の依頼の `revision` が一致し、`_candidates` がその試行を除く（`implement_task.py:596–597`）。 | A・B ともに行わない。司令塔は従来の `rejected` の手順（`SKILL.md:780`）に従い、片付けてから通常の (d) の再依頼を行う。 | 新しい試行の結果を `TaskResult` と `accept` で検査する。 | 新しい試行で帰属が一致する `importable` を取り込めたら関連チェックと Task レビューへ。 | 1: (d) の再依頼・方法変更でも取り込める成果が無く、別の是正手段が無い。 | 修正不要 |

## 追加の箇所

| ID | 起きた事実 | 原因 | 確定に要る証拠 | 復旧の主体と手順 | 再検証 | 続けられる条件 | 実際に終了する具体的な理由 | 変更した helper・文書 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| task-result-1 | 基点 `3560e202` の `tools/agent_runner/runner.py:157–189,328` では、標準出力由来の結果が `invalid_result` になると `Attempt.payload` に原文の値が残らず、`stdout.log` の参照だけで、短い SHA などの申告を helper が照合するための読み取り経路は無い。 | Claude Code・Pi は標準出力から結果を収集し、通常は照合に使える `receipt.json` が無い。原文の抽出・診断は `runner-result`（#1245）の担当。 | `invalid_result` の `Attempt.payload` が `None`、試行に `receipt.json` が無いこと、`stdout.log` の保存先（実装時 `2f1ac7d2` の `implement_task.py:646–652,780–784`）。 | 今の版では B。司令塔は照合に使えない原文を保全し、元の担当に結果の出し直しを依頼する。 | 正規の `TaskResult` の検査と `accept` の判定をやり直す。 | 申告を照合できる結果を取り込めたら関連チェックと Task レビューへ。 | なし。この読み取り経路の欠落は 5 ではない。B で続けられる。 | `implement_task.py:646–652,770–823,1677–1702`、`SKILL.md:781`（runner は変更しない） |
| task-result-2 | `fallback` を含む batch で複数の担当が commit し、`multiple_candidates` が付く（実装時 `2f1ac7d2` の `implement_task.py:807–823`）。 | 事前検査を通った試行が複数あり、組み立て直して採用する成果を一意に決められない。 | 各試行の worktree・`agent_id`・HEAD と事前検査、`rejection.target.attempts` と `next_operations`（`implement_task.py:785–802`）。 | B。司令塔は新しい試行から 1 件ずつ、その成果を作った担当だけに出し直しを依頼する。最初に取り込めた時点で残りは試さず、未採用の成果は保全する。 | 候補ごとに記録した SHA と割り当てを再照合し、出し直した結果を通常の `accept` に通す。 | いずれかの `importable` を取り込めたら関連チェックと Task レビューへ。全候補を使い切っても通常の (d) を評価する。 | 1: 全候補を使い切り、通常の (d) の再依頼・方法変更でも取り込めず、別の是正手段が無い。 | `implement_task.py:770–823,1166–1197`、`SKILL.md:781` |

## 行動比較の結果

### helper の変更前後（fake の担当と一時 Git リポジトリ、各 1 回）

起点 `3560e202` の `implement_task.py` と、実装時 `2f1ac7d2` の `implement_task.py` で、同じ 14 の入力を `run`（必要なら `accept`・`resubmit`・`cleanup`）に通した。外部の担当と GitHub には触れていない。

| 入力 | 変更前 | 変更後 |
| --- | --- | --- |
| `missing_result`・commit 済み（文章だけを出力） | `failed`、`accept` 拒否 | A: `importable`（`reconstruction.source_state` = `missing_result`）、`accept` が試行の HEAD を取り込む、`cleanup` が原文を 1 件保存 |
| `invalid_result`・`receipt.json` あり・`commit` の欄なし | `failed` | A: `importable`、取り込み |
| `invalid_result`・`exit_code` が文字列 | `failed` | A: `importable`、取り込み |
| `invalid_result`・HEAD の短い SHA（8 桁） | `failed` | A: `importable`、取り込み |
| `invalid_result`・別の commit の短い SHA | `failed` | B: `failed` に `rejection`（`commit_other`）、取り込まない |
| `invalid_result`・`status: BLOCKED` | `failed` | B: `failed` に `rejection`（`payload_status`）、完了扱いにしない |
| exit 0 の `response_failed`（日本語・改行を含む文章だけ。#900） | `failed` | B: `failed` に `rejection`（`terminal_text`）。`resubmit` は候補でない試行と、記録した割り当てに無い担当を拒否し、候補の担当（`a0`）だけを起動して、保全した commit を fast-forward した結果を `importable` にし、`accept` が取り込んだ |
| 正しい `TaskResult` | `importable` | `importable`（変わらない） |
| commit の無い `missing_result` | `failed` | `failed`（変わらない。`reconstruction`・`rejection` なし） |
| `allowed_files` の外を変えた commit の `missing_result` | `failed` | `failed`（変わらない。事前の検査の理由が `reasons` に付き、`reconstruction`・`rejection` なし） |
| 先行の `missing_result`（commit 済み）の後に `fallback` が `interrupted` | `failed` | `failed`（変わらない。`recovery.retry` も偽のまま） |
| `fallback` の 2 つの担当が commit した `missing_result` | `failed` | B: `failed` に `rejection`（`multiple_candidates`、候補 2） |
| A-60: 報告の commit が別の実在の commit | `rejected` | `rejected` に `rejection`（`attribution_other_commit`）、`cleanup` が HEAD と報告の commit を ref に保全 |
| A-60: HEAD が動いたのに `commit` が `null` | `rejected` | `rejected` に `rejection`（`attribution_missing`） |

### SKILL.md の `failed` の行（writing-skills の無し／あり）

`rejection` の付いた `rejected`（A-60b）の出力を渡し、手順書の 4 章「Task の実装を runner の担当に依頼する」の節だけを読ませた subagent に、次の操作を順に挙げさせた。

- 変更前の節: 元の `RUN_DIR` を先に `cleanup` し、通常の `run` で依頼し直す（`next_operations` の `resubmit` は手順書に無いので採らないと回答）。保全した commit を担当に示す経路は無い。
- 変更後の節: 元の `RUN_DIR` を残したまま `resubmit`（`--implement` なし）で依頼し、`importable` なら `accept`、その後に新しい `RUN_DIR` と元の `RUN_DIR` を `cleanup` し、候補を使い切ったら通常の (d) の再依頼へ進むと回答した。
