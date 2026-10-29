.. _experiment-corpus:

============================================================
実作業コーパスの調査結果とオフライン評価仕様
============================================================

.. _experiment-corpus_result:

結論と適用範囲
==============

2026-10-29、workspace の8タスクを限定的に調査した。
結論は **insufficient_data** であり、Jev の評価・導入は行っていない。
第一仮説の ``semantic_consistency`` （主張と提示根拠の意味上の整合性）だけを
将来の比較候補として残す。採用した用途は無い。
API 未実施を精度上の No-go と呼ばず、データ不足を ``no_candidate`` とも混同しない。

基準となる実装は ``usaturn/agent-workspace`` の
``5af5e3f10fc667c0c298a8616d957e71d765fb47`` である。
既存 v1 の質問・型・CLI・閾値は変更しない。
``interfaces.rst`` は旧 v1 の仕様であり、この文書の新しい意味ラベルへの変換規則ではない。
評価処理の実装は #391、接続は #392 の担当である。
この成果だけで後続を実行可能、評価済み、Go と扱わない。

新たに独立照合した **実作業の評価レコードは0件** である。
calibration 10件、held-out 30件・独立5系列、held-out の否定・反例・根拠不足10件と
日本語10件という下限を、いずれも満たしていない。
既存の候補行、過去の最終採否、同じ修正の再レビューを正解付きレコードへ数え直していない。
匿名例4件は説明用で、独立担当と照合しても評価件数には入れない。

.. _experiment-corpus_survey:

実作業8タスクの棚卸し
=====================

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
     - ``review-verify/evals/validation.md`` 6〜8章、最終 HEAD ``ea2eafe5`` 、merge ``ad27f5a3``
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
表の時間は過去の記録の再読で、今回の性能実測ではない。
並行処理や部分工程の値を加算せず、Jev による削減量とも扱わない。
#779/#810 の現行テスト採用基準も読み、固定値を写すテストは追加しない。

現行ツールによる確認
--------------------

同じ基準実装の ``statement-candidates`` を8 PR の base から最終 HEAD まで再実行した。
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

.. list-table:: 現状で言えること
   :header-rows: 1
   :widths: 2 4 4 4

   * - 用途
     - 発生頻度と baseline の残存誤り
     - 準備・確認を含む期待削減
     - 送信範囲と選択
   * - 意味整合性の第二意見
     - 8タスク中 #547 の記録に過去の意味誤判定がある。
       現行の判定を再生していないため、現在の頻度・残存誤りは不明。
     - 不明。選択・匿名化・正解照合・確認の負担込みで比較する必要がある。
     - 許可された単一主張・差分・対象 SHA の抜粋のみ。唯一の評価仮説として保持し、未採用。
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

.. list-table:: corpus 2.0 のレコード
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
     - ローカル利用と外部送信を別々に記録。質問・ラベル・正解・baseline・分割の hash はローカル監査用。

ラベルは ``supports`` （条件・例外を含め支持）、``contradicts`` （明示的な反例）、
``not_addressed`` （根拠は完結しているが主張を扱わない）、
``insufficient_context`` （必要な根拠が欠ける）の4つ。
明示反例、完全な支持、必要情報不足、完結した無関係の順に区別する。
複数主張は人が先に分割し、実行結果・省略箇所を推測しない。
これらは意味関係の助言であって、verified・採否・再現証拠ではない。

.. _experiment-corpus_protocol:

凍結する比較手順
================

#. 記録を手動で最小化・匿名化する。否定や条件を保ち、秘密・他 project 情報・モデル本文を除く。
   変換不能、旧形式、許可なし、取得不能、重複は理由付きで inventory に残す。
#. 対象 SHA の根拠を別担当が独立に照合する。回答・最終採否を見せず、不一致は第三者が同じ SHA で裁定する。
   意味を変える匿名化後はラベルと hash を作り直す。
#. 系列の連結成分を作ってから split を割り当てる。
   既知の答えやメモリ汚染がある系列は calibration 専用または対象外とし、held-out へ混ぜない。
   下限未達なら ``insufficient_data`` のまま止め、水増ししない。
#. 同じ入力・評価単位で、決定論列挙、現行の判定、同じ判定担当への Jev 補助を比較する。
   決定論処理は意味ラベルを推測せず abstention とする。
   共通の適格 subset の精度と、全 inventory に対する coverage を別々に出す。
#. calibration だけで、危険な supports が0かつ現行判定以上の macro-F1 を満たす範囲で
   coverage 最大の confidence 閾値を選ぶ。同点なら保留が多い閾値。
   confidence 欠損は保留。有効な非空の閾値が無ければ No-go。
#. 質問・ラベル定義・baseline・入力・split・閾値の hash を凍結してから held-out を開く。
   現在の閾値は null / not_calibrated であり、手順の凍結を実際の校正完了と混同しない。
#. held-out は危険な supports が0、同じ適格入力の現行判定以上の macro-F1、
   準備・匿名化・正解確認・照合・fallback を含む operator time の20%以上削減を全て求める。
   保留しか無い結果は Go にしない。系列別の件数と不確かさを併記し、この小標本で一般精度を保証しない。

state は直列化後の UTF-8 16,384 bytes、質問2,048 bytes、送信 payload 全体65,536 bytesを上限とする。
これはローカルの保守的な制限であり、提供元 API の上限を主張した値ではない。
超過は明示的な入力不備として記録し、黙って切り詰めない。
比較中に追加の根拠が必要になった場合も記録し、同じ入力を使った比較から分ける。

hash とキャッシュ
------------------

ファイル hash は末尾改行を含む exact bytes の SHA-256。
JSON 値の hash は ``ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False``
による UTF-8、末尾改行なしで作る。state の文字列自体は正規化しない。
``snapshot.json`` が同梱3 JSONの hash と bytes を保持する。

ローカル request key は版・case・repo・前後 SHA・artifact/state・質問/ラベル/正解・
baseline/split・model selector・run ID の hash から構成する。
このキーや正解 hash は **送信しない監査情報** である。
送信するのは承認済み state、質問/ラベル定義、model selector のみで、
case ID、確認者、正解、最終採否やその hash を含めない。
最終送信 bytes 全体の hash を別に許可対象とし、変更があれば再承認する。

呼出し指定は ``jev-latest`` のまま、実応答 model・評価日・payload hash を記録する。
移動する alias の live 応答をキャッシュから再利用しない。
ローカルで準備した state だけを完全なキーで再利用し、応答artifactは実 model と結合して保存する。
model・質問・データ・rubric が変われば旧閾値と Go を失効させ、新しい版と未使用 held-out が必要になる。

予算と送信境界
--------------

#391 の能動時間上限は180分、最初30分で offline の端から端まで1件を確認する。
将来 live が別途認可されても、小バッチ最大5 request、総計100 request に再試行を含める。
同原因の信頼性失敗は再試行1回、安全違反は0回。
人間が指定した通貨額の上限と最終 payload hash の送信許可が必要で、現在はどちらも未設定。
鍵の存在・private repo・ローカル利用許可を送信許可にしない。
鍵の実値を調べず、通常検証は offline のままにする。

アクセス/送信許可が無く live 比較できない場合は ``blocked_access`` 、
下限を満たすデータが無い現在は ``insufficient_data`` とする。
Jev に固定語彙診断・監視・repository route・スキル読込・検証ゲートを置き換えさせない。

.. _experiment-corpus_access:

データ所在・検証・版対応
========================

元記録と今回の候補出力は親 checkout の
``tmp/agents/issue-826-corpus.a8ghn4yv/`` に置き、commit しない。
候補出力の完全な所在と hash は ``survey.json`` の ``baseline`` に記す。
出典の ``repository_history`` は指定 git SHA から、``local_history_required`` は
そのホストの許可された履歴から取得する。
後者が別 host で取得できなければ、そのデータに依存する後続は blocked とする。
hash やパスだけをデータの復元手段にしない。

安全な Spec/Plan/handoff 対は
`#826 の復元manifest <https://github.com/usaturn/agent-workspace/issues/826#issuecomment-6488222692>`__
に公開し、remote だけから別ディレクトリへ復元して全 hash・bytes と JSON を照合した。
この公開bundleに私有コーパスや生ログは含めていない。

匿名例は正解を含まない別packetで独立担当が判定し、4ラベルの一致を確認した。
これは説明用の形の照合であり、4/4をモデル精度や採用下限に用いない。
単体テストは文面・値の写しになるため追加せず、出典/SHA・split/hash の一時監査、
JSON parse、独立照合、正式な ``./scripts/ci/verify-devenv.sh`` で確認する。
正式検証の結果は PR に記録し、この文書だけで成功済みとは主張しない。

.. list-table:: 版の関係
   :header-rows: 1
   :widths: 1 5

   * - 版
     - 意味
   * - v1
     - 既存の指摘分類 PoC。型・質問・閾値を保持し、今回のデータへ暗黙に変換しない。
   * - corpus 2.0
     - 新しい意味整合性仮説の仕様・調査manifest・説明用匿名例。
       未評価/データ不足。フィールド・ラベル変更時は版と対応表、影響する hash を更新する。

次の判断は、追加データを用意するか、この調査結果を受けて導入を見送るかである。
親coordinatorが #391/#392 の状態を決める。この子から自動的に not_planned に変更しない。
