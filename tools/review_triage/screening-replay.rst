.. _screening_replay:

======================================
Jev のふるいの再生（screening_replay）
======================================

過去の fix_check の記録を出典グループ（リポジトリと PR）で calibration と held-out に分け、held-out は
評価条件を凍結してから Jev に送り、結果を出力ディレクトリに保存する。集計（#1469）は保存した結果だけを読む。

変換は ``screening_fix_check`` （ ``screening-fix-check.rst`` ）、適格性の判定と記録の形式は ``screening``
（ ``screening.rst`` ）、送信は ``screening_send`` （ ``screening-send.rst`` ）を使う。

段階と起動の方法
================

ワークスペースの worktree のルートで実行する。未セットアップなら ``uv sync --project tools/devenv --locked`` で
依存を入れ、以下の各 ``python`` の前に ``uv run --project tools/devenv --no-sync`` を付けて起動できる。

段階は別々に起動する。途中で止まった段階は再開せず、新しい出力ディレクトリでやり直す。

.. code-block:: bash

   python -m tools.review_triage.screening_replay prepare --definition DEF.toml --output-dir OUT \
       --review-dir DIR [--review-dir DIR ...] [--checkout OWNER/REPO=PATH ...]
   python -m tools.review_triage.screening_replay replay --definition DEF.toml --output-dir OUT \
       --split calibration [--send none|recorded|live] [--responses FILE] [--max-calls N]
   # calibration の結果を見て定義の閾値を直す
   python -m tools.review_triage.screening_replay freeze --definition DEF.toml --output-dir OUT
   python -m tools.review_triage.screening_replay replay --definition DEF.toml --output-dir OUT \
       --split held_out --send live

出力ディレクトリは Git に入れない場所（親の main worktree の ``tmp/agents/<topic>.XXXXXX/`` の下など）に置く。

prepare
   レビューディレクトリの ``verified/`` の記録を変換し、分割・ケース・正解・変換できなかった記録・適格性の判定を
   保存する。 ``--output-dir`` は存在してはならない。 ``--checkout`` はリポジトリごとに 1 つ（名前の大文字・小文字は
   区別しない）。Git を読む段階まで進んだ記録に対応する checkout が指定されていない場合は、 ``unconverted.jsonl`` に
   ``insufficient_input`` （ ``no checkout for repository <repo>`` ）として残す。

   分割は ``<リポジトリ名を casefold したもの>#<PR 番号>`` を分割キーにし、
   ``sha256("screening-replay/split/v1\0" + 分割キー)`` の先頭 8 桁の 16 進数が ``2**31`` 未満なら
   ``calibration`` 、それ以外は ``held_out`` にする。同じ PR のケースは同じ分割に入り、渡す順序に依存しない。

replay
   1 つの分割を再生する。保存したケースを、定義と質問だけ現在の定義に置き換えて使う。適格性は、正解が
   分かっているケース（両分割）の件数で判定し直す。

   - 判定が ``sendable`` でなければ、1 件も送らず、その分割の全ケースを ``not_sent`` で保存する
   - held-out で判定が ``sendable`` のときは、 ``--send`` の値にかかわらず ``freeze.json`` が必要。
     凍結の記録がないか、定義と held-out のケースが凍結の記録と一致しなければ、1 件も送らずに終了コード 2 で終える
   - 正解が不明のケースは送らない

   ``--send`` の値:

   ``none`` （既定）
      通信しない。
   ``recorded``
      ``--responses`` の保存済みの応答を使う。環境変数から API キーを読まず、固定の値を client に渡す。
      ``--responses`` はこの方法でだけ指定でき、指定が必須。
   ``live``
      ``TYPESAFE_API_KEY`` で Jev に送る。

   ``recorded`` ・ ``live`` で送る対象の件数が ``--max-calls`` （既定 50）を超えるときは、何も書かずに
   終了コード 2 で終える。 ``live`` で API キーが無いか、 ``recorded`` で ``--responses`` が読めないときも、
   適格性の判定結果にかかわらず同様に終える。この場合は入力を直して同じ出力ディレクトリでやり直せる。

freeze
   現在の定義で適格性を判定し直し、 ``eligibility-freeze.json`` に保存する。 ``sendable`` のときだけ
   ``freeze.json`` も書く。どちらも書き直さない。

保存済みの応答（ ``--send recorded`` ）
=======================================

JSON Lines。1 行が ``{"request_sha256": "<64 桁の 16 進数>", "status": <int>, "body": <JSON の値>}`` 。送信本文の
SHA-256（ ``ResultRecord.request_sha256`` と同じ値）で引き当てる。同じハッシュの行が複数あれば最初の行を使う。
対応する行が無いケースは ``not_sent`` （ ``no_recorded_response`` ）として保存し、実際の送信には切り替えない。
ケース ID だけでは対応付けない。

出力ディレクトリ
================

どのファイルも新規作成だけで、上書きしない。すべて UTF-8。

.. list-table::
   :header-rows: 1

   * - ファイル
     - 書く段階
     - 内容
   * - ``prepare.json``
     - prepare
     - 定義の参照、レビューディレクトリ、checkout、レビューディレクトリごとの変換時間（ミリ秒、 ``prepare_ms`` ）
   * - ``split.json``
     - prepare
     - ``{"version": 1, "method": "sha256-prefix/v1", "groups": {出典グループ: 分割}}``
   * - ``cases.jsonl``
     - prepare
     - 1 行 ``{"split": ..., "case": Case}`` （ ``case_id`` の昇順）
   * - ``truths.jsonl``
     - prepare
     - 1 行 ``{"split": ..., "truth": CaseTruth}`` （ ``case_id`` の昇順）
   * - ``unconverted.jsonl``
     - prepare
     - 変換できなかった記録（ ``Unconverted`` ）
   * - ``eligibility-<段階>.json``
     - 各段階
     - ``Eligibility`` （段階は ``prepare`` ・ ``calibration`` ・ ``held_out`` ・ ``freeze`` ）
   * - ``freeze.json``
     - freeze
     - 定義の参照、定義の全項目（ ``definition_content`` 。閾値・合格基準を含む）、held-out のケースの集合の
       SHA-256（ ``held_out_cases_sha256`` ）と件数（ ``held_out_case_count`` ）
   * - ``results-<分割>.jsonl``
     - replay
     - ``ResultRecord`` をケース 1 件につき 1 行（ ``case_id`` の昇順）

変換時間は ``prepare.json`` にレビューディレクトリ単位で保存する。結果レコードの ``timings.prepare`` には、
時間の代わりにケース単位で計測していない理由（ ``missing_reason`` ）を入れる。

凍結では、定義の ``definition_sha256`` と held-out のケースの集合の SHA-256 を記録する。集合のハッシュは、
正解の有無によらず held-out の全ケースを現在の定義で組み立て直し、 ``[case_id, case_sha256]`` の組を
``case_id`` の昇順に並べ、区切りを ``,`` ・ ``:`` にした JSON（ ``ensure_ascii=False`` ）から求める。

reason.code
===========

この CLI が付ける ``not_sent`` の ``reason.code`` 。 ``send_case`` が付けるコードは ``screening-send.rst`` を参照。

.. list-table::
   :header-rows: 1

   * - コード
     - 付く条件
   * - ``awaiting_data``
     - 適格性の判定がデータ待ち（正解が分かっているケースが足りない）
   * - ``not_sendable``
     - 適格性の判定が送信不可
   * - ``truth_unknown``
     - 判定は ``sendable`` だが、そのケースの正解が不明
   * - ``not_requested``
     - 判定が ``sendable`` で正解が分かっているが、 ``--send none`` を選んだ
   * - ``no_recorded_response``
     - ``--send recorded`` で、送信本文のハッシュに対応する保存済みの応答が無い

終了コード
==========

``0``
   正常（データ待ち・送信不可を含む。判定は標準出力にも出す）
``1``
   ``RequestHashMismatch`` （検査した本文と送った本文が違う）。それまでの結果は残す
``2``
   使い方・入力の誤り、出力の上書き、凍結の食い違い、判定が ``sendable`` の held-out で凍結の記録が無い、
   送信回数の上限の超過、 ``live`` で API キーが無い、 ``verified/`` が無い、ケースの重複。標準エラーに理由を出す
