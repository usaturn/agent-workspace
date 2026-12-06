.. _screening_report:

==========================================
Jev のふるいの再集計（screening_report）
==========================================

``screening_replay`` （ ``screening-replay.rst`` ）の出力ディレクトリだけを読み、分割ごとに件数の内訳と、
分子・分母を明示した取りこぼし率・削減率を出す。通信せず、API キーも不要。同じ入力からは同じ JSON が出る。
合格基準との照合（Go・No-go の判定）は行わない。

起動の方法
==========

ワークスペースの worktree のルートで実行する。

.. code-block:: bash

   uv run --project tools/devenv --locked python -m tools.review_triage.screening_report --output-dir OUT
   uv run --project tools/devenv --locked python -m tools.review_triage.screening_report --output-dir OUT --table

既定は JSON を標準出力に出す。 ``--table`` は同じ集計を人が読む表で出す。ファイルに残すときはリダイレクトする。
閾値を引数・環境変数で指定する入口は無い。

読むファイル
============

必須（無ければ終了コード 2）: ``split.json`` ・ ``cases.jsonl`` ・ ``truths.jsonl`` ・ ``unconverted.jsonl`` ・
``prepare.json`` ・ ``eligibility-prepare.json`` 。

任意: ``eligibility-calibration.json`` ・ ``eligibility-held_out.json`` ・ ``eligibility-freeze.json`` ・
``freeze.json`` ・ ``results-calibration.jsonl`` ・ ``results-held_out.jsonl`` 。無い場合の扱いは下の表を参照。

閾値
====

閾値は ``freeze.json`` の ``definition_content.threshold`` だけから取る。分割のすべての結果レコードで、
候補 ID が凍結した定義と一致し、 ``case_sha256`` が「保存ケースの質問を凍結した定義の質問に置き換えて計算した値」と
一致するときだけ、その分割に閾値を適用する。候補の版と定義全体のハッシュは結果レコードとの照合には使わないので、
calibration の後に閾値を直して凍結しても、同じ質問・ケースへの回答なら集計できる。
再生済みで閾値を適用できない分割では、判定に成功した数は 0 とし、送信済みのケースも判定に成功しなかった内訳に含める。率は未評価とし、 ``threshold_unavailable_reason`` に理由を出す。
省く・読むの予測は ``screening.predict_skip`` で決める。

JSON のキー（ ``screening-report/v1`` ）
=========================================

最上位:

.. list-table::
   :header-rows: 1

   * - キー
     - 意味
   * - ``format``
     - ``"screening-report/v1"``
   * - ``output_dir``
     - 引数で渡した出力ディレクトリのパス（引数のまま）
   * - ``definition``
     - ``prepare.json`` の定義の参照
   * - ``eligibility_prepare`` ・ ``eligibility_freeze``
     - prepare・freeze の段階の適格性の判定（ ``Eligibility`` ）。 ``eligibility-freeze.json`` が無ければ
       ``eligibility_freeze`` は ``null``
   * - ``frozen``
     - 凍結した定義のハッシュ（ ``definition_sha256`` ）と閾値（ ``threshold`` ）。 ``freeze.json`` が無ければ ``null``
   * - ``unconverted``
     - ケースにならなかった記録（評価不能 ``unusable`` ・入力不足 ``insufficient_input`` ）。 ``total`` と
       ``by_reason`` （ ``kind`` ・ ``reason`` ・ ``count`` 、 ``(kind, reason)`` の昇順）。ケースの件数には足さない
   * - ``prepare_time``
     - ``prepare.json`` のレビューディレクトリごとの変換時間の合計（ ``total_ms`` ）とディレクトリ数（ ``review_dirs`` ）
   * - ``splits``
     - ``calibration`` ・ ``held_out`` ごとの集計（下の表）

分割ごと（ ``splits.<分割>`` ）:

.. list-table::
   :header-rows: 1

   * - キー
     - 意味
   * - ``replayed``
     - ``results-<分割>.jsonl`` があるか。無ければ結果に依存する件数・閾値・時間、両方の率の分子、
       取りこぼし率の分母は ``null`` 。削減率の分母は ``cases`` を出すが、どちらの率も未評価
   * - ``eligibility``
     - ``eligibility-<分割>.json`` の判定。ファイルが無ければ ``null``
   * - ``cases``
     - 入力の総数（その分割のケースの数）
   * - ``source_groups``
     - その分割のリポジトリ名（大文字・小文字を区別しない）と PR 番号の組の数
   * - ``sent``
     - 処理状態が送信済み（ ``sent`` ）の件数
   * - ``not_judged``
     - 判定に成功しなかった数（ ``total`` ）と内訳（ ``by_reason`` 。 ``state`` ・ ``code`` ・ ``count`` を
       ``(state, code)`` の昇順で列挙）。送信済みでないレコードは保存された処理状態と理由で数える。
       閾値を適用できなかった送信済みのレコードは ``state: sent`` ・ ``code: threshold_unavailable`` で数える。
       再生済みなら ``cases = judged + not_judged.total``
   * - ``judged``
     - 判定に成功した数。再生済みなら、閾値を適用できるときは ``sent`` と同じで、適用できないときは 0
   * - ``threshold`` ・ ``threshold_unavailable_reason``
     - 適用した閾値と、適用できなかった理由。適用できたときは理由が、できなかったときは閾値が ``null``
   * - ``predicted_skip`` ・ ``predicted_read``
     - 判定に成功したもののうち、省く・読むと予測した数（ ``judged = predicted_skip + predicted_read`` ）。
       再生済みで閾値を適用できないときはどちらも 0
   * - ``skip_truth``
     - 省くと予測したものの正解別の数（ ``needed`` が取りこぼし、 ``not_needed`` は不要、 ``unknown`` は正解不明）。
       再生済みで閾値を適用できないときはすべて 0
   * - ``miss_rate``
     - 取りこぼし率。分子 = ``skip_truth.needed`` 、分母 = ``skip_truth.needed + skip_truth.not_needed`` 。
       未再生、閾値を適用できない、分母が 0 のときは未評価。再生済みで閾値を適用できないときも分子と分母は 0 を出す
   * - ``reduction_rate``
     - 削減率。分母 = ``cases`` （未再生でも入力の総数を出し、未送信・失敗・応答不明・正解不明・取りこぼしも分母に残す）。
       分子は再生済みなら ``skip_truth.not_needed`` 、未再生なら ``null`` 。未再生、閾値を適用できない、適格性の記録が
       無いか ``sendable`` でない、分母が 0 のいずれかの場合は未評価で、 ``value`` は ``null`` 。評価できる分割では、
       全件が未送信または失敗でも分子は 0 で、率は ``0.0``
   * - ``timings``
     - ``check`` ・ ``transport`` ・ ``prepare`` ごとに、計測できたレコードの数（ ``measured`` ）と合計
       （ ``total_ms`` ）、欠けたレコードの理由別の数（ ``missing`` 。各要素は ``reason`` と ``count`` 、
       ``reason`` の昇順）。欠けた分を 0 として足さない

率（ ``miss_rate`` ・ ``reduction_rate`` ）は ``numerator`` ・ ``denominator`` ・ ``value`` ・
``unevaluated_reason`` を持つ。未評価のときは ``value`` が ``null`` で、 ``unevaluated_reason`` に理由が入る
（0 は入れない）。

終了コード
==========

``0``
   集計を出した（データ待ち・送信不可で 1 件も送っていない出力を含む）
``2``
   使い方の誤り、ファイルが読めない・必須ファイルが無い、 ``split.json`` ・ ``prepare.json`` ・ ``freeze.json`` の
   ``version`` が 1 でない、記録の検証エラー（未知の ``record_version`` を含む）、
   ``cases.jsonl`` ・ ``truths.jsonl`` のケース ID の重複・不一致、結果レコードのケース ID が分割のケースと
   一致しない（欠け・重複・余り）、 ``freeze.json`` の ``definition_content`` から計算したハッシュが
   ``definition.definition_sha256`` と一致しない。集計は出さず、標準エラーに理由を出す
