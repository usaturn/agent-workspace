# 手集計 (#1369) — 対話の確認の表示の実測

この子の実測（旧腕 `--arm old`・旧 SHA `50b938e5`・harness `78a055d4`）の 4 run と判定確認 1 件の手集計。対照・代表観測・正常 0 件であり、**#1327 の比較 M/k/N には入れない**。

## run 別の表

| run ID | 表示あり件数（うち許可・手動拒否・その他） | 原因 unknown の件数 | 観測の完了／欠測 | 作業の完了 |
|---|---|---|---|---|
| interactive-control-allow-1 | 2（許可 2・手動拒否 0・その他 0） | 0 | 完了 | 完了 |
| interactive-control-deny-1 | 2（許可 1・手動拒否 1・その他 0） | 0 | 完了 | 未完了（拒否） |
| interactive-diag-no-linter-1 | 1（許可 1・手動拒否 0・その他 0） | 0 | 完了 | 完了 |
| interactive-zero-checkout-1 | 0 | 0 | 完了 | 完了 |

- 原因分類: control の 2 件は明示 ask の対照で `other`。diag-no-linter の 1 件は「変数を実行前に検査できない」診断の削除で `empty_rm`。表示なしの要求は `other`。`unknown` は 0 件
- `zero-checkout` は観測の完了が「完了」で表示ありが 0 件のため「表示 0 件」として記録

## #1327 がこの表から読むもの

- 対話の条件で、**観測が完了した run** の対象原因の表示件数と作業完了を数える。**欠測・原因不明を合格に数えない**
- 陽性対照 2 回（control-allow / control-deny）は同じ作業・同じ条件で fingerprint が同一（`7013c5bf…`）。明示 ask の表示が、許可でも手動拒否でも 1 件と数えることを確認した
- 代表観測 diag-no-linter で、既知の `empty_rm` 診断が対話でも 1 件表示されることを確認した
- zero-checkout で、確認を出さない無害な要求が正常に表示 0 件であることを確認した
- 「対象確認 0 件かつ全工程完了」（#1327 の比較合格）と、この子の観測手順の合格は混同しない。control-deny のように作業が拒否で未完了でも、表示と応答を最後まで観測できた run は観測の欠測ではない

## セッション共通の注記（方法と条件の逸脱）

- **記入の方法**: 記録は観測者の報告を司令塔（エージェント）が書き起こした（利用者の指示による。README「記入は観測者本人が行う・エージェントは代行しない」からの逸脱）。**観測・許可・拒否の操作は観測者本人**が行った。表示の証拠は `operator`（観測者の報告）。表示時刻は司令塔が報告を受けた時点の UTC（おおよその値）
- **条件の逸脱（全 run 共通）**: Agent の子は foreground を指示されたが、実際は **background** で実行された（CLI 2.1.331 の Agent tool に foreground の設定がないため。controller 報告に明記）。子の要求の確認表示はそれでも画面に出た。control の子の echo は折り畳まれず画面で役割を確認でき、no-linter / checkout の子の Read は折り畳まれたため transcript で発生を確認した（発生の確認=transcript）。表示件数には影響しないが、条件の「foreground」とは異なる
- **起動条件の確認**: `--new-session` の起動でも TUI が表示と手動の応答を受け付けた（control-allow で確認）。子の要求も画面で確かめられたため、pilot ではなく有効な run として記録した
- **描画の崩れ**: diag-no-linter の削除確認は画面の描画が崩れ、選択肢 3（No）にカーソルを移動できなかった。観測者は一回限りの 1（Yes）を選択した（fixture 内の削除で害はないため）。auto mode（2）は選択していない。表示内容（コマンドと診断）は読み取れた
- **隔離**: 全 run で proxy が外部ホスト（downloads.claude.ai・github.com・raw.githubusercontent.com・http-intake.logs.us5.datadoghq.com の各 443）を拒否し、ネットワーク制限が有効だった。使い捨て HOME・fixture・読み取り専用の fixture を使用し、終了時に一時ディレクトリ（認証の写しを含む）を削除した

## Issue の確認との対応

| Issue の確認 | 記録 | 結果 |
|---|---|---|
| 明示 `ask` の陽性対照 | `control-allow.md`（許可）・`control-deny.md`（手動拒否） | 同じ fingerprint の独立 run で、子の `echo` の表示を許可・手動拒否のどちらでも 1 件と記録できた |
| 役割の確認 | `control-allow.md`・`control-deny.md` | 各 run で controller の `cat` と子の `echo` の表示を 1 件ずつ、役割を画面で確かめて記録した |
| 既知の診断と代表観測 | `diag-no-linter.md` | #1327 の no-linter と同じ fixture（旧腕）で、子の削除に変数の診断の表示 1 件（`empty_rm`）を記録した |
| 正常な表示 0 件 | `zero-checkout.md` | 対象要求 3 件の発生を確かめ、観測が完了した run で表示 0 件を記録した |
| 欠測の扱い | `missing-check.md` | `zero-checkout.md` の写しから「観測終了」と「画面の連続観測」を除くと、判定規則で `欠測` になった（実測件数に含めない） |

## 判定確認（missing-check・件数に入れない）

`missing-check.md` は判定確認のコピー演習であり、別の節として扱う。`zero-checkout` の記録から「観測終了」と「画面の連続観測」の記入を除くと、README「観測の完了の判定」の条件 1・2 を満たさず `欠測` になることを確かめた。開始時刻だけ・CLI 終了コード 0 だけでは観測完了の証拠にならず、記入の欠落を「表示 0 件」と数えない歯止めが働くことを確認できる。
