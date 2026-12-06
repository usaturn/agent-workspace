.. _screening:

=================================================
Jev のふるいの候補定義・適格性の判定・記録形式
=================================================

.. _screening_overview:

概要
====

``tools/review_triage/screening.py`` は、Jev のふるいの候補ごとの定義（TOML）を読み、候補を送ってよいかを判定し、再生と併走が共通に使うケース・正解・結果レコードの型を提供する。
通信はしない。 ``TYPESAFE_API_KEY`` が無くても、すべての処理が動く。
公開名とシグネチャは、この文書に書いたものを固定する。変える場合は、変える側が Issue #1464 と親 #1454 にコメントしてから、別の PR で変える。

兄弟の文書（後続の Issue が作る。ここでは参照を張らない）:
``screening-send.rst`` ・ ``screening-fix-check.rst`` ・ ``screening-replay.rst`` ・ ``screening-report.rst`` ・ ``screening-records.rst`` ・ ``screening-shadow.rst``

.. _screening_definition:

候補定義
========

候補定義は TOML で書き、 ``load_definition(path: Path) -> CandidateDefinition`` で読む。
形の誤り（項目の欠落・知らない版・数値欄の真偽値や文字列）は ``pydantic.ValidationError`` 、TOML の構文の誤りは ``tomllib.TOMLDecodeError`` になる。

.. list-table::
   :header-rows: 1

   * - キー
     - 意味
   * - ``format_version``
     - 定義ファイルの形式の版。今は ``1`` だけを読む（ ``DEFINITION_FORMAT_VERSION`` ）
   * - ``candidate_id``
     - 候補 ID（英小文字で始まり、英小文字・数字・ ``_`` で 64 文字まで）
   * - ``candidate_version``
     - 候補の版。質問・閾値・合格基準を変えたら上げる
   * - ``question``
     - ``NoulQuestion`` （ ``models.py`` ）にそのまま渡す質問。「はい」が「読む必要がある」を表すように書く
   * - ``skipped_work``
     - Jev の答えで省く LLM の作業
   * - ``truth_source``
     - 正解の出どころ。 ``existing_records`` （既存の記録から機械的に取れる）・ ``manual`` （人が付ける）・ ``undecided`` （未定）
   * - ``required.calibration`` ・ ``required.held_out``
     - 分割ごとに必要な正例（ ``positive`` 。正解が「必要」）と負例（ ``negative`` 。正解が「不要」）の件数。両方の分割が必須。「不明」はどちらにも数えない
   * - ``threshold``
     - noul の値と比べる閾値（0〜1）。必須
   * - ``evaluation`` ・ ``acceptance``
     - 評価方法と合格基準（自由記述）。ハッシュに含めるだけで、結果とは照合しない

例 ::

    format_version = 1
    candidate_id = "fix_check_doc"
    candidate_version = 1
    skipped_work = "修正の確認で、文書だけの差分を LLM が読む作業"
    truth_source = "existing_records"
    threshold = 0.2
    evaluation = "held-out の正例・負例で、省いた件数と見逃しを数える"
    acceptance = """
    held-out で見逃し 0 件、省いた割合 30% 以上
    """

    [question]
    instructions = """
    この差分を読む必要がありますか。「はい」は読む必要があることを表します。
    """

    [required.calibration]
    positive = 20
    negative = 20

    [required.held_out]
    positive = 30
    negative = 30

``definition_sha256(definition: CandidateDefinition) -> str`` は、検証を通った定義の全項目をキーの順を固定した JSON にして SHA-256 を返す。
合格基準・閾値・質問・必要な件数のどれを変えても値が変わり、コメント・空白・キーの順序だけの変更では変わらない。
孤立サロゲートを含む値も、UTF-8 の ``surrogatepass`` でバイト列にして計算する。
``definition_ref(definition: CandidateDefinition) -> DefinitionRef`` は、候補 ID・候補の版・定義のハッシュの組を返す。判定・ケース・結果レコードは、この ``DefinitionRef`` で対象の定義を持つ。呼び出し側は ``==`` で照合する。

.. _screening_eligibility:

適格性の判定
============

``judge_eligibility(definition: CandidateDefinition, counts: Mapping[Split, CaseCounts] | None) -> Eligibility`` は、候補全体に 1 つの判定を返す。
``counts`` は既定値の無い引数で、件数を渡さない呼び方は ``None`` を明示して渡す。

#. ``truth_source`` が ``existing_records`` でなければ ``not_sendable`` （ ``reasons`` は ``truth_not_mechanical`` ）。件数は見ず、 ``counts_checked`` は偽
#. ``counts`` が ``None`` なら ``sendable`` 、 ``counts_checked`` は偽（分割を持たない併走の呼び方）
#. 分割ごと・正例／負例ごとに、渡した件数が必要な件数より少ないものを ``Shortfall`` （ ``split`` ・ ``polarity`` ・ ``required`` ・ ``given`` ）にする。1 件でもあれば ``awaiting_data`` 、無ければ ``sendable`` 。 ``counts_checked`` は真。 ``counts`` に無い分割は 0 件とみなす。並びは calibration → held_out、その中で positive → negative

``Eligibility`` は ``version`` ・ ``definition`` ・ ``verdict`` ・ ``counts_checked`` ・ ``shortfalls`` ・ ``reasons`` を持つ。
保存は ``model_dump_json()`` 、読み戻しは ``Eligibility.model_validate_json()`` を使う。読み戻しでは、 ``verdict`` と ``shortfalls`` ・ ``reasons`` ・ ``counts_checked`` の組み合わせも検査する。

.. _screening_prediction:

省略の予測
==========

``predict_skip(threshold: float, noul: float | None) -> Prediction | None`` は、noul の値が閾値より小さければ ``skip`` （省く）、それ以外は ``read`` （読む）を返す。
答えの無いレコード（未送信・失敗・応答不明）には ``None`` を返す。集計と比較記録は、この関数だけで省略を予測する。

.. _screening_cases:

ケースと正解
============

- ``Case`` （送信用の入力）: ``case_id`` ・ ``definition`` （ ``DefinitionRef`` ）・ ``source`` （ ``CaseSource`` : ``repository`` ・ ``pr`` ・ ``sha`` ・ ``source_candidate_id`` ）・ ``source_group`` ・ ``state`` ・ ``question`` 。 ``state`` と ``question`` は、 ``SystemOneRequest`` の ``state`` と ``questions`` の値にそのまま渡せる
- ``CaseTruth`` （評価用の正解）: ``case_id`` ・ ``truth`` （ ``needed`` ・ ``not_needed`` ・ ``unknown`` ）・ ``reason`` 。正解が送信内容に混ざらないよう、 ``Case`` と分ける
- ``case_sha256(case: Case) -> str`` : ケースの state と質問から決まる SHA-256。送る前・送れなかったケースでも計算できる。state の節の順と質問の criteria の順も値に含める（並べ替えない）。孤立サロゲートを含む値も、送信側と同じ UTF-8 の ``surrogatepass`` でバイト列にして計算する。client が返す送信内容のハッシュ（ ``request_sha256`` ）とは別のもの

.. _screening_records:

結果レコード
============

結果レコード（ ``ResultRecord`` ）は、ケース 1 件につき 1 つ書く。ファイルは JSON Lines（1 行 1 レコード、UTF-8）で、 ``append_record(path: Path, record: ResultRecord) -> None`` で追記し、 ``read_records(path: Path) -> list[ResultRecord]`` で読む。
既存ファイルの最後に改行が無ければ、改行を補ってから追記する。
``read_records`` は ``\n`` だけで行を分け、空行を飛ばす。

.. list-table::
   :header-rows: 1

   * - 項目
     - 意味
   * - ``record_version``
     - 記録の版。今は ``1`` だけ（ ``RECORD_VERSION`` ）。知らない版は検証エラー
   * - ``definition``
     - 候補 ID・候補の版・定義のハッシュ（ ``DefinitionRef`` ）
   * - ``run_id``
     - 呼び出し側が渡す run の ID
   * - ``case_id`` ・ ``source`` ・ ``source_group``
     - ケース ID・出典・出典グループ
   * - ``case_sha256``
     - ケースのハッシュ
   * - ``request_sha256``
     - 送信内容のハッシュ（client の ``request_sha256`` ）。リクエストを組み立てなかったら ``null``
   * - ``state``
     - 処理状態（下の表）
   * - ``reason``
     - 理由。 ``code`` （集計が数える短い区分の語。語はレコードを書く側の文書に定める）と ``detail`` （人が読む説明）
   * - ``answer``
     - Jev の答え。 ``noul`` と、取れた範囲で ``model`` ・ ``usage`` （ ``input_tokens`` ・ ``output_tokens`` ）
   * - ``timings``
     - ``prepare`` ・ ``check`` ・ ``transport`` の区分ごとの時間。各区分は ``ms`` か、取れなかった理由 ``missing_reason`` のどちらか一方を持つ

.. list-table::
   :header-rows: 1

   * - 処理状態
     - 意味
   * - ``sent`` （送信済み）
     - 応答を受け取り、答えがある。 ``answer`` が必須
   * - ``not_sent`` （未送信）
     - 通信を始めていない
   * - ``failed`` （失敗）
     - 応答を受け取ったが、答えとして使えない
   * - ``response_unknown`` （応答不明）
     - 送ったが、応答を受け取れなかった

``sent`` 以外のレコードは ``answer`` を持てず、 ``reason`` が必須である。
記録の単位の理由（#1468 の「評価不能」「入力不足」）は、このレコードには入れない。

以上
