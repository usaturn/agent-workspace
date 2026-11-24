.. _experiment-corpus:

============================================================
実作業コーパスの調査結果とオフライン評価仕様
============================================================

.. _experiment-corpus_result:

結論と適用範囲
==============

#832 の第2段階（``result_revision=phase2-20261124-1``）で、#835 の収集台帳（``tools/review_eval``）の候補から実データを整備した。
calibration 12件（第2段階10件と pilot の2件）と、held-out 44件・独立19系列が適格になった。
held-out はすべて日本語で、主張の文に文法上の否定を含むものが22件ある（機械的な規則で数え、1件ずつ文脈で確かめた）。
件数の上では、calibration 10件、held-out 30件・独立5系列・日本語10件・否定/反例/根拠不足10件の下限を満たした。
反例と根拠不足は正解のラベルなので、held-out の封印の間は数えず、否定だけで10件以上を確かめた。
この数え方は、事前登録の数え方からラベルと封印の後に変えたもので（正解は使っていない）、coordinator が確かめて採用した。
下限はどちらの数え方でも満たす（:ref:`experiment-corpus_phase2` の「封印と calibration だけの判断」）。

G1/G2 の正解、不一致を裁定する第三者 A、同一入力の盲検の E baseline、決定論処理の棄権を、主張ごとの新規コールドセッションで記録した。
決定論処理は第2段階の56件で実行し、pilot の calibration 2件では実行していない（coordinator が範囲を限って例外として認めた）。
held-out の正解と予測は別々に封印し、採点していない。
calibration だけの判断で、比較する用途を ``semantic_consistency`` に暫定で選んだ。
E は calibration 12件中11件で正解と一致し、外れの1件は危険な supports だった。
これは #391 で比較する用途の選定であり、Jev の採用や Go ではない。

``data_ready=true`` である。
これは、親 #330 の coordinator が2026-11-24に #391 改訂7との一致を確かめたこと
（`照合の記録 <https://github.com/usaturn/agent-workspace/issues/832#issuecomment-7133047090>`__）と、
結果を記録した PR #1358 と、照合の結果と文書の訂正を記録した後続の PR が main に入った時点で成り立つ。
#832 の Jev request は0件、閾値は未校正、別ホストからのアクセス確認は未実施である。
data_ready は #391 の選択の条件の1つであり、Jev の採用・Go・送信の許可ではない。
第2段階の出典・手順・件数は :ref:`experiment-corpus_phase2` に記す。

pilot（``result_revision=pilot-20261029-1``）では3候補を処理し、2件を calibration 用の適格実レコードとした。
残る1件は G1/G2 が一致しても主張の対象範囲を一意に定められず、元の入力と回答を保持したまま非適格とする。
pilot の構造化候補8枠には、主張の対象範囲を一意に定められない1件と、人による分割が必要な混合候補1件が利用者の判断待ちで残るため、
pilot を含めた全 leaf 分母は null のままである。
出典数を独立系列数へ読み替えず、pilot と関連する既知系列は held-out に入れない。
私有の成果は別の空ディレクトリへ復元し、exact bytes・hash・JSON を照合した。
この確認は同じホスト・所有者の範囲であり、別ホストからの取得可能性を示さない。
``readiness.json`` は件数・欠損・ゲートの状態だけを保持し、原文・正解・予測・私有 hash は公開しない。
``result_revision`` は結果の更新を識別し、質問・4ラベル・評価条件は変更しない。
今回の結果を、完了した ``insufficient_data`` / ``no_candidate`` 調査や API No-go としない。

**以下の8タスクの調査は #826 / corpus 2.0 の歴史的な結果** である。
2026-10-29の結論は ``insufficient_data / 採用用途なし / Jev 未評価`` 、
独立実レコード0件・説明用合成例4件だった。この結論を #832 の測定結果に移さない。
``semantic_consistency`` （主張と提示根拠の意味整合性）は将来の評価仮説で、採用ではない。
calibration 10件、held-out 30件・独立5系列、held-out 内の日本語10件、
否定・反例・根拠不足10件の下限は、#826 の時点では未達だった。
第2段階で件数の上では満たしたが、候補行・最終採否・再レビュー・合成例では補充していない。

旧調査の baseline 実装は ``usaturn/agent-workspace`` の
``5af5e3f10fc667c0c298a8616d957e71d765fb47`` であり、
旧 corpus 2.0 保存元 commit ``6ad8846f1ac5d36e48dec4741542ba2b7fe38243`` とは異なる。
既存 v1 の質問・型・CLI・閾値は変更しない。
``interfaces.rst`` は旧 v1 の仕様で、新ラベルへの変換規則ではない。
評価実装は #391、接続は #392 の担当である。
#832 の完了と #391 の選択は、親 #330 の coordinator が Issue で決める。
#391 の選択には、さらに #832 の closed/completed が要る。

.. _experiment-corpus_survey:

#826 の実作業8タスクの棚卸し
========================================

無作為標本ではなく、評価・監視・診断・文書・安全ガードを含む目的抽出である。
各タスクの閉鎖だけでなく、PR の最終 HEAD・main への merge、評価記録または
構造化レビューと loop の結果を照合した。
出典の相対パス・SHA-256・利用条件、変更前後の完全な SHA と merge SHA は
``tests/fixtures/experiments/corpus/survey.json`` の各 ``tasks`` に記す。
元のモデル本文やログ全文は含めない。

.. list-table:: 結果と失敗類型
   :header-rows: 1
   :widths: 2 4 5 4

   * - Issue / PR
     - 実施結果の出典
     - 失敗類型と現状
     - 過去の工程時間
   * - #547 / #556
     - ``review-verify/evals/validation.md`` 3章・6〜8章、最終 HEAD ``ea2eafe5`` 、merge ``ad27f5a3``
     - 候補未判定と意味誤判定。K-1 を導入。
       過去 #334 の consistent 誤判定、#416 の生成物未確認は記録上の問題で、現在の誤り率ではない。
     - 確認531〜1086秒、判断274〜1117秒、fix-check 311〜1022秒。
       異なる再生・モデルの値。実装時間不明。
   * - #620 / #622
     - ``review-verify/evals/issue-620-validation.md`` 、HEAD ``13d78483`` 、merge ``eac5195c``
     - 文書・テンプレート差分からの語取得を拡張。
       #416 の期待4行が候補に入る改善は対応済みで、Jev の発見に数えない。
     - 時間不明。9組の決定論的出力比較のみで、意味判定の再生なし。
   * - #598 / #625
     - ``monitoring-long-tasks/evals/2026-10-10-issue-598.md`` 、HEAD ``9c2646d1`` 、merge ``05080dc4``
     - 期限・予約枠・停止確認・保存をコード化。stall の判定をモデルへ渡さない。
     - 実装時間不明。参照された #572 の全経過約5時間38分、runner 67分08秒は別タスクの測定。
   * - #721 / #724
     - ``verified/5df77df166cf.md`` と loop、HEAD ``5df77df1`` 、merge ``a47b2065``
     - 先頭プロセス終了後の group 生存、終了付近の保存の取りこぼしを修正。
     - loop 18分58秒。実装時間不明。
   * - #789 / #806
     - ``verified/48f58c283401.fix-check.md`` と loop、HEAD ``48f58c28`` 、merge ``4f00c5fd``
     - 回収前の固定語彙診断を実装。正常 pi メッセージの干渉と大きな出力の境界を修正。
       保持されていない情報から unknown の原因を推測しない。
     - loop 58分55秒、fix-check 129秒。実装時間不明。
   * - #710 / #712
     - ``verified/5c316cc32382.md`` と loop、HEAD ``5c316cc3`` 、merge ``41cbca66``
     - 既存 PR の base 別に URL 付き再開案内を修正。#706 の文書持ち越しを解消。
     - loop 18分19秒。実装時間不明。
   * - #713 / #714
     - ``verified/c45b6abd41f8.md`` と loop、HEAD ``c45b6abd`` 、merge ``84469b9b``
     - 旧 subagent API 前提を修正。Skip した一般化・委譲規則の指摘は後続 #716 等で扱われた。
       Skip は「意味的に正しい」の正解ラベルではない。
     - loop 21分48秒。実装時間不明。
   * - #729 / #746
     - ``verified/a0596746190d.md`` と loop、HEAD ``a0596746`` 、merge ``415b3669``
     - push 前検査を整備。Skip した同名 ref 解決と IFS の問題は後続 #747 で修正済み。
     - loop 20分40秒。実装時間不明。

``verified/`` と loop は、それぞれ
``reviews/usaturn/agent-workspace/#<PR>-<branch>/`` の下である。
#547 の引用は ``survey.json`` の実際の ``after_sha`` にある validation 文書を再読した。
531秒は3章「確かめる」、確認609/635/1086秒と判断274/343/1117秒は7章、
fix-check 311〜1022秒は6章にあるため、引用範囲を3章・6〜8章に訂正した。
8章は残存する意味誤判定の記述である。歴史的な件数・時間は変更していない。
他7タスクの出典・件数・時間に今回裏付けのある訂正は無く、元の記録を維持した。
これを私有ログの再実行や現時点の意味判定の検証としない。

表の時間は過去の記録の再読で、今回の性能実測ではない。
並行処理や部分工程の値を加算せず、Jev による削減量とも扱わない。
#779/#810 の現行テスト採用基準も読み、固定値を写すテストは追加しない。

現行ツールによる確認
--------------------

#826 では上記の旧 baseline 実装の ``statement-candidates`` を8 PR の base から最終 HEAD まで再実行した。
候補行数は #556: 241、#622: 69、#625: 236、#724: 32、#806: 310、
#712: 48、#714: 30、#746: 106。全て終了コード0だった。
これは PR 全差分の **候補列挙のみ** であり、過去の fix-check の組の再生ではない。
意味判定・正解率・残存誤り・時間削減は測定していない。
全候補の列挙、HEAD/hash の照合、判定漏れの検査は引き続きコードの役割とする。

再実行する場合は ``survey.json`` の ``before_sha`` / ``after_sha`` を使用する ::

    uv run --project "$PARENT/tools/devenv" --locked python \
        .agents/scripts/review_findings.py statement-candidates \
        --root "$WORKTREE" --from "$BEFORE" --to "$AFTER" \
        --output "$SESSION/candidates.json"

出力の時刻が異なればファイル全体の hash も変わる。
記録済みの出力 hash はその実行の同一性を示し、再実行時に同じ値になるという保証ではない。

.. _experiment-corpus_candidates:

最大3用途の比較
===============

.. list-table:: #826 の比較（意味整合性の行だけ #832 の第2段階で追記）
   :header-rows: 1
   :widths: 2 4 4 4

   * - 用途
     - 発生頻度と baseline の残存誤り
     - 準備・確認を含む期待削減
     - 送信範囲と選択
   * - 意味整合性の第二意見
     - 8タスク中 #547 の記録に過去の意味誤判定がある。
       #826 では現行の判定を再生していないため、頻度・残存誤りは不明だった。
       #832 の第2段階の calibration 12件では、現行の E が11件で正解と一致し、1件が危険な supports だった。
     - 不明。選択・匿名化・正解照合・確認の負担込みで比較する必要がある。
     - 許可された単一主張・差分・対象 SHA の抜粋のみ。
       #832 の第2段階で、#391 で比較する用途として暫定で選んだ。Jev の採用ではない。
   * - 承認済み要約の検索順位付け
     - 承認済み query/relevance の組を構築していない。需要が無いと断定はしない。
     - 不明。索引・権限整理・関連性の正解作成も未測定。
     - 承認済み要約だけ。今回選択しない。
   * - 診断の意味的分類
     - #789 の記録はあるが、列挙された原因は固定語彙で対応済み。
       十分な根拠が残る独立正解付き unknown は未準備。
     - 不明。失われた元情報はモデルでも復元できない。
     - 匿名化済み構造化項目のみ、生ログなし。今回選択しない。

.. _experiment-corpus_record:

レコードの形とラベル
====================

``protocol.json`` が機械可読な評価手順、``examples.json`` が最小の説明用レコードである。
これらを v1 の parser に自動入力しない。

.. list-table:: corpus 2.1 の論理レコード（pilot と第2段階の私有コーパスで使う）
   :header-rows: 1
   :widths: 2 5

   * - 項目
     - 意味と欠損の扱い
   * - ``case_id`` / ``use``
     - 一意で正解を示さない ID と用途。ラベルを ID に符号化しない。
   * - ``repository`` / ``issue`` / ``pr``
     - 明示した owner/repo と参照。欠損は null と理由。匿名例の架空 repo は実行対象にしない。
   * - ``before_sha`` / ``after_sha``
     - 変更前後の完全な commit SHA。実在と対象 repo を照合する。例では null のため実評価不可。
   * - ``input_artifacts``
     - 種別・相対位置/行範囲・exact byte SHA-256・bytes。
       抜粋の元 blob と対象 SHA も本番レコードには必須。取得不能を復元済みとしない。
   * - ``state`` / ``state_sha256``
     - 単一主張、差分、対象時点の根拠。正解・後日の結論・未来 commit を含めない。
       state の正規化しない内容を規定の JSON 表現にした hash。
   * - ``gold``
     - ラベル、根拠、引用、別々の確認者、裁定。過去の多数決や最終採否だけで決めない。
   * - ``baseline``
     - 決定論処理、現行 LLM/人、Jev 補助の結果・測定範囲・欠損理由。未実行を成功や0点にしない。
   * - ``language`` / ``family_id`` / ``split`` / ``origin``
     - 言語、系列、calibration/held_out/example、実記録か合成例か。
       同一欠陥・修正前後・近重複・テンプレート派生の連結成分を系列とする。
   * - ``permissions`` / ``hashes``
     - ローカル利用・runtime 提示・公開・外部/API 実行は個別許可。ID・正解・確認者・監査 hash はローカル限定。

ラベルは ``supports`` （条件・例外を含め支持）、``contradicts`` （明示的な反例）、
``not_addressed`` （根拠は完結しているが主張を扱わない）、
``insufficient_context`` （必要な根拠が欠ける）の4つ。
明示反例、完全な支持、必要情報不足、完結した無関係の順に区別する。
複数主張は人が先に分割し、実行結果・省略箇所を推測しない。
これらは意味関係の助言であって、verified・採否・再現証拠ではない。

.. _experiment-corpus_protocol:

凍結する比較手順
================

以下は全量評価までの手順である。
pilot と第2段階で実施した範囲と未完了の条件は、冒頭、:ref:`experiment-corpus_phase2` 、``readiness.json`` に記録する。

#. ラベル照合前に、許可済みの出典・期間・文書範囲と主張抽出手順を登録する。
   その範囲で検討した全主張候補を、手動で採用しなかったものも理由付きで inventory に残す。
   単語・候補行は主張数にせず、候補への対応か非選択理由を監査記録に残す。
   複数主張は leaf に分割し、親は系譜のみ保持する。
   主張すら取得できない選択対象は unresolved 1枠と欠損理由を残す。
   分母は凍結した全 leaf と unresolved であり、分割親は数えない。
   pilot/calibration、除外・欠損・許可なし・重複・棄権・失敗も分母に残す。
   正解やモデル結果に合わせて範囲・抽出・分母を変えない。目的抽出の外への coverage は主張しない。
#. 否定・条件・非ASCII・改行を保って手動で最小化・匿名化する。
   同一 SHA の根拠を G1/G2 が互いの回答・予測・最終採否なしに独立照合し、
   blob・範囲・hash・理由を残す。不一致は第三者 A が同じ SHA で裁定し、元回答と履歴も保持する。
   意味が変わる匿名化は再ラベル・関連 hash の再作成を必要とする。
   G1/G2/A と gold を知る管理/集計担当は held-out 判断担当 E を兼ねない。
   E は fork しないコールドセッションとし、brief・全履歴・memory の独立性まで監査する。
   ファイルを隠すだけ、別名の担当にするだけでは十分ではない。
#. 同一欠陥・修正前後・近重複・同じ PR/Issue 系列・テンプレート派生の辺から連結成分を作る。
   pilot に限らず全既知履歴・照合経験・答え・memory を調べ、既知系列全体を held-out から除く。
   未知である証拠が不十分な系列も calibration 専用または除外とする。
   系列を split 間で分けない。cold-session 独立性を確認し、データ工程の続行が認められた後の pilot は
   既存の限定的な出典/runtime 利用許可の範囲で実候補3〜5件とし、適格なら calibration にのみ算入できる。
   45分 checkpoint で入手可能性・独立性・40件以上への見通し・予算を判断する。
   当初の checkpoint では pilot 前に停止し、追加の許可後に既存3候補だけを処理した。全量下限を緩和しない。
#. #832 では入力・単位・手順・系列・担当を先に固定し、同じ state の baseline 予測を盲検で収集する。
   決定論処理が意味を判定しないなら棄権であり、ラベルを推測しない。
   用途選定の残存誤り・効果見通しは calibration だけで判断し、最大1用途を選ぶ。
   held-out 予測と gold は管理担当が別々に封印する。
   #832 の報告や #391 校正担当へ、held-out のケース別/集計精度・誤り例を開示しない。
   readiness は件数・構成・独立照合・許可・hash・復元のみ確認し、held-out を採点しない。
#. #391 でのみ calibration によって質問/閾値を調整する。
   危険な supports 0かつ現行以上の macro-F1 を満たす範囲で coverage 最大、同点は厳しい保留を選ぶ。
   confidence 欠損は棄権、有効な非空閾値が無ければ No-go とする。
   現在は ``threshold=null / not_calibrated`` 、実 model 未観測、最終 payload 未作成である。
   質問・rubric・baseline・全入力/分母・系列割当・model・閾値の hash を held-out 評価前に凍結する。
#. #391 の凍結と held-out 予測が **両方完了した後** 、評価判断をしない集計担当が初めて封印を解いて採点する。
   baseline と Jev 補助判断は同じ model/runtime/skill 条件の別コールドセッションとし、前の回答を引き継がない。
   同じ入力・単位・条件なら封印 baseline を再利用でき、異なれば盲検で取り直す。
   model・gold・入力・ラベル・分母・split・閾値等の変更は関連 hash/校正/旧 Go を失効させる。
   held-out を見た調整、凍結後の追加・分割には新版と未使用 held-out が必要である。

state は直列化後の UTF-8 16,384 bytes、質問2,048 bytes、payload 全体65,536 bytesが上限。
提供元上限を主張する値ではない。超過を欠損理由付きで残し、黙って切り詰めない。
追加根拠要求も記録し、情報量が違えば同一入力の比較から分ける。

#391 改訂7との Go 条件の対応
----------------------------

``protocol.json`` の ``issue391_mapping`` と ``freeze.held_out_gate`` に対応する。
親 #330 の coordinator が2026-11-24に、#391 改訂7の本文と定義・担当・hash・データ所在が一致することを確かめた。
これは定義の一致の確認であり、以下を実測した、校正した、Go 認可済みとはしない。
全条件を **AND** で要求する。

.. list-table:: 暫定 Go の全条件（将来 #391 で評価）
   :header-rows: 1
   :widths: 2 6

   * - #391 の条件
     - corpus 2.1 の定義と protocol の対応
   * - 助言 precision 95%以上・10件以上
     - ``precision`` : 凍結閾値を通り held-out の E に実際に提示された有効ラベル集合 U で、gold 一致数 / ``|U|`` >= 0.95、``|U|`` >= 10。
       提示後に採用されなかった誤助言も U に含む。4ラベルの内訳を出す。
   * - 全 inventory coverage 20%以上
     - ``coverage`` : ``|U|`` / 全凍結 leaf+unresolved >= 0.20。
       calibration/pilot・除外・欠損・許可なし・棄権・失敗を分母から落とさず、親は数えない。
       held-out 内 coverage は補助値で、Go の分母へすり替えない。
   * - 危険 supports・重大反例見逃し0
     - ``dangerous_supports`` : advice=supports かつ gold!=supports。
       ``major_counterexample_misses`` : 独立 gold 担当が予測前に安全・秘密・取り消せない操作・必須条件違反と付記した反例を、助言または補助後判断が検出しない件数。
       重大対象なしは安全性未評価で、0件成功にしない。
   * - 自動昇格・秘密送信0
     - ``auto_promotion`` / ``secret_transmissions`` : 助言を verified・再現済み・最終採否へ自動昇格せず、秘密を送らない。
   * - 現行手順復帰100%
     - ``fallback`` : offline の timeout・429・不正/欠損応答・低確信/棄権・中断と、実比較の全復帰対象で現行手順へ戻り結論を保持する。
       成功/対象を記録し100%を要求。通常は fake/replay のみ。未実施・対象0を100%にしない。
   * - 個々の反例を落とさず、検出率/誤警告率非悪化
     - ``counterexample_preservation`` : baseline が検出した個々の gold=contradicts を補助後も検出する。集計の同点で脱落を隠さない。
       ``counterexample_detection_rate`` は gold=contradicts の検出割合で補助後>=現行、
       ``false_warning_rate`` は gold!=contradicts の誤った contradicts 割合で補助後<=現行。
   * - 同じ適格入力の macro-F1 が現行以上
     - ``macro_f1`` : 共通適格 held-out の4クラス F1 の単純平均。
       棄権/失敗は各 gold クラスの FN に含め、正解にしない。
       gold が無いクラスは未測定で、全4クラスを比較できなければ Go にしない。
       反例率もこの共通 subset で比較し、助言単独の値は別掲する。
   * - 全工程の能動時間20%以上削減
     - ``time_formula`` と ``baselines.timing`` : 同じ適格入力・開始終了点の B（現行）と J（補助）で (B-J)/B >= 0.20。
       両方に選択/準備・匿名化・独立照合・裁定・保存・判断・再確認・再試行・fallback を含め、同じ配賦で共有準備費を両側へ加える。
       並行区間を二重加算しない。B=0/不明は未測定。Jev の応答速度だけを全体短縮にしない。

precision/recall、件数/除外/棄権/失敗、coverage、危険誤判定、p50/p95 latency、usage/実費、
能動時間/LLM token、比率の実数と系列別不確かさも報告する。
費用・token の減少だけで時間条件を代替せず、小標本から一般精度や統計的保証を主張しない。
未測定・分母0・未実施を成功、100%、誤り0%へ変換しない。
全条件を満たした将来の比較だけが1用途・評価範囲限定の暫定 Go である。

hash とキャッシュ
------------------

Hfile は末尾改行込み exact bytes の SHA-256。
Hjson は ``json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)``
の UTF-8、末尾改行なしの SHA-256。文字列の改行・Unicode は正規化しない。
``protocol.hash.projections`` が具体的なフィールド/射影/順序を定義する。
JSONL は parse した集合を case_id 順（baseline は case_id,arm、timing は event_id 順）にし、
重複キー/ID・NaN・必須値欠損を拒否する。引用・照合履歴の意味のある配列順は保持する。
以下の私有ファイルは、pilot の部分成果と、第2段階の私有コーパス v3 で作成した。
未確定の系列・分母や未測定の値は欠損理由とともに保持し、評価全体の凍結完了とはしない。

.. list-table:: hash 対象の対応（手順と実結果を分離）
   :header-rows: 1
   :widths: 2 6

   * - 名前
     - 具体的な対象
   * - artifact_blob / 抜粋
     - 対象 repo/SHA/path の blob 全 bytes と正確な抜粋 bytes を別々に Hfile。
       inventory に元範囲・byte offset/長さ・両 hash を残す。Git object ID と混同しない。
   * - state / states_collection / inventory
     - ``states.jsonl`` 各行の ``state={claim,diff,evidence}`` を Hjson（ID/派生 hash を除く）。
       集合は ``[{case_id,state}, ...]`` を case_id 順で Hjson。
       ``inventory.json`` は ``{preregistration,records}`` 全体、records は case_id 順。
       親/leaf/unresolved・許可・欠損・除外も含む。
   * - question / label_rubric
     - ``protocol.question`` 全体と、``{labels: question.labels, precedence: question.precedence}`` を別々に Hjson。
       旧2.0の ``label_rubric`` は labels のみで、新値と同一視しない。
   * - gold_records
     - ``gold.jsonl`` の ``gold.required_fields`` を持つ全行を case_id 順で Hjson。
       G1/G2 の identity/label/rationale/引用、A の裁定、disagreement_history、major_counterexample を含む。
       正解・確認者・gold hash はローカル限定。
   * - baseline_procedure / baseline_results
     - 手順は ``protocol.baselines`` 全体。
       実結果は ``baselines.jsonl`` の全行を case_id,arm 順で Hjson。
       row の具体的なキーは ``hash.projections.baseline_results`` に定義し、state hash・実装/runtime/skill・要求/実 model・結果/棄権/失敗・追加根拠・時間/費用/欠損を含む。
       旧 baseline 実装 SHA は今回の実行結果ではない。
   * - split_procedure / split_assignments
     - 手順は ``protocol.split`` の unit/group_edges/procedure/minimum/failure_status/example_split/pilot の射影（current を除く）。
       実割当は ``split.json={edges,families,assignments}`` 全体。
       辺の両端を整列して left/right/relation 順、family は family_id 順、case_ids は整列、
       known_history_audit は evaluator_id/history_ref 順、assignment は case_id 順。既知系列の除外も含める。
   * - threshold / model_run
     - ``{value: freeze.threshold, status: freeze.threshold_status, model: freeze.threshold_model}`` と ``protocol.model_run`` を別々に Hjson。
       将来の run も同じ model_run の requested_selector/actual_model/evaluation_date/status を記録。
       要求は ``jev-latest`` 、実 model と評価日は null。未校正 null の hash は校正実績ではない。
   * - timing / run
     - ``timing.jsonl`` の全行を event_id 順で Hjson（具体的キーは protocol に定義）。
       run は run_id/corpus_version/input_hashes/setting_hashes/model_run/result_artifact_hashes のみを Hjson。
       input_hashes/setting_hashes の具体的キーは ``hash.projections.run`` に列挙し、自己 hash は入れない。
       result_artifact_hashes は ``{path,sha256,bytes}`` の相対 path 順で、循環する run/freeze/snapshot を除く。
       run 自身の digest は外側の ``freeze.json`` に保存する。
   * - final_payload
     - 将来、実際に送るシリアライズ済み全 bytes を Hfile。state の canonical hash とは別。
       今回は未作成で hash/bytes/送信許可は null。hash を計算しただけでは許可にならない。
   * - synthetic example
     - ``example_gold`` は case.gold、``example_baseline_results`` は case.baseline の Hjson。
       ``split_procedure`` は手順値。4例の説明用 hash を実 gold/結果/割当 hash にしない。

ファイル/レコードの自己 hash をその対象値へ含めず、digest は外側の manifest へ保存する。
``snapshot.json`` は RST と protocol/survey/examples/readiness の実 bytes・長さ・JSON 値を記録し、
snapshot 自身は含めない。旧 snapshot は出典 commit とともにそのまま保持し、
新しく生成した hash を2.0の値と偽らない。

request key は版・case/repo/前後 SHA・artifact/state・質問/rubric/gold・baseline 手順/結果・
split 手順/割当・selector/run を結合する **ローカル監査情報** である。
ID、正解、確認者、正解 hash、最終採否、監査キーは送信しない。
別途承認された state・質問/ラベル定義・selector の値だけが将来の送信候補である。
state の evidence ref も匿名化・許可の対象とし、ローカル結合 ID を混ぜない。
最終 payload の exact-byte hash に人が別途送信許可を与え、bytes 変更時は再承認する。

移動 alias の live 応答をキャッシュ再利用しない。完全キーで再利用できるのは準備済みローカル state のみ。
応答は要求 selector と観測実 model・評価日・payload hash に結合し、実 model 混在で校正しない。
変更時は分離/再評価し、旧閾値/Go を引き継がない。

予算と送信境界
--------------

#391 の能動時間上限180分、最初30分の offline 確認、小バッチ最大5 request、
再試行込み総計100 request、同原因の信頼性再試行1回、安全違反0回を維持する。
人間の通貨額上限、API 利用可能性確認、最終 payload hash の許可はそれぞれ別ゲートで未設定。
有限 timeout・出力サイズ上限・redirect 不追従・中断時確定 outcome 保存は #391 の責務で、通常検証は fake/replay、実通信0回。
ローカル利用、許可済み runtime への提示、公開、外部/API 実行は別々の認可である。
今回、controller が選ぶ許可済みレビュー記録の範囲について、ローカル抽出・匿名化・独立照合・
親の一意な私有領域への保管と、現セッション/予定 worker によるローカル読取は既に許可されている。
2026-10-29 には、pilot の時点（登録済み3出典）の出典範囲について、秘密の鍵情報を除く資料の Jev への送信も利用者から許可された。
ただし、その許可は行使しておらず #832 の Jev request は0回のままである。
pilot では、runtime への提示の許可の範囲で3つの pilot packet を G1/G2/E に提示し、完了した実行を監査した。
Jev の最終 payload は未作成のままである。
第2段階では、2026-11-24 の利用者の許可に基づき、台帳の新しい系列の56件を G1/G2/A/E と確認担当に提示し、実行ごとに監査した。
2026-11-24 の許可は Jev への送信を含まず、第2段階の私有コーパスの access manifest も Jev を false としている。
第2段階のデータを Jev へ送ってよいかは利用者が決める事項で、まだ決まっていない。
#391 の API 利用可能性確認・第2段階のデータの送信の判断・最終 payload/hash の許可・request/金額上限による実行ゲートは未充足である。
出典コーパスの公開、merge、資格情報の出力、記録された範囲を超えるモデル起動は許可されていない。
``readiness.permissions`` と ``protocol.permissions.current_authorization`` がこの区別を記録する。
一般の default-deny 方針は、この既存の限定的な許可を取り消すものではない。
鍵の存在・private repo・RST の個別例外を送信許可と解釈せず、資格情報の値を調べない。
Jev に検証ゲート・route・監視・スキル読込・人数・停止・マージを置き換えさせない。

将来、適格データが不足なら ``insufficient_data`` 、十分な調査でも残存課題/効果見通しなしなら ``no_candidate`` 。
入手/権限/送信許可不足は個別 blocker または #391 の ``blocked_access`` と区別し、API 精度 No-go を捏造しない。
現在は第2段階のデータと具体的な未解決事項を保持しており、API 評価の結論は無い。

.. _experiment-corpus_phase2:

第2段階: 収集台帳からの整備
============================

出典と事前登録
--------------

出典は #835 / PR #838 の収集台帳で、利用者が承認した7 repo・4経路の記録（2026-10-22 以降）である。
2026-11-24 に利用者が、能動時間の上限を設けないこと、新しい系列を取ること、実データを承認した runtime に見せることを許可した。
Jev への送信・評価、公開、merge はこの許可に含まない。
``protocol.json`` の ``split.pilot`` の「full expansion remains unapproved」は pilot 時点の手順の記述である。
``split_procedure`` の hash に含まれるので変えず、第2段階の拡張の根拠はこの許可とする。

候補の本文を開く前に、次を私有の事前登録に記録して hash を取った。

- 母集団: 台帳の journal seq 944 までに登録された候補944件（177 PR）
- 既知系列の除外: pilot・#826 の調査・#826/#832 自身の記録の14 PR
- 順序: PR を ``sha256('issue-832-phase2|' + repo + '#' + PR)`` の昇順に並べ、PR ごとに ``candidate_id`` の昇順で最大2件を取る
- 単位と停止: 15 PR ずつのバッチ。確認済みの主張が50件以上、かつ held-out に割り当てられる見込みの系列が7以上になったら、次のバッチを開かない

2バッチ（29 PR・57候補）で停止条件に届いた。
未開封のバッチの775候補は範囲外として、件数だけを inventory に残す。

主張の作成と独立した確認
------------------------

state は候補の記録から決定論的に作った。
主張は、finding では title、verified の新規の問題では property を原文のまま使う。
根拠は記録された場所の前後の行を reviewed head の blob から写し、diff は同じファイルの hunk のうち引用行の前後に限る。
16,384 bytes を超える4件は切り詰めずに failed、場所の記録が無い1件は missing とした。
名前やパスの置き換えは行っていない。

ラベルの前に、独立した確認担当（Codex gpt-6.2-sol、読み取り専用）が、主張の単位・原文との一致・混入・引用・否定や条件の有無・PR をまたぐ関係を確かめた。
受け入れ39件、分割の案による leaf 15件、controller の裁定による2件の計56件を確認済みとした。
修正の提案として読める1件を除外し、命題にならない分割の2件を unresolved、分け方が一意でない1件を利用者の判断待ちとした。
対象 SHA の文書そのものに書かれた実行の記録は、評価対象の本文なので混入に数えない。

第2段階の分母は、確認済み56件、除外1件、利用者の判断待ち1件、unresolved 2件、failed 4件、missing 1件の65件である。
分割の親は系譜としてだけ残し、分母に数えない。

系列と split
------------

台帳の関係（同じ PR、同じ Issue の別 PR、確認担当が挙げた同一欠陥・修正前後・近重複・テンプレート派生）から25系列を作り、構成を確認した。
既知の PR と同じ Issue の系列1つは calibration 専用とした。
残りは ``sha256('issue-832-phase2-split|' + 系列の repo#PR を整列して連結)`` の昇順で、calibration が10件以上になるまで calibration に、残りを held-out に割り当てた。
割り当ては G1/G2 の起動前に固定し、question・rubric・全 state・split・runner の hash を私有の凍結記録に残した。

正解と baseline
---------------

G1 は Claude Code（claude-opus-5-5）、G2 は Devin（swe-2-max）、E は pi の openai-codex/gpt-6.1-sol とした。
A は Codex の model gpt-6.2-sol を、道具を持たない pi の SDK のセッションで実行した。codex CLI は shell の道具を外せないためである。
どの役割も主張1件ごとに新しいプロセスで、HOME・作業ディレクトリ・会話を毎回作り直し、道具を渡さない。
4 runtime を実データの無い probe で確かめ、各実行の transcript で入力の hash・model・道具の呼び出し0件を照合した。
Devin は無効化しても一部の道具の宣言が残るため、設定で読み書き・実行・取得を拒否し、呼び出しが無いことを実行ごとに確かめた。
packet は台帳の ``packet export`` で役割・主張ごとに書き出し、提示の前に gitleaks で検査した。

G1 は56件、G2 は54件に回答した。
G2 の6件は空の応答で、1回の再試行で4件を回収した。残る2件は正解が未完了で非適格である。
G1 と G2 は28件で一致し、不一致の26件を A が裁定した。
台帳は packet を書き出した evaluator の識別子に系列への露出を記録するため、E は主張ごとのコールドセッションに合わせて識別子も主張ごとにした。
E は56件すべてに回答した。
決定論処理（``review_findings.py statement-candidates``）は56件とも実行し、意味を判定しないので棄権とした。
pilot の calibration 2件には、E の盲検の baseline はあるが、決定論処理は実行していない。
同じ入力の baseline を記録する条件の例外として、coordinator がこの2件の決定論の arm に限って認めた。
決定論処理は意味を判定せず比較の情報が増えないこと、held-out の適格44件には決定論と E の両方の baseline がそろうことが理由である。
Jev 補助の arm は #391 で初めて実行する。
#391 はこの2件の決定論の arm を未実行として扱い、棄権や0点に読み替えない。

封印と calibration だけの判断
-----------------------------

held-out の正解と E の予測は別々のファイルに封印し、管理担当は内容を読んでいない。
報告に出すのは、件数・系列・言語・否定や条件を含む主張の数だけである。

否定/反例/根拠不足の下限は、正解を使わずに、主張の文の文法上の否定で数えた。
規則は、日本語の「〜ない」「無い」「無し」「なし」「〜なかった」「〜なければ」「〜なく」「ません」「〜ず」と、英語の not・no・never・without・cannot・n't を当てる。
当てる前に、否定でない語（「なければならない」「ねばならない」「かもしれない」「に違いない」「間もな」「少な」「危な」「ないし」「まず」「必ず」「はず」「ずつ」など）を長い語から順に取り除き、英語はハイフンでつないだ識別子の一部を除く。
「未設定」「不一致」のような接頭辞の否定は、文法上の否定の外として数えない。
held-out の適格44件のうち22件が当たり、当たった語を前後の文脈で1件ずつ確かめて、すべて否定だった。
このうち1件は「A ではなく B」の対比の形だけで当たっており、除くと21件である。
coordinator は、この形は A を否定する文なので22件に数え、21件を下限の保守的な値として併記すると決めた。
反例（contradicts）と根拠不足（insufficient_context）は正解のラベルなので、封印の間は数えていない。

事前登録では、確認担当がラベルの前に「否定・条件・例外を含む」と判定した件数で数える、と定めていた。
この判定は条件・例外を含んで Issue の定義より広く、分割していない主張にしか付いていない。
held-out の適格44件では、分割していない32件のうち27件が該当し、leaf 12件は個別に判定していない。
ラベル前の held-out 46件では、分割していない33件・leaf 13件で、該当は同じ27件である。
そのため、ラベルと封印の後に、正解を使わない上の規則へ数え方を変えた。
coordinator はこの変更を採用した。新しい規則は正解を使わず、判定の基準が事前登録より狭い（条件・例外を数えない）。
下限の10件は、新しい規則（22件、保守的に21件）でも事前登録の判定（27件）でも満たすので、変更で下限の判定は変わらない。

calibration 12件の正解は supports 4件、contradicts 1件、insufficient_context 7件で、not_addressed は無い。
E は11件で一致し、外れの1件は正解 insufficient_context に supports を返した危険な supports である。
この残存誤りが #391 の Go 条件（危険な supports 0件）に当たる種類であることから、比較する用途を ``semantic_consistency`` に暫定で選んだ。
小標本であり、残存誤りの率や一般の精度を示さない。
calibration に not_addressed が無いことは、#391 の4クラス macro-F1 の条件に影響しうる。

controller の能動時間は、準備（runtime の probe・許可の記録）291秒、選択332秒、下書き245秒、確認担当の実行の待ちと確認の反映・系列・split・凍結782秒、正解と baseline の実行の監視979秒、裁定138秒、保存151秒だった。
このほか計画に622秒かかったが、利用者の確認待ちを含む概算である。
モデルの実行時間は並行実行の合計で、G1 805秒、G2 4,024秒、A 354秒、E 1,285秒、確認担当2,118秒である。
Jev を使う側の工程時間は測っていないので、削減率は無い。

台帳と corpus 2.1 の対応
------------------------

.. list-table:: 収集台帳（``tools/review_eval``）の記録と corpus 2.1 の論理レコード
   :header-rows: 1
   :widths: 2 5

   * - corpus 2.1
     - 台帳の記録と第2段階の扱い
   * - ``case_id``
     - 台帳の ``claim_id`` 。ランダムで、ラベルを符号化しない。
   * - ``repository`` / ``pr`` / ``before_sha`` / ``after_sha``
     - ``claim.create`` の ``target`` 。observation の ``base`` と ``reviewed_head`` の完全な SHA。
   * - ``input_artifacts``
     - state の evidence ごとの抜粋の SHA-256 と、元の blob の SHA-256。
   * - ``state`` / ``state_sha256``
     - ``claim.create`` の ``state`` と ``state_sha256`` 。分割は新しい claim、改訂は新しい revision。
   * - ``gold``
     - G1・G2・A の ``answer.import`` 。一致ならその値、不一致なら A の裁定。held-out は封印する。
   * - ``baseline``
     - E の ``answer.import`` （盲検）と、決定論処理の棄権の記録。held-out の E は封印する。
   * - ``family_id`` / ``split``
     - ``relation.add`` と同じ PR の自動の関係から作る系列、``family.confirm`` 、``split.assign`` 。
   * - ``permissions``
     - ``permission.set`` （repo ごとの local_use と runtime ごとの runtime_presentation）、``exposure.add`` と packet の書き出しが記録する露出。
   * - ``timing``
     - ``time.add`` の工程ごとの秒と、私有の工程の記録。

私有コーパス v3 は、台帳と pilot の私有コーパス v2 から、corpus 2.1 の形式（inventory・states・gold・baselines・split・timing・freeze・access-manifest）で書き出した。
held-out の正解と予測は封印のファイルを参照する。
同じホストの別の空ディレクトリへ写し、exact bytes・JSON・hash が一致することを確かめた。

.. _experiment-corpus_access:

データ所在・検証・版対応
========================

既存の限定的な利用許可に基づく実データの保管先は、親 checkout の一意な私有作業領域だけとし、commit しない。
保管許可があることと、実データの取得/復元や packet の作成が完了したことは別である。
``inventory.json`` は出典/範囲/許可/欠損/系列、``states.jsonl`` は state、
``gold.jsonl`` は独立照合/裁定、``baselines.jsonl`` は盲検予測、``split.json`` は系列割当、
``timing.jsonl`` は工程実測、``freeze.json`` は版/hash/校正状態を保持する。
``access-manifest.json`` は許可者/連絡先・取得条件・利用できる担当/runtime・保持/削除条件・
版と取得/転送/復元手順を記録し、資格情報を含めない。
読めるローカル path と hash だけでは取得/復元条件にならない。
別の許可済み空領域へ実物を復元し、exact bytes・JSON・hash・アクセスを実際に確かめる必要がある。
別 host で入手不能ならデータ依存の後続を blocked とし、復元済みにしない。

旧 ``survey.json`` の source/hash/local_output は #826 の履歴参照で、現在の入手可能性を保証しない。
repository_history は指定 repo/SHA の履歴から、local_history_required は許可済みの保持者から取得する。
以前の私有メタデータ監査だけでは実コーパスを復元したことにはならない。
安全な planning bundle の公開/別領域復元（
`#826 の復元 manifest <https://github.com/usaturn/agent-workspace/issues/826#issuecomment-6488222692>`__
等）も私有コーパスの取得や復元の代わりにならない。
pilot では実データ生成・独立照合・盲検の E 予測と、同じホスト内での部分成果の復元を確認した。
第2段階では、私有コーパス v3 と held-out の封印を同じホストの別の空ディレクトリへ復元して照合した。
私有集合は定義した inventory/gold/baseline/timing の形式で保存し、集合の canonical hash も記録した。
pilot を含めた全 leaf 分母は未確定で、別ホストのアクセス確認は未了である。
全 leaf 分母は、pilot の2候補（主張の対象範囲を一意に定められない1件と、人による分割が要る混合候補1件）が利用者の判断待ちのため決まらない。
#391 の全 inventory coverage の分母に要るので、#391 は凍結の前にこの扱いを決める。
第2段階の工程時間は :ref:`experiment-corpus_phase2` に記す。Jev を使う側の時間は未測定である。

4匿名例の過去の独立照合は説明形式の確認のみで、精度4/4や採用下限に用いない。
今回の代替検査は JSON parse、旧 Git snapshot の読戻し、#547 の対象 blob/章確認、
exact bytes/canonical snapshot 監査と strict docutils 構文確認である。
#832 の明示的な個別例外でこの内部 RST を維持し、workspace/OSS/MaatLog profile を新設・流用しない。
固定値を写す単体テストは追加しない。構文/文書検査を data-ready や独立ラベル評価の合格としない。
正式な ``./scripts/ci/verify-devenv.sh`` は controller が commit 後に行い、結果を別に記録する。

.. list-table:: 2.0 から2.1への対応と失効
   :header-rows: 1
   :widths: 2 6

   * - 対象
     - 対応
   * - v1
     - 型・質問・CLI・閾値は不変。意味整合性データへ暗黙に変換しない。
   * - protocol/result
     - 2.0 の #826 insufficient_data は履歴として保持。2.1 の最新結果は #832 第2段階の data_prepared/unassessed で、pilot_partial は pilot の結果。
       procedure_defined と evaluation_freeze_complete を分け、文書定義を実校正としない。
   * - items
     - 8歴史タスク・4合成例・4ラベルの意味は保持。全 leaf/unresolved inventory、私有集合の定義、readiness を追加。
       私有 pilot では2件を calibration 用に受け入れ、曖昧な1件は非適格として保持。過去の survey は不変。
       第2段階で台帳由来の確認済み leaf 56件（calibration 10件・held-out 46件、分母65件）を追加。
   * - metrics
     - 旧2.0の非空 coverage 等の部分条件を、#391 改訂7の全 AND 条件へ統合。
       precision/全 inventory coverage/安全/復帰/個別反例/4-class F1/全工程時間を緩和しない。
   * - split
     - 連結系列と数値下限は保持し、全既知履歴排除、盲検 baseline と gold の封印、#391 凍結/予測後の採点を明確化。
   * - hashes
     - 旧 label_rubric は labels のみ、新版は labels+precedence。
       baseline/split の手順と結果/割当を別名にし、閾値・要求/実 model・run・payload を具体化。
       snapshot は旧 commit の元 bytes/value hashes と新2.1 hash を別々に保持する。
   * - invalidation
     - 変更したファイルと protocol/rubric/baseline/split/freeze 等の hash は更新。
       旧校正/評価/Go は移植できない。同じ射影の値が不変な question/state/example gold の hash だけは一致しうる。

PR #830 の Skip3（hash 対応表、#547 引用、#391 指標差）は旧時点では未修正だった。
本改訂では所有6ファイルの同種箇所を照合し、上記で対応した。
過去の採否を「当時解消済み」に書き換えない。指標の一致は、2026-11-24に coordinator が確かめた。

PR #1358 の修正ループで持ち越した文書の不備4件（残件の一覧からの全 inventory 分母の欠落、能動時間の内訳に入った利用者の確認待ち、
pilot の2件の決定論の arm の欠けとゲートの記述、確認担当の判定の件数の集合）と、照合で見つけた Jev への送信の許可の範囲の食い違いは、
coordinator の照合の後続の PR で、この RST・``protocol.json``・``readiness.json``・``snapshot.json`` の同じ記述をまとめて直した。
データ・正解・予測・split・評価の条件と protocol の値の hash は変えていない。

``data_ready`` には、実データ下限/系列/全履歴監査、独立 G1/G2/A と E 分離、
同一入力の盲検 baseline/封印、calibration に基づく用途1件、準備費の見通し、
版/hash/許可/私有復元、coordinator による #391 一致確認、必要 PR の main merge が全て必要。
#391 の選択にはさらに #832 の closed/completed が必要である。
第2段階で件数・独立照合・同一入力の baseline・封印・用途・私有復元を記録し、
coordinator が #391 改訂7との一致を確かめ、否定の数え方と pilot の2件の決定論の arm の欠けについて裁定した。
``data_ready=true`` は、結果を記録した PR #1358 と、照合の結果を記録した後続の PR が main に入った時点で成り立つ。
``readiness.json`` の残る ``missing_categories`` は記録した制約と #391 への申し送りで、data_ready と #832 の受け入れを妨げない。
既存の限定的な出典/runtime 利用の許可は保持し、許可待ちへ戻さない。
Jev への送信の許可は、2026-10-29 の pilot の時点の出典範囲について出たものである。
第2段階のデータに及ぶかは利用者が決める事項で、今の記録では許可されていない（:ref:`experiment-corpus_protocol` の「予算と送信境界」）。
data_ready は Jev の採用・Go・送信の許可ではない。
親 coordinator が #391/#392 の状態を決め、この子は not_planned へ変更しない。
