.. _screening_send:

=========================================
Jev のふるいの送信の入口（秘密検査付き）
=========================================

``tools/review_triage/screening_send.py`` は、Jev のふるいのケースを既存の秘密検査に通してから、呼び出し側が作った ``SystemOneClient`` に 1 回だけ渡し、結果レコード（ ``screening.rst`` の ``ResultRecord`` ）を 1 件返す。
再生（#1465）と受け取りへの接続（#1466）は、Jev へ送るとき、この入口だけを通す。
公開名とシグネチャは、この文書に書いたものを固定する。変える場合は、変える側が Issue #1467 と親 #1454 にコメントしてから、別の PR で変える。

公開名とシグネチャ
==================

.. code-block:: python

   SCAN_TIMEOUT_S = 60.0

   class RequestHashMismatch(RuntimeError): ...

   def send_case(
       case: Case,
       eligibility: Eligibility,
       client: SystemOneClient,
       *,
       model: str,
       run_id: str,
       prepare: PhaseTime,
       workdir: Path | None = None,
   ) -> ResultRecord

- ``case`` ・ ``eligibility`` : ``screening.rst`` のケースと適格性の判定。判定が ``sendable`` で、判定とケースの ``definition`` が同じときだけ送る
- ``client`` : 呼び出し側が作った client。回数・サイズ・タイムアウトの上限は client のまま効く。回数の上限は client ごとに数えるので、送信のたびに作り直さない
- ``model`` : client を作ったときと同じモデルの ID。違えば client が通信せずに拒否し、 ``not_sent`` （ ``client_refused`` ）になる
- ``run_id`` : 結果レコードの ``run_id``
- ``prepare`` : 準備（ケースの組み立て）の時間。呼び出し側が測って渡す。入口はそのままレコードに入れる
- ``workdir`` : 秘密検査が一時ファイルを置く場所。 ``None`` ならシステムの一時ディレクトリ。検査は、その下に一意のディレクトリを作り、終わると消す

``case.case_id`` は UTF-8 にできる値にする。できない値では、入口は ``not_sent`` （ ``request_invalid`` ）を返すが、そのレコードの保存（ ``append_record`` ）は例外になる。

処理の流れ
==========

#. ケースを深くコピーし、以降はコピーだけを使う
#. 判定が送信可でなければ、何も検査・送信せずに ``not_sent`` を返す
#. ``SystemOneRequest`` を組み立てる。質問 ID は候補 ID、 ``question_set_version`` は ``<候補 ID>@<候補の版>`` 、 ``finding_ids`` は ``(case_id,)``
#. 秘密検査（ ``tools.review_eval.scanner.scan`` 。既定の規則の gitleaks。コマンドは差し替えられない。期限は ``SCAN_TIMEOUT_S`` 秒）を、次の 2 つに 1 回でかける

   - 実際に送るリクエスト本文のバイト列（client と同じ符号化）
   - 本文の中の文字列の値（state の各値、質問の文面と基準、モデル）を、JSON のエスケープを外して改行でつないだもの。二重引用符で囲んだ代入の形の秘密は、JSON の直列化で ``\"`` に変わると本文のバイト列では検出されないため

#. 検出したか、検査できなければ、送らずに ``not_sent`` を返す
#. 同じリクエストを変えずに client へ渡す
#. 検査したバイト列の SHA-256 と、client が返す ``request_sha256`` を照合する。食い違えば ``RequestHashMismatch`` を送出する（結果レコードは返らない）。呼び出し側は以降の送信を止める

結果の読み方
============

.. list-table::
   :header-rows: 1

   * - 処理状態
     - ``reason.code``
     - 起きる条件
   * - ``sent``
     - —
     - 応答を受け取り、質問の noul の答えがある。 ``answer`` に ``noul`` ・ ``model`` ・ ``usage``
   * - ``not_sent``
     - ``not_sendable``
     - 判定が ``sendable`` でないか、別の定義の判定
   * - ``not_sent``
     - ``request_invalid``
     - リクエストを組み立てられない（UTF-8 にできない文字を含む場合も入る）
   * - ``not_sent``
     - ``scan_failed``
     - 秘密検査を実行できなかった（未導入・失敗・期限切れ）。 ``detail`` に scanner の失敗の区分
   * - ``not_sent``
     - ``secret_detected``
     - 秘密を検出した
   * - ``not_sent``
     - ``client_refused``
     - client が通信せずに拒否した（キーなし・サイズの超過・回数の上限・モデルの不一致など）。 ``detail`` に client のエラー種別
   * - ``response_unknown``
     - ``no_response``
     - 送ったが応答を受け取れなかった（client のエラー種別が ``timeout`` ・ ``connection`` ・ ``tls`` ）
   * - ``failed``
     - ``client_error``
     - 応答を受け取ったが、client が失敗にした（HTTP の状態・応答の形の誤りなど）。 ``detail`` にエラー種別と HTTP の状態
   * - ``failed``
     - ``answer_unusable``
     - 応答に質問の noul の答えが無い

``reason.detail`` には、API キー・秘密の値・検出した箇所・state と質問の本文を書かない。

- ``request_sha256`` : リクエストを組み立てた後のレコードでは、送信本文の SHA-256（照合の後は client の値と同じ）。 ``not_sendable`` ・ ``request_invalid`` では ``null``
- ``timings.prepare`` : 引数の ``prepare`` のまま
- ``timings.check`` : 秘密検査を実行したときはその時間（ ``ms`` ）。実行しなかったら ``missing_reason`` が ``not checked``
- ``timings.transport`` : 通信したときは client の結果の ``elapsed_ms`` 。通信しなかったら ``missing_reason`` が ``not sent`` 。0 では埋めない

対象にしないもの
================

現行の scanner が生のテキストでも検出しない形の秘密、登録先ごとの ``.gitleaks.toml`` の許可リスト（既定の規則で検査する）、送信の前の符号化のずれの検出（送信の後の照合で検出する）、送信した後の Jev 側での扱い、厳密な 1 回だけの送信、この入口を通さずに client を直接呼ぶコードの検出。

以上
