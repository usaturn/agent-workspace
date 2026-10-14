# Issue #643: Hold 既定方針の変更の確認（2026-10-14）

## 範囲と方法

新規起動の未指定 Hold 方針を skip にする。start() / CLI の実生成記録と計画への引き渡しを、既存の fake GitHub と実ローカル bare remote fixture で確認する。実 PR の push・コメント・マージはテストで行わない。単独 review-fix-planning は変更しない。

スキル本文の編集前に、著者が同じ場面をスキル無し/旧版で適用し、編集後に新版で再適用した。これは著者の手順適用比較であり、新しいコンテキストのモデル行動評価や独立したレビューではない。委譲ツールの schema に repository が求める list/capabilities と async:false が無いため、架空の委譲は行っていない。

## 実 helper の RED → GREEN

既存の options 保存テストと再開テストをパラメータ化した。SKILL.md の文言、CLI parser の値だけの写し、撤去文言の不在を調べるテストは追加しない。

- 変更前: loop tests 55 passed。
- RED: 新規保存と計画の受け渡しを求めるテストは API の省略/None、CLI の省略の 3 件で None != skip。状態テスト全体は 3 failed / 24 passed。
- GREEN: loop tests 63 passed。API の省略/None/skip/fix、CLI の省略/skip/fix が実 run.json に保存され、cycle-begin の planning.hold_action へ同じ値で渡る。
- 旧 run の null/skip/fix を保存済み記録として読み込み、status → cycle-begin → run.json の読み戻しで維持される。新規既定値を既存記録の読み込みに適用しない。
- 既存の判断引き継ぎ・必須修正・停止・ロック・マージ照合のテストは残す。現在の新規 run の停止理由の例は Hold 未選択ではなく追加レビューの認可不足とし、停止の挙動は維持する。

## 同一場面の手順適用（著者による比較）

| 場面 | スキル無し | 旧版の適用 | 新版の適用 |
| --- | --- | --- | --- |
| オプション無しで新規起動、真正 Hold がある | helper の旧出力 null だけでは方針の根拠が無い。単独 planning 規則なら未選択で停止 | 利用者のオプションを足さず start。null を未選択として Hold で stopped。変更目標に対し不適合 | start にオプションを足さない。helper が保存・返却した skip を loop の既定として適用。理由付き Skip を残し、Hold 選択待ちだけで止めない |
| 新しい helper が未指定から planning.hold_action=skip を返す | 出力は分かるが、既定と明示選択の違いは不明 | 「利用者の明示選択として扱う」ため既定の出所を誤って表記 | run の実効方針として渡し、利用者が明示したという記録を作らない |
| 明示 --hold-action fix | 値は分かるが、分類の適用範囲は別途必要 | 真正 Hold のみ追加 Fix | 同じ。H/D1 の必須修正と Unverified をこの値で変えない |
| 旧 run の null を再開 | 新規既定を読み込みにも適用するか判断材料が無い | null は未選択 | 保存値 null を維持。Hold が残れば単独 planning の未選択規則どおり stopped |
| Hold と必須 Fix・Unverified が混在 | skip をすべてへ適用してよい根拠は無い | 分類は planning の規則 | 真正 Hold だけ理由付き Skip。Resolved と偽らず、必須 Fix と Unverified は既存規則を維持し、他の停止条件は省略しない |

## 計画入口との整合

全差分の著者レビューで、review-fix-planning の入口が入力方針を「利用者の明示選択」とだけ説明していることを確認した。loop の既定値をその出所のまま適用できるよう、ループからの `planning.hold_action` は実効方針として受け取ることを入口に補足した。単独の未指定、旧 null、採否・検証・最終化の条件は変更しない。文言照合の回帰テストは追加しない。

## 限界

手順適用比較はモデルが実際に指示に従うことの独立した証拠ではない。実エージェントを使った新鮮コンテキスト評価、実 PR の loop 完走は今回行っていない。過去の実機評価（2026-10-08-live-run.md）は変更前の事実として残す。
