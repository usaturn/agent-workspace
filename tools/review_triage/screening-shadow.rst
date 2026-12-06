.. _screening_shadow:

========================
Jev のふるいの事後比較
========================

概要
====

``dispatch.py accept`` が外部の担当から fix_check を初めて受け取ったときに、同じ候補を Jev に聞き、比較記録に残す。
Jev の答えは判定に使わず、 ``accept`` の結果・終了コード・保存物は変えない。受け取り直しでは Jev に聞かない。

有効化
======

司令塔の環境変数 ``JEV_SCREENING_SHADOW_DEFINITION`` に候補定義 TOML の絶対パスを指定する。
未設定、または前後の空白を除いて空なら無効で、 ``dispatch.py`` は ``screening_shadow`` を import しない。
設定ファイルの項目ではなく、runner が起動する担当の環境にも渡さない。

呼び出し方
==========

.. code-block:: python

   def run_shadow(
       *,
       definition_path: Path,
       run_dir: Path,
       candidates_path: Path,
       fix_check_path: Path,
       fix_check_sha256: str,
       client: SystemOneClient | None = None,
       records_dir: Path | None = None,
   ) -> None:
       ...

#. 候補定義を読み、 ``run_dir/dispatch.json`` の ``request.repository`` と ``batch.run_id`` を取る。
#. ``convert_record`` で保存済みの候補と fix_check からケースを作る。候補が 0 件なら何も書かずに終わる。
#. ``judge_eligibility(definition, None)`` で適格性を判定する。この呼び方では件数の条件を確認しない。
#. ``send_case`` にケースを 1 件ずつ渡す。 ``client`` が指定されなければ、 ``TYPESAFE_API_KEY`` がある場合に限り、全ケースで使う client を 1 つ作る。
#. ``predict_skip`` で省略の予測を求め、fix_check への参照と合わせてケースごとに ``write_record`` で保存する。

保存先は ``screening-records.rst`` に記載する比較記録用ディレクトリ（テストでは ``records_dir`` で指定）のみで、レビューや run のディレクトリには書かない。秘密検査にはシステムの一時ディレクトリを使う。
定義や ``dispatch.json`` を読めない、変換できないなど、準備に失敗した場合は標準エラー出力に理由を 1 行出して終わる。
記録の保存に失敗した場合も標準エラー出力に 1 行出し、次のケースへ進む。標準出力には何も書かない。

上限と送らなかったケース
========================

- ``MAX_CASES`` は 20 件。 ``send_case`` に渡した時点で数え、検査で送信を拒否したケースや、送信に失敗したケースも含む。
- ``TIME_LIMIT_S`` は 60 秒。ケースのループを始めてからこの時間を過ぎたら、新たに秘密検査と送信を始めない。処理中のケースは打ち切らない。

時間制限のある処理では、 ``accept`` に加わる時間の最悪値は「準備 + 60 秒 + 1 ケース分（秘密検査の期限 60 秒 + client の ``timeout_s`` 30 秒）」となる。準備（変換での Git 処理）と client の名前解決には期限がなく、記録の保存もこの制限では打ち切らない。

送らなかったケースも比較記録に残す。 ``reason.code`` は次の順で決める。

- ``no_api_key``: API キーがなく、秘密検査も送信も行わなかった。
- ``over_limit``: 件数または時間の上限に達した。
- ``sending_stopped``: 前のケースで ``send_case`` が例外を出したため、送信を止めた。

``send_case`` が例外を出したケース自体は、送信の有無が確定しないため ``failed`` とし、 ``reason.code`` を ``send_error`` にする。詳細には例外の型名だけを残す。

時間の記録
==========

準備の時間は ``run_shadow`` が測り、秘密検査と通信の時間は ``send_case`` が返した値を使う。保存の時間は書き終えるまで分からないので、 ``save_time`` には時間がない理由を残す。
通常の処理時間は、 ``fix_check.path`` が指す ``fix-check.json`` の ``timing`` を参照する。 ``ShadowRecord`` には通常の処理時間の項目がないため、時間を取得できない場合に ``null`` と理由を比較記録へ書くこともできない。

対象にしないもの
================

``self`` の経路、受け取り直しでの聞き直し、件数による適格性の判定、複数の候補定義、集計、永続キューと再試行は対象にしない。
秘密検査・名前解決・変換の Git 処理にも、ケースを開始できる期限までの残り時間は渡さない。
