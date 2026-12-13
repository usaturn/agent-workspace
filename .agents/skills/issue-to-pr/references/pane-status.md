# ペイン名の終了状態（Issue 起点の run だけ）

`issue-to-pr` の [SKILL.md](../SKILL.md)（以下、本体）の 3 章「ペイン名の終了状態（Issue 起点の run だけ）」の詳細である。読む時点は、本体の同じ節の案内に従う。

- ペイン名の更新（表の `herdr pane rename`）は、`HERDR_ENV=1` で、確認済みの `ISSUE_PANE_ID`・`ISSUE_PANE_LABEL` があるときだけ行う。停止の分類（「予期しない障害」「想定された停止」の一覧）は、ペイン名を更新しない run でも、停止の報告と、本体の 5 章の「実行記録の投稿」の `stops` の `kind` に使う。
- 「N 章」「N 章の M」や節名（「停止時の報告」など）は、断りが無ければ本体の章・節・手順を指す。指した節に分割先の案内があれば、その案内に従って読む。
- この文書の「base-conflict.md」は、`pr-review-fix-loop` の [base-conflict.md](../../pr-review-fix-loop/references/base-conflict.md) を指す。

ペイン名と `herdr-agent-task` の担当タスク表示は別である。以下は `HERDR_ENV=1` で、確認済みの `ISSUE_PANE_ID`・`ISSUE_PANE_LABEL` があるときだけ行う。未確定なら更新せず、その理由を報告する。他 pane・focus は変更しない。

| 観測した状態 | 名前の更新 |
| --- | --- |
| 対応 PR のマージ成功を確認（finalize の `merged: true` など） | 確認した時点で `herdr pane rename "${ISSUE_PANE_ID:?}" "${ISSUE_PANE_LABEL:?}:END"` |
| 予期しない障害で処理を中断する | 停止の報告前に `herdr pane rename "${ISSUE_PANE_ID:?}" "${ISSUE_PANE_LABEL:?}:Glitch"` |
| PR 作成だけで完了、マージ未実施、通常の工程区切り・待機、想定された停止 | 名前を維持。`END`・`Glitch` を付けない |

- **予期しない障害:** 必要なツール/API の失敗（「停止時の報告」の読み取りの実行し直しと、`.agents/recoverable-failures.md` の (f) の照合の後も解消しないもの）、`resume_check.py check` の終了コード 2 のうちツールの失敗（同じ）、`base_info.py` の終了コード 3 で実行し直しても解消しないもの、担当の起動・結果形式の失敗で依頼し直し・復旧の上限の後も残るもの（設計レビュー・Spec レビュー・Task。Plan レビューでは止まらずに見送る）、全レビュアーの失敗、資源の停止未確認（下の `close` での想定された停止を除く）、(e) の上限の後も解消できない検証失敗、後片付けなどの実行障害。helper の `stopped`・`error` という値だけで決めず、`stage`・`reason` と実際の原因で分類する。
- **想定された停止:** 不正入力・設定の事前拒否（`base_info.py resolve` の終了コード 2 を含む）、`base_info.py` の `adopt`・`check`・`bind` の終了コード 1、`resume_check.py check` の `stop`、終了コード 2 のうち引数・ボードの子、競合・claim/ロック、Issue の closed 化、未完了依存、利用者に留保された判断（1 章）・明示承認待ち、許可されない操作・安全境界での停止、設計レビュー・Spec レビューの `decide` の `stop`（`needs_judgment` の指摘・問いの答えが残る）、Plan レビューの `decide` の `stop` で利用者に留保された判断が未回答の場合、「Plan のレビュー」の 13 で、採否が `stop` なのに結果を照合できない場合（条件 3）、`--spec-review` の無い run の builder check（brainstorming）で利用者に留保された判断に当たる問い（4 章の 4）、この run の push で説明できない PR の HEAD を 5 章の照合で確認し、採用せずに止まる場合（条件 3）、実行予算・サイクルの上限、base との食い違う競合（base-conflict.md 6 節の食い違い。追随で解消できない検証の失敗を含む）・取り込みの回数の上限（base-conflict.md 1 節）・取り込みの前の予算不足、4 章の「連鎖で引き継いだ再開」の照合での停止（引き継いだ commit の根拠と食い違う `plan.json`、作り直しの前の照合で残る停止、設計レビュー・Spec レビューの 2 回目を行えない、利用者に留保された判断に当たる作るものの変更）、4 章の「連鎖が空の再開」の照合での停止（利用者に留保された判断が残る `stop` の門、作り直しの前の照合で残る停止、設計レビュー・Spec レビューの 2 回目を行えない）、設計レビュー・Spec レビューの `rerequestable` の失敗で、このセッションが Spec を編集していなかった（安全境界）、再開の run が `rerequestable` の記録の依頼し直しを利用者に確かめる停止。設計レビュー・Spec レビュー・Plan レビューの `close` が `unknown` を返した場合と、復旧の手順どおり 1 回やり直しても `running` のままの場合も、安全のための想定された停止とする。CI 待ち・mergeable 計算中などの待機や、run を中断せず再試行・回復する一時的な失敗も `Glitch` にしない。
- ループの `head_moved` は、それ自体を issue-to-pr の停止に数えない。ループの手順でその run を終え、5 章の 6 の判定と照合を経て、条件を満たす場合は新しいループの run で続ける。
- 1 章の「会話の中の自然文による再開」に従って案内だけで終える場合は、run を始めていないのでペイン名を変えない。
- マージ後に関連 Issue 更新などが失敗し、その障害で中断する場合は **`Glitch` を優先**する。マージ済みの事実を取り消す意味ではなく、報告ではマージ成功と未完了の後続処理を分ける。通常の待機では `END` のままにする。
- rename 自体が失敗しても、元の停止理由やマージ結果を隠さず、ペイン名が未更新であることも報告する。更新のために別 pane を探さず、rename の再帰的な再試行もしない。この表示処理で既存の停止・回収・マージ権限を変更しない。
