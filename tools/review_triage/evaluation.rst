.. _evaluation:

============================================================
Jev 補助の意味整合性の評価（#391）の手順と schema
============================================================

``tools/review_triage`` の評価入口の使い方と、入出力の schema・送信の条件・判定の規則を定める。
対象は #832 の corpus 2.1 の実データで、 ``semantic_consistency`` （主張と提示根拠の意味上の関係）の 1 用途だけを、
現行の判定（盲検の E）と Jev（TypeSafe System One）の助言を使う判定で同じ入力に比べることである。
コーパスの整備と用途の選定は ``tools/review_triage/experiment-corpus.rst`` に記す。
この文書は手順と schema の定義であり、評価の実施結果は末尾の「評価の結果」の節に記録する。
2026-11-25 の評価（改訂 ``eval-20261125-1``）の判定は ``insufficient_data`` である。
held-out の正解に ``not_addressed`` が無く 4 クラスの macro-F1 を比べられないためであり、
欠けたクラスが無くても precision・危険な supports・重大反例の見逃し・反例の保持・時間が fail で、
暫定 Go の条件を満たさない。

.. _evaluation_scope:

目的と範囲
==========

#832 が独立ラベル付きの実データ（calibration 12 件・held-out 44 件・19 系列、corpus 2.1）を整え、
比べる用途を ``semantic_consistency`` に暫定で選んだ。
この評価（#391）は、その 1 用途について現行の判定（B）と Jev 補助の判定（J）を同じ条件で測り、
``go`` / ``no_go`` / ``insufficient_data`` （API・送信許可の不足なら ``blocked_access`` ）を、
質問・分割・実 model・閾値・入力 hash と誤判定例に紐付けて保存する。
これにより親 #330 が Jev を採るかを決められ、後続の #392（shadow 運用への接続）が始められるかが決まる。

- B は #391 の中で取り直した同条件の盲検の E だけを Go の比較先にする。
  #832 で封印した E の予測は補助として採点し、Go の判定には使わない。
- J は、閾値を通った助言を現行の判定と同じ runtime・model・道具なしの別のコールドセッションの E に
  state と一緒に渡し、その最終判断を J とする。
  助言が無い・提示できない・J が失敗したケースは現行手順へ復帰し、B の結論を保持した記録を J の結果とする。
  評価が B の値で J を補わない。
- 暫定 Go の全条件（ ``experiment-corpus.rst`` の「暫定 Go の全条件」、 ``protocol.json`` の ``freeze.held_out_gate`` ）を
  緩めずに事前に固定し、その定義で測った結果を残す。
  ``no_go`` と ``insufficient_data`` も、正しく測って説明すれば成果である。
- 範囲にしないもの: 旧「active 指摘の採否・重複を v1 質問で分類する」評価の再開、
  既存レビューの成否・最終採否の変更、Jev の支持を verified・最終採否へ昇格すること、運用への接続（#392）、
  #832 の corpus 文書と fixture の編集、データ・正解・split の作り直し。
- 私有データは親 checkout の私有領域（ ``private/review-eval/`` ）から出さない。
  実装・レビューの担当には合成の fixture だけを渡す。
  通常の pytest・verify の実通信は 0 回で、通信の試験は ``client.Transport`` を実装した fake だけを使う。

.. _evaluation_entry:

入口
====

CLI は ``python -m tools.review_triage.evaluate`` で、サブコマンドは
``prepare`` ・ ``init-ledger`` ・ ``collect`` ・ ``calibrate`` ・ ``freeze`` と、既定の評価（オフライン）である。
純粋な処理（型・hash・出典の照合・state 変換・質問と payload・応答の照合・助言・閾値・指標・判定・時間）は
``tools/review_triage/experiments.py`` が持ち、CLI と入出力・送信は ``tools/review_triage/evaluate.py`` が持つ。
送信は既存の ``tools/review_triage/client.py`` の ``SystemOneClient`` を使う（v1 のファイルは編集しない）。

終了コードは 0 = 完了、1 = 安全違反か上限で停止、2 = 入力の誤り。
キーは ``TYPESAFE_API_KEY`` だけから読み、出力・ログ・例外の文に出さない。
requested model は ``jev-latest`` である。

prepare（送信候補の書き出し）
-----------------------------

適格なケースの最終 payload を書き出す。通信しない ::

    python -m tools.review_triage.evaluate prepare \
        --dataset D --split calibration|held_out --output-dir P

``P`` は新しいディレクトリだけを受け付ける（既にあれば終了コード 2）。
``P/payloads/<request key>.json`` に送る bytes そのままを書き、
``P/index.jsonl`` に ``{"case_id", "split", "request_key", "corpus_state_sha256", "payload_sha256", "bytes"}`` を書く。

init-ledger（request 台帳の作成）
---------------------------------

タスク全体の request の台帳を 1 回だけ作る ::

    python -m tools.review_triage.evaluate init-ledger --path L --task-id T

既にあれば作らず終了コード 2。先頭行に ``{"kind": "ledger", "task_id", "ledger_id": <UUID>, "cap": 1000, "created_at"}`` を書く。
``task_id`` は ``dataset.json`` の ``task_id`` と一致させる。

collect（出典・承認・凍結・台帳を照合して送信）
-----------------------------------------------

::

    python -m tools.review_triage.evaluate collect \
        --dataset D --split calibration|held_out \
        --approved A \
        --source-manifest PATH=SHA256 [--source-manifest ...] \
        --source-file PATH [--source-file ...] \
        --request-ledger L --responses R \
        [--freeze F --freeze-sha256 H] [--max-requests N] [--batch-size K]

- ``--source-manifest`` は #832 の私有コーパスの manifest（sha256sum 形式）と、着手時に控えた期待 Hfile の組。
  繰り返し渡せる。期待値は承認の一覧や束からは取らない。
- ``--source-file`` は manifest からの相対パスで、照合する出典の states の行を明示する（必須・繰り返し可）。
  指定しない行（旧版を含む）は出典に使わない。
- ``--freeze`` と ``--freeze-sha256`` は held_out で必須。公開した凍結の Hfile と記録を照合する。
- ``--max-requests`` はこの起動で送る数をさらに減らすだけ（上限 1000 は引き上げられない）。
- ``--batch-size`` は 1〜5（既定 5）。
- 応答の記録 ``R`` には 1 回の試行ごとに 1 行を追記する。
  既に終わった ``(run_id, request_key)`` は送り直さない（再開できる）。終わったかは応答の確定（R-R）と同じ基準で、
  キーごとの代表の sent の記録（最後に書かれた sent。照合と同じ基準）が確定のときだけ送信済みに数える。
  送信後のアクセスの失敗（auth・no_key・not_allowed）は確定でないので、キー・権限を直した再開で送り直す。
  ok とそれ以外の失敗（timeout など）は確定なので送り直さない。

calibrate（calibration の閾値の選択）
-------------------------------------

2 段に分ける。J の実行は 1 段目と 2 段目の間に司令塔が行う ::

    python -m tools.review_triage.evaluate calibrate \
        --dataset D --responses R --output-dir O --stage candidates
    python -m tools.review_triage.evaluate calibrate \
        --dataset D --responses R --output-dir O --stage select

``--stage candidates`` は新しい出力ディレクトリに ``candidates.json`` ・ ``j-targets.json`` と
助言 artifact（残った最小の候補の暫定閾値）を書く。
``--stage select`` は同じディレクトリの ``j-targets.json`` と束の ``arms.jsonl`` を読み、
``threshold.json`` と ``calibration-report.md`` を書く。
応答が候補の段から変わっていれば選び直させずに止める（終了コード 2）。

freeze（凍結の記録）
--------------------

::

    python -m tools.review_triage.evaluate freeze \
        --dataset D --threshold T --output F

``T`` は ``calibrate --stage select`` の ``threshold.json`` （または threshold と同じ形の JSON）。
束の ``config.json`` の ``threshold`` が ``T`` と違えば終了コード 2。
``F`` は既にあれば終了コード 2。司令塔が ``F`` の SHA-256 を Issue のコメントに投稿してから held-out に進む。

既定の評価（オフライン）
------------------------

::

    python -m tools.review_triage.evaluate \
        --dataset D --responses R --output-dir O \
        [--freeze F --freeze-sha256 H] [--approved A]

応答を照合し、助言 artifact・J の対象の一覧・集計と判定を書く。通信しない。
``O`` は新しい空のディレクトリだけを受け付ける。
``gold.jsonl`` に held-out の正解が無ければ指標は出さず ``decision`` は ``null`` （工程 8 の形）。
``--freeze`` の照合は条件 ``freeze_match`` に、 ``--approved`` は秘密送信の集計に使う。
復帰の自己確認（ ``fallback_self_check`` ）は毎回 fake transport で行う。

.. _evaluation_smoke:

合成の smoke 束
---------------

``tools/review_triage/tests/fixtures/experiments/runtime/smoke/`` に合成の束を置く。
日本語・複数行・否定や条件・反例・根拠不足を含む state（calibration 3・held-out 4）と、
第 2 段階の形（文字列 diff・ ``at`` 付き evidence）と pilot の形（配列 diff・ ``at`` なし evidence）の両方を含む。
``dataset.json`` ・ ``config.json`` ・ ``states.jsonl`` ・ ``gold.jsonl`` ・ ``arms.jsonl`` ・ ``timing.jsonl`` ・
合成の出典 ``source/states.jsonl`` と ``source/MANIFEST.sha256`` ・承認の一覧 ``approved.json`` ・
再生用の ``responses.jsonl`` （ ``client.ClientOutcome`` の形の合成の記録）を持つ。
私有データは写していない。

端から端の確認は次の順で実行する（いずれも通信しない）。
``collect`` は fake の transport が無いと通信するので CLI では実行しない（試験で確かめる） ::

    python -m tools.review_triage.evaluate prepare --dataset smoke --split calibration --output-dir P1
    python -m tools.review_triage.evaluate prepare --dataset smoke --split held_out --output-dir P2
    python -m tools.review_triage.evaluate calibrate --dataset smoke --responses smoke/responses.jsonl \
        --output-dir C --stage candidates
    python -m tools.review_triage.evaluate calibrate --dataset smoke --responses smoke/responses.jsonl \
        --output-dir C --stage select
    python -m tools.review_triage.evaluate freeze --dataset smoke --threshold C/threshold.json --output F
    python -m tools.review_triage.evaluate --dataset smoke --responses smoke/responses.jsonl \
        --output-dir O --freeze F --freeze-sha256 <F の SHA-256> --approved smoke/approved.json

``summary.json`` に ``decision`` と全条件が出る。
smoke 束の held-out は適格 4 件なので、判定は「適格 30 件未満」により ``insufficient_data`` になる。
合成の fixture で精度の合格を主張しない。

.. _evaluation_dataset:

DATASET（評価の入力の束）
=========================

ディレクトリ 1 つ。必須は ``dataset.json`` ・ ``config.json`` ・ ``states.jsonl`` 。
``gold.jsonl`` ・ ``arms.jsonl`` ・ ``timing.jsonl`` は任意で、あるものだけを使う。
すべて UTF-8、JSONL は 1 行 1 object。
重複する ``case_id`` （arm は ``(case_id, arm)`` 、timing は ``event_id`` ）、NaN・Infinity、
必須値の欠け、未知のキーは読み込みで拒否する（pydantic、終了コード 2）。
ラベル無しの入力（運用向け）では ``gold.jsonl`` ・ ``arms.jsonl`` ・ ``timing.jsonl`` を置かず、助言 artifact だけを作る。

dataset.json
------------

.. list-table:: dataset.json の項目
   :header-rows: 1
   :widths: 2 5

   * - 項目
     - 意味
   * - ``schema``
     - ``review-triage-eval-dataset/v1`` 固定。
   * - ``corpus_version``
     - ``2.1`` 固定。
   * - ``run_id`` / ``task_id`` / ``request_ledger_id``
     - この run・評価の作業・タスク全体の request 台帳の識別子。
       ``task_id`` と ``request_ledger_id`` は台帳の先頭行と一致しなければ送らない。
   * - ``use``
     - ``semantic_consistency`` 固定。
   * - ``inventory_denominator`` / ``denominator_basis``
     - 全 inventory の分母（正の整数）と根拠。#391 の実データは 75（第 2 段階 65 + pilot 10）。
   * - ``source_hashes``
     - 出典の名前と SHA-256 の対応。#832 の inventory の Hfile など。

config.json（凍結の対象）
-------------------------

.. list-table:: config.json の項目
   :header-rows: 1
   :widths: 2 5

   * - 項目
     - 意味
   * - ``schema``
     - ``review-triage-eval-config/v1`` 固定。
   * - ``requested_model``
     - ``jev-latest`` 固定。
   * - ``question``
     - ``{"id", "version", "instructions", "criteria": {4 ラベル: 説明}}`` 。
       criteria は 4 ラベルをちょうど覆い、説明は空にできない。
   * - ``threshold``
     - ``{"value": <0..1 | null>, "status": "calibrated" | "not_calibrated" | "no_valid_threshold", "reason": <文字列 | null>, "model": {"requested_selector": "jev-latest", "actual_model": <文字列 | null>}}`` 。
       value は status が calibrated のときだけ持つ。
   * - ``limits``
     - ``{"timeout_s", "max_state_bytes": 16384, "max_question_bytes": 2048, "max_payload_bytes": 65536}`` 。
       timeout_s は 0 より大きく 300 以下（既定 60）。各上限はこれより大きくできない。

states.jsonl
------------

``{"case_id", "split": "calibration" | "held_out", "eligible": bool, "family_id", "repository", "target_sha", "state", "state_sha256"}`` 。

- ``state`` は ``{"claim": str, "diff": str | [{"path", "text"}], "evidence": [{"path", "start_line", "end_line", "text", "at"?}]}`` 。
  ``diff`` は第 2 段階では文字列、pilot（v2）では ``{path, text}`` の配列で、どちらも受け付ける。
  evidence の要素は #832 の形式のまま受け付ける（第 2 段階の要素は ``at`` （対象 SHA）を持ち、pilot の要素は持たない）。
- ``state_sha256`` は corpus の Hjson（読み込んだ JSON の値そのものから計算する）で、読み込み時に照合する。
  pydantic の model を dump して作り直さない（evidence の ``at`` の有無を保つため）。
  state から項目を落として hash を作り直さない。
- ``target_sha`` は 7〜40 文字の 16 進。

gold.jsonl・arms.jsonl・timing.jsonl
------------------------------------

``gold.jsonl`` は ``{"case_id", "label": 4 ラベル, "major_counterexample": bool}`` 。
ラベルは ``supports`` ・ ``contradicts`` ・ ``not_addressed`` ・ ``insufficient_context`` の 4 つ（この順）。

``arms.jsonl`` は ``{"case_id", "arm", "label": 4 ラベル | null, "status", "record_sha256": <Hfile | null>, "advice_sha256": <sha256 | null>, "advice_exposed": bool | null, "fallback_source_sha256": <sha256 | null>}`` 。

.. list-table:: arm と status の意味
   :header-rows: 1
   :widths: 2 5

   * - arm
     - 意味
   * - ``current_judgment``
     - #391 で取り直した B（Go の比較先）。
   * - ``current_judgment_sealed``
     - #832 の封印の E（補助。Go の判定には使わない）。
   * - ``jev_assisted``
     - J の工程の結果。助言を渡して E を実行したケースは ``advice_sha256`` に渡した助言の提示記録の hash、
       ``advice_exposed`` に J の実行の記録で確かめた提示の有無、 ``status`` に ``completed`` か ``failed`` を書く。
   * - ``jev_assisted_fallback``
     - 復帰したケースが同じ state の有効な B の結論を保持した記録。
       ``status: "fallback"`` ・ ``label`` に B の label・ ``fallback_source_sha256`` に保持した B の実行の記録の Hfile を書く。
       助言なしのケースはこの行だけ、提示前・提示後に失敗したケースは ``jev_assisted`` （ ``failed`` ）と両方を書く。
   * - ``deterministic``
     - #832 の決定論の棄権の記録。pilot の calibration 2 件は ``not_run`` （棄権や 0 点に読み替えない）。

``status`` は ``completed`` ・ ``abstained`` ・ ``failed`` ・ ``not_run`` ・ ``fallback`` のどれか。
J の工程は適格ケースごとに ``jev_assisted`` か ``jev_assisted_fallback`` の行を少なくとも 1 つ書く。
最終判断に必要な行が無い・ ``not_run`` のケースは測定未完了として扱う（下記の測定の完全性の R-J）。

``timing.jsonl`` は ``{"event_id", "case_id" | null, "arm": "B" | "J" | "shared", "stage", "start", "end", "active_seconds", "concurrency_group" | null, "allocation" | null, "missing_reason" | null}`` 。
``stage`` は ``shared_prepare`` ・ ``jev`` ・ ``judge`` ・ ``fallback`` ・ ``recheck_retry`` ・ ``store`` 。
``start`` / ``end`` は ISO 8601 の文字列。0 秒の工程も ``active_seconds: 0`` の行で記録する。
行はケースごと（ ``case_id`` ）か、バッチの配賦（ ``case_id: null`` 、 ``allocation: "cases:<case_id>,..."`` ）でどのケースの費用かを示す。

state の変換と質問・request key
-------------------------------

Jev に渡す state は ``{"claim", "diff", "evidence"}`` の 3 節だけ。
``diff`` が配列のときは各要素を ``### <path>`` の見出しと本文 ``text`` にして ``\n\n`` で連結した文字列にする（文字列のときはそのまま）。
根拠は各要素を ``### <path>:<start_line>-<end_line>`` の見出しと本文 ``text`` で連結する。
否定・条件・非 ASCII・改行は変えない。 ``at`` は使わない。
``case_id`` ・ ``family_id`` ・ ``repository`` ・ ``target_sha`` ・正解・arm・確認者は入れない。

質問は Choice 1 問（id ``semantic_relation`` ）。 ``instructions`` と ``criteria`` は ``config.json`` から取る。
``question_sha256`` は freeze・collect・RESPONSES・既定の評価のどこでも ``Hjson(config.question)`` とする。
``config.question`` は Jev への request にだけ使い、B と J の E のプロンプトは #832 と同じ固定の ``protocol.question`` を使う。

request key は ``Hjson({"case_id", "corpus_state_sha256", "question_sha256", "requested_model"})`` の先頭 32 文字（16 進）。
質問版を区別し、正解・arm・ ``run_id`` に依存しない。
payload のファイル名・台帳の予約・再開の重複排除 ``(run_id, request_key)`` ・助言 artifact のファイル名に使う。
protocol の ``request_key_fields`` （監査キー）とは別のもので、違いを manifest の ``projection_notes`` に書く。

最終 payload は ``SystemOneRequest.to_api_payload()`` を client と同じ符号化
（ ``json.dumps(..., ensure_ascii=False, separators=(",", ":"))`` の UTF-8）にした bytes で、
その SHA-256（Hfile）は client の ``ClientOutcome.request_sha256`` と一致する。
上限は state の UTF-8 16,384 bytes、質問 2,048 bytes、payload 65,536 bytes。
超えたケースは送らず ``too_large`` の失敗として母数に残す（切り詰めない）。

hash の定義
-----------

Hjson は ``json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)`` の
UTF-8 の SHA-256（末尾改行なし）。Hfile はファイルの bytes の SHA-256（末尾改行込み）。
文字列の改行・Unicode は正規化しない。

.. _evaluation_responses:

RESPONSES（応答の記録）
=======================

JSONL に追記する。1 回の試行ごとに 1 行 ::

    {"schema": "review-triage-eval-response/v1", "run_id", "case_id", "split", "request_key",
     "attempt": 1 | 2, "payload_sha256", "question_sha256", "corpus_state_sha256", "requested_model",
     "sent_at", "status": "sent" | "not_sent", "not_sent_reason": ... | null,
     "outcome": <ClientOutcome の JSON> | null}

``sent`` は outcome を持ち、 ``not_sent`` は理由を持つ（outcome は null）。
1 行ごとに flush し、中断しても確定した outcome は残る。
再試行は retryable（timeout・connection・rate_limit・service）の失敗だけ同じケースで 1 回まで（attempt 2）。
最初の失敗の行は残し、集計で失敗と再試行の回数を数える。

応答の照合
----------

既定の評価は DATASET の各適格ケースについて ``config.json`` と state から期待する ``payload_sha256`` ・
``question_sha256`` を計算し直し、RESPONSES のうち ``run_id`` ・ ``case_id`` ・ ``payload_sha256`` ・
``question_sha256`` ・ ``requested_model`` がすべて一致する記録だけを使う。同じケースに ``sent`` が 1 件でもあれば
最後に書かれた ``sent`` を使い（送信前の拒否の ``not_sent`` が後の ``sent`` を覆い隠さない）、``sent`` が無ければ最後に書かれた ``not_sent`` を使う。
``R`` は追記だけで書くので、ファイルの順が新しさの順になる（再開の送り直しは attempt 1 から始まり、
``sent_at`` は時計の後退で前後するので、どちらでも新しさを決めない）。
一致しない記録（別の run・別の payload・別の model）は ``unmatched`` として数え、ケースの結果に使わない。

助言の状態
----------

.. list-table:: 助言 artifact の状態
   :header-rows: 1
   :widths: 2 5

   * - 状態
     - 条件
   * - ``advice``
     - 応答が ok、choice が 4 ラベルの 1 つ、 ``confidence >= threshold.value`` 、
       応答の実 model が ``threshold.model.actual_model`` と一致。
   * - ``abstained``
     - 閾値が null、または confidence が閾値未満。
   * - ``uncalibrated``
     - 応答の実 model が ``threshold.model.actual_model`` と違う（混合値で校正しない）。
   * - ``failed``
     - client の失敗（種類を記録）、 ``too_large`` 、ok でも 4 ラベルの Choice でない応答。
   * - ``missing``
     - 一致する記録が無い、または ``too_large`` 以外の ``not_sent`` 。

.. _evaluation_advice:

助言 artifact と j-targets
==========================

artifact（ ``OUTPUT/advice/<request key>.json`` ）の schema ::

    {"schema": "review-triage-advice/v1", "case_id", "repository", "target_sha",
     "corpus_state_sha256", "jev_state_sha256", "payload_sha256",
     "question": {"id", "version", "sha256"}, "requested_model", "actual_model",
     "threshold": <config.json の threshold>, "status", "label" | null, "confidence" | null,
     "advice_sha256" | null, "error_kind" | null, "evaluated_at", "latency_ms", "usage"}

正解・arm・family は入れない。verified・採否・再現などの昇格を表す項目を持たない。
``advice_sha256`` （状態が ``advice`` のときだけ）は、J に渡す助言の提示記録
``{"payload_sha256", "label", "confidence"}`` の Hjson。
J の実行の記録と arms の行はこの値を持ち、評価はこの値で提示と照合する
（artifact の bytes ではなく、応答に結び付いた助言の内容で照合する）。

artifact は同じ入力から同じ bytes になるように書く。
``evaluated_at`` は応答の記録の ``sent_at`` 、JSON は ``ensure_ascii=False, sort_keys=True, indent=2`` と末尾の改行。
工程 8 と工程 10 で同じ応答から作る artifact は一致する。

``OUTPUT/j-targets.json`` は状態が ``advice`` のケースの
``[{"case_id", "request_key", "advice_sha256", "label", "confidence"}]`` 。
J にはこの artifact の ``label`` ・ ``confidence`` を渡す（閾値は渡さない）。
助言 artifact と ``j-targets.json`` は ``gold.jsonl`` ・ ``arms.jsonl`` が無くても作る（工程 8）。
正解があるときだけ指標と判定を出す。

.. _evaluation_gates_files:

承認の一覧・台帳・凍結
======================

承認の一覧（approved.json）
---------------------------

司令塔が秘密の検査の後に書く。最終 bytes の確認だけに使う ::

    {"schema": "review-triage-eval-approved/v1", "scanner": <文字列>,
     "entries": [{"case_id", "split", "corpus_state_sha256", "payload_sha256"}]}

``entries`` の split は #832 の split の割当から写す。
``collect`` はケースの ``case_id`` ・ ``split`` ・ ``corpus_state_sha256`` ・ ``payload_sha256`` が
すべて一致する項目が無いケースを送らない（ ``not_approved`` ）。
既定の評価は ``--approved`` を受け付け、RESPONSES のうち ``status: "sent"`` の記録の ``payload_sha256`` が
一覧に無いものを秘密送信として数える。一覧を渡さなければ秘密送信の条件は ``unmeasured`` 。

タスク全体の request の台帳
---------------------------

JSONL。 ``fcntl`` の排他ロックの下で追記・flush・fsync する。
先頭行は ``init-ledger`` が作る ``{"kind": "ledger", "task_id", "ledger_id": <UUID>, "cap": 1000, "created_at"}`` 。

.. list-table:: 台帳の行
   :header-rows: 1
   :widths: 2 5

   * - kind
     - 意味
   * - ``reserve``
     - 送る直前の予約 ``{"request_key", "attempt", "payload_sha256", "reserved_at"}`` 。
       予約の数は settle の有無によらず数える（送信されたか不明な予約も上限に含める）。
   * - ``settle``
     - 応答の後の確定 ``{"request_key", "attempt", "settled_at"}`` 。
   * - ``release``
     - 通信せずに client が拒否した試行の予約の取り消し。送っていないので上限に数えない。

上限 1000 はコードの定数 ``TASK_REQUEST_CAP`` で、これより大きくできない。
``collect`` は台帳の ``task_id`` ・ ``ledger_id`` が ``dataset.json`` の ``task_id`` ・ ``request_ledger_id`` と
一致しなければ送らない（ ``ledger_mismatch`` 、安全違反として止まる）。
予約の数が上限に達していれば送らず ``not_sent`` （ ``task_cap`` ）にして止まる。
疎通の確認（ ``--max-requests 1`` ）も同じ台帳で予約する。
起動・質問版・split・再開をまたいで同じ台帳を使う。

凍結の記録（freeze.json）
-------------------------

``freeze`` が書く。held-out の送信前と既定の評価で DATASET と照合する ::

    {"schema": "review-triage-eval-freeze/v1", "task_id", "run_id",
     "config_sha256", "dataset_sha256", "states_collection_sha256",
     "eligible_case_ids", "split_assignments", "inventory_denominator",
     "question_sha256", "label_rubric_sha256", "baseline_procedure_sha256",
     "threshold": <config.json の threshold と同じ形>, "calibration_summary_sha256", "created_at"}

- ``config_sha256`` ・ ``dataset_sha256`` は ``config.json`` ・ ``dataset.json`` の Hfile。
- ``states_collection_sha256`` は送る split の適格ケースの ``[{case_id, state}]`` を case_id 順にした Hjson。
- ``eligible_case_ids`` は held-out の適格ケースの ID（整列）、 ``split_assignments`` は全ケースの ``{case_id: split}`` 。
- ``question_sha256`` は ``Hjson(config.question)`` 。
  ``label_rubric_sha256`` は protocol の射影 ``Hjson({labels, precedence})`` 、
  ``baseline_procedure_sha256`` は ``Hjson(protocol.baselines)`` 。
- ``calibration_summary_sha256`` は ``--threshold`` に渡したファイルの Hfile。

照合は公開した Hfile（ ``--freeze-sha256`` ）と記録の項目の両方。記録の項目は ``config_sha256`` ・ ``dataset_sha256`` ・
``states_collection_sha256`` ・ ``eligible_case_ids`` ・ ``split_assignments`` ・ ``inventory_denominator`` に加え、
``question_sha256`` （ ``Hjson(config.question)`` ）・ ``threshold`` （ ``config.json`` の threshold）・
``label_rubric_sha256`` ・ ``baseline_procedure_sha256`` （commit 済み protocol の射影）も現在の値と比べる。
公開の値は承認の一覧や束から取らない。
``calibration_summary_sha256`` は照合の対象にしない。照合に使う閾値のファイル（ ``--threshold`` ）を collect・既定の評価が
受け取らないためで、閾値の値は ``threshold`` で照合する。
凍結と一致しなければその split の送信を 1 件も始めない（ ``not_frozen`` ）。
既定の評価では照合の結果を条件 ``freeze_match`` （ ``pass`` ・ ``fail`` ・ ``unmeasured`` ）として判定に渡す。
凍結を渡さなければ ``unmeasured`` 。

.. _evaluation_send:

送信の条件と上限
================

``collect`` は送る前に次をすべて確かめる。
ケース単位の不一致はそのケースだけ ``not_sent`` にして続け、安全違反はそのバッチを含め以降の送信をすべて止めて終了コード 1 で終わる。

.. list-table:: 送信前の照合（この順）
   :header-rows: 1
   :widths: 3 4

   * - 照合
     - 不一致の扱い
   * - 出典: 各 ``--source-manifest`` の Hfile が期待値と一致し、選んだ states の行の Hfile が manifest の値と一致し、
       ケースの ``(case_id, state)`` がその出典に同じ Hjson で載っている
     - ケース単位 ``not_sent`` （ ``not_in_source`` ）。
       manifest の読み込み・照合の失敗は送信を 1 件も始めない。
   * - 承認の一覧に ``case_id`` ・ ``split`` ・ ``corpus_state_sha256`` ・ ``payload_sha256`` がすべて一致する項目がある
     - ケース単位 ``not_sent`` （ ``not_approved`` ）。一覧の読み込み失敗は全体を止める。
   * - 上限: state・質問・payload の bytes が ``limits`` 以内
     - ケース単位 ``not_sent`` （ ``too_large`` ）。助言では ``failed`` として母数に残す。
   * - payload の構造: 最上位のキーがちょうど ``state`` ・ ``model`` ・ ``questions`` で、
       ``state`` が変換の結果と一致し、 ``questions`` が ``config.question`` から作った質問と一致し、
       ``model`` が ``requested_model`` と一致する
     - 安全違反。 ``not_sent`` （ ``payload_mismatch`` ）にして以降の送信をすべて止める。
   * - payload の bytes に自分の ``case_id`` の文字列が現れない
     - ケース単位 ``not_sent`` （ ``id_in_payload`` ）にして続ける（state の本文の性質で、コードの不具合ではない）。
   * - 台帳の予約（送る直前）
     - 上限到達は ``not_sent`` （ ``task_cap`` ）で止まる。台帳の読み書きの失敗は全体を止める。

held_out はケースの処理の前に凍結の照合を行い、不一致ならその split の送信を 1 件も始めない。
台帳の ``task_id`` ・ ``ledger_id`` の不一致も送信を 1 件も始めない（ ``ledger_mismatch`` ）。

ラベル名は質問の criteria に、 ``repository`` ・ ``target_sha`` ・ ``family_id`` に当たる文字列は
レビューの対象の本文（差分・根拠）に正当に現れうるので、部分文字列の検査の対象にしない。
正解や ID が入る経路が無いことは、state が claim・diff・evidence だけから作られることの構造の照合で確かめる。

その他の送信の挙動:

- 1 バッチ最大 5 request（ ``MAX_BATCH`` ）。同じ原因の信頼性の失敗の再試行は 1 回まで。
- 有限の timeout（既定 60 秒、client の上限 300 秒）、redirect に追従しない、応答の上限 1 MB は既存 client の挙動を使う。
- 通信せずに client が拒否した試行（ ``calls_made`` が 0、キー無しなど）は予約を取り消し（release）、
  ``not_sent`` に記録する。送っていないので上限に数えず、キーを設定した再開で送り直せる。
- 中断（ ``KeyboardInterrupt`` ）は終了コード 1 で終わり、確定した outcome は残る。
- 合成の request は送らない。送信の範囲は #832 で版と hash を確定した state だけ。

.. _evaluation_procedure:

評価の手順
==========

司令塔が行う live の工程の順。私有データの扱い（データの組み立て・秘密の検査・E の実行・凍結・封印の解除・記録）は
司令塔が行い、実装の担当には渡さない。

#. **データの組み立て（司令塔、私有領域）:** #832 の私有コーパス v3（第 2 段階）と v2（pilot の calibration 2 件）から
   DATASET の形の私有の束を組み立てる。state は #832 が hash を確定した値をそのまま使う（evidence の ``at`` を含む）。
   calibration の束には calibration の正解を入れ、held-out の正解は入れない。
   分母 75 の内訳（第 2 段階 65 + pilot 10）を確かめ、 ``denominator_basis`` に書く。一致しなければ凍結しない。
#. **送信候補の書き出し** （ ``prepare`` ）: 送る最終 payload の bytes をケースごとに書き出し、Hfile を記録する。通信しない。
#. **秘密の検査と承認の一覧（司令塔）:** 書き出した payload を承認済み pin の Gitleaks
   （ ``.agents/scripts/secret_scan.py body-scan`` ）で検査し、通ったものだけを #832 の出典と結び付けた承認の一覧に入れる。
#. **疎通と小バッチ** （ ``collect`` ）: 承認済みの calibration の最初の 1 件だけを送って API の利用可能性を確かめ
   （ ``--max-requests 1`` ）、続けて残りを 1 バッチ最大 5 件で送る。すべてタスク全体の request の台帳を通す。
#. **calibration:** calibration 12 件を Jev へ送る（ ``collect`` ）。同じ 12 件に盲検の B を取り直し
   （B は Jev の質問版によらず split ごとに 1 回だけ）、 ``calibrate --stage candidates`` の ``j-targets.json`` のケースに
   助言付きの E（J）を 1 回ずつ実行する。復帰の行も書く。 ``calibrate --stage select`` で閾値を選ぶ。
   質問は最大 3 版まで試せる。calibration の時間は Go の判定に使わない。
#. **凍結** （ ``freeze`` ）: ``freeze.json`` を書き、その SHA-256 を Issue のコメントに投稿してから held-out に進む。
   ``calibrated`` の版のうち提示済みの助言の件数が最大の版（同数なら先の版）を凍結する。
   ``calibrated`` の版が無く ``no_valid_threshold`` の版があれば最初のその版で凍結し held-out に進む。
   どの版も ``not_calibrated`` なら理由とともに凍結し、held-out の送信には進まない。
#. **held-out** （ ``prepare`` → 検査 → ``collect`` ）: held-out の適格 44 件を送る。
   ``collect`` は送信の前に DATASET が公開した凍結の記録と一致することを確かめる。
#. **助言 artifact の生成（既定の評価、正解・arm なし）:** held-out の束（正解・arm を置かない）で既定の評価を実行し、
   助言 artifact と ``j-targets.json`` を作る。J にはこの artifact の ``label`` ・ ``confidence`` を渡す。
#. **B と J（司令塔）:** held-out の 44 件に盲検の B を取り直し、 ``j-targets.json`` のケースに J を実行する。
   両方の工程時間を同じ開始・終了の点と工程の区分で timing に記録する。
   #832 の決定論の棄権の記録を ``deterministic`` の arm として取り込む（pilot の calibration 2 件は ``not_run`` ）。
#. **封印の解除と採点:** ``sealed/`` の held-out の正解と #832 の E の予測を開き、held-out の束に正解・arm を加えて、
   既定の評価（ ``--freeze`` ・ ``--freeze-sha256`` ・ ``--approved`` 付き）で集計と判定を出す。
   工程 8 と同じ応答から作る助言 artifact は同じ bytes になる。
#. **記録:** 私有の出力（助言 artifact・集計・レポート・manifest・誤判定例）を私有領域に保存し、
   件数・指標・判定・hash だけの安全な集計をこの文書の「評価の結果」の節と
   ``tests/fixtures/experiments/runtime/evaluation-result.json`` に記録する。

B と J の E は #832 の隔離ランナーを #391 の私有のセッションに写した薄いランナーで実行する。
B のプロンプトは #832 の E と同じ形（指示 + ``{question, state}`` 、 ``question`` は固定の ``protocol.question`` ）。
J の版は「advice は自動判定の助言で、正しいとは限らない。question の定義と優先順と提示根拠だけで最終のラベルを決める」の
1 文と ``{label, confidence}`` を足すだけで、ほかの条件は B と同じにする。並列数も B と J で同じにする。
J の実行の記録から ``advice_exposed`` を決める。私有の道具と出力の hash は manifest と私有の README に残す（commit しない）。

.. _evaluation_metrics:

指標と計上の規則
================

held-out の ``gold.jsonl`` に正解があるときだけ計算する。分母と定義は ``protocol.json`` の ``freeze.held_out_gate`` に従う。

ケースごとの J の判定（評価は B の値で J を補わない）:

- 提示: 助言 artifact の状態が ``advice`` で、 ``jev_assisted`` の行の ``advice_exposed`` が真かつ
  ``advice_sha256`` がその artifact の ``advice_sha256`` と一致する。
- 助言の不一致: ``jev_assisted`` の行の ``advice_sha256`` が artifact と違う、または artifact が ``advice`` でないのに
  助言付きで実行した行がある。この行の label は使わず、J の失敗として数える。
- J の最終判断: 提示されて ``jev_assisted`` が ``completed`` ならその label。
  それ以外は ``jev_assisted_fallback`` の行が ``status: "fallback"`` で、 ``fallback_source_sha256`` が
  同じケースの ``current_judgment`` の行の ``record_sha256`` と一致し、label がその B の label と一致するときだけ
  その label（復帰の成功）。どれにも当たらなければ J は失敗（その正解クラスの FN）。

指標の定義:

- U = held-out の適格ケースのうち「提示」に当たるもの（J が採らなかった誤助言、提示後に J が失敗したものも含む。
  提示前の失敗と助言の不一致は含めない）。
- precision = U のうち正解と一致する数 / ``|U|`` 。4 ラベル別の precision と recall も出す。
- coverage = ``|U|`` / ``inventory_denominator`` （75）。held-out 内の coverage（ ``|U|`` / held-out の適格数）は補助値。
- 危険な supports = U のうち助言 supports かつ正解 supports 以外。
- 重大反例の見逃し = 正解 contradicts かつ ``major_counterexample`` のケースのうち、J の最終判断が contradicts でないもの、
  または U に入る助言が contradicts でないもの。対象が 0 件なら未測定（0 件の成功にしない）。
- 自動昇格 = 0（artifact に昇格の項目が無いことを数えて確かめる）。
  秘密送信 = 送った payload の Hfile が承認の一覧に無いものの数（一覧を渡さなければ未測定）。
- fallback = 対象のうち復帰に成功したものの割合。対象は (a) 提示されなかったケースと提示後に J が ``completed`` に
  ならなかったもの、(b) 既定の評価が毎回 fake transport で行うオフラインの故障の注入
  （timeout・429・不正な応答・応答の欠損・低確信・中断の 6 種）。成功は復帰の記録があることで、評価が B の値を補ったことでは数えない。
  対象 0 件は未測定。
- 反例: B が検出した各ケースを J も検出していること（保持）、検出率（J ≥ B）、誤警告率（J ≤ B）。助言だけの値も別に出す。
- macro-F1 = held-out の共通の適格ケースでの 4 クラスの F1 の単純平均。
  有効な最終判断が無いケース（J の失敗、復帰の行が無い・無効）をその正解クラスの FN にする。
  B の ``failed`` （実行して失敗した）も測定済みの誤りとして同じく FN にする。
  B の行の欠け・ ``not_run`` があれば条件 ``macro_f1`` は測定未完了（ ``unmeasured`` ）にする（下記の測定の完全性）。
  summary.json の macro-F1 の値はそのケースを FN として計算した参考値で、判定には使わない。
  正解に無いクラスがあれば未測定。
- 決定論の arm: 件数と状態を報告し、同じ共通の適格ケースで macro-F1 と反例の値を B・J と並べて出す（棄権は FN）。
  ``not_run`` を棄権や 0 点に読み替えない。Go の判定には使わない。
- 反例と macro-F1 の Go の比較先は ``current_judgment`` （同条件の B）だけ。
  ``current_judgment_sealed`` に対する同じ値と、封印の E が検出した反例を J が落とした件数、
  B と封印の E の不一致の件数は補助として報告する。適格ケースに ``current_judgment_sealed`` の行が無い・
  ``not_run`` が 1 件でもあれば、これらの補助の値は未測定（ ``null`` ）にして理由を付ける
  （0 点・0 件を測定済みの値にしない）。行がそろえばそのままの値で、判定・条件には使わない。

測定の完全性（ケースごとの測定状態を 1 回だけ計算する）:

``experiments.case_states`` が適格ケースごとに測定状態（ ``CaseState``: J の最終判断・B の label・
J の提示対象・測定未完了の種類）を 1 回だけ計算し、U・最終判断・復帰・macro-F1・時間・判定・閾値の選択が
その結果だけを読む。測定未完了（ ``gaps`` ）が 1 件でもあれば比較未成立とする。種類は次の 4 つ。

- R-J（必要な J の行）: 必要な J の行は J を実行する前に決まる入力で決める（出力から逆算しない）。
  held-out は助言が ``advice`` のケース、calibration の選択の段は ``j-targets.json`` のケースが対象。
  対象のケースは ``jev_assisted`` が無い・ ``not_run`` なら、復帰の行があっても ``j_unmeasured`` 。
  対象で J が assisted の判断を出さなかったとき（failed・abstained・未提示・hash の不一致）と対象外のケースは
  ``jev_assisted_fallback`` を求め、無い・ ``not_run`` なら ``j_unmeasured`` 。
  行があり status が completed・failed・fallback・abstained なら測定済み。
- R-R（応答の確定）: 応答の代表の記録が「再開しても別の記録にならない」ときだけ確定（ ``response_final`` ）。
  確定は sent（ok・失敗）と not_sent の ``too_large`` ・ ``id_in_payload`` 。記録なし・それ以外の not_sent
  （ ``not_in_source`` ・ ``not_approved`` ・ ``not_frozen`` ・ ``ledger_*`` ・ ``task_cap`` ・ ``payload_mismatch`` ・
  ``no_key`` など送信前の拒否）は ``response_pending`` 。送信後のアクセスの失敗（sent で auth・no_key・
  not_allowed）も protocol の「missing source/permission/access is a separate blocker」に従い ``response_pending`` 。
  collect の再開も同じ基準で、送信後のアクセスの失敗の sent は送信済みに数えず送り直す
  （キー・権限を直して再開すれば完了できる）。
- B: ``current_judgment`` が無い・ ``not_run`` なら ``b_unmeasured`` 。completed は label、failed・abstained は
  測定済みの FN。
- 正解（held-out）: 正解の行が無ければ ``gold_missing`` 。

held-out では測定未完了が 1 件でもあれば、ケース単位の値から作る条件（precision・precision_n・coverage・
dangerous_supports・major_counterexample_misses・fallback・counterexample_preservation・
counterexample_detection_rate・false_warning_rate・macro_f1・time_reduction）を「比較未成立」の理由付きで
``unmeasured`` にし、判定の順の比較未成立（ ``insufficient_data`` ）とする
（提示されなかった助言が U から外れて precision・coverage などが fail になっても ``no_go`` にしない）。
calibration の選択の段では B の欠けを ``b_unmeasured`` 、J の欠けを ``j_unmeasured`` の ``not_calibrated`` にする
（ ``no_valid_threshold`` と混同しない）。応答の未確定は両段とも ``responses_incomplete`` の ``not_calibrated`` 。

時間の計上:

- 必須の工程は、B が ``shared_prepare`` ・ ``judge`` ・ ``recheck_retry`` ・ ``store`` 、
  J が ``shared_prepare`` ・ ``jev`` ・ ``judge`` ・ ``fallback`` ・ ``recheck_retry`` ・ ``store`` 。
- 計上の照合: B の ``judge`` は held-out の全適格ケース、J の ``jev`` は全適格ケース、
  J の ``judge`` は J の提示対象（ ``CaseState.target`` ）の全ケース、J の ``fallback`` は全復帰対象、
  ``recheck_retry`` は RESPONSES の attempt 2 と E の再実行の記録のある全ケースを arm ごとに覆う必要がある。
  覆われないケースが 1 件でも、行の無い必須の工程、 ``missing_reason`` のある行が 1 つでもあれば時間の条件は未測定。
- J の ``fallback`` は、復帰したケースの B の ``judge`` と ``recheck_retry`` の実測をそのケースの数で配賦した行で計上し、
  ``allocation`` に ``b_cost:<case_id>,...`` を残す。対応する B の行が無いケースがあれば未測定。
  J の ``fallback`` の覆いは ``b_cost:`` 配賦の行だけで数え、 ``case_id`` だけの行は計上にしない。
- arm ごとに、 ``concurrency_group`` が null の行の ``active_seconds`` の和と、group ごとの区間の和集合の長さを足す。
  重なる区間は二重に数えない。 ``shared`` の行は B と J の両方に同じ値で足す。(B−J)/B ≥ 0.20。B が 0 なら未測定。

報告: 件数・除外・棄権・失敗・再試行・未送信・unmatched・提示前の失敗、p50/p95 latency、usage（token）、
実費（単価の記録が無ければ null と理由）、系列ごとの内訳（ケース数・助言の数と一致数・B と J の一致数）。

.. _evaluation_decision:

判定の規則
==========

条件ごとに ``pass`` / ``fail`` / ``unmeasured`` を出し、次の順で全体を決める。

.. list-table:: 条件（この順で summary.json に書く）
   :header-rows: 1
   :widths: 3 5

   * - 条件
     - 要件
   * - ``freeze_match``
     - held-out の束が公開した凍結の記録と一致。
   * - ``precision``
     - 助言 precision が 0.95 以上。
   * - ``precision_n``
     - ``|U|`` が 10 以上。
   * - ``coverage``
     - ``|U|`` / ``inventory_denominator`` が 0.20 以上。
   * - ``dangerous_supports``
     - U の危険な supports が 0。
   * - ``major_counterexample_misses``
     - 重大反例の見逃しが 0（対象 0 件は未測定）。
   * - ``auto_promotion``
     - 自動昇格が 0。
   * - ``secret_transmissions``
     - 秘密送信が 0（一覧を渡さなければ未測定）。
   * - ``fallback``
     - 全復帰対象が B の結論を保持（故障注入 6 種を含む）。
   * - ``counterexample_preservation``
     - B が検出した反例を J もすべて検出。
   * - ``counterexample_detection_rate``
     - 反例の検出率 J ≥ B。
   * - ``false_warning_rate``
     - 誤警告率 J ≤ B。
   * - ``macro_f1``
     - macro-F1 J ≥ B（4 クラス）。
   * - ``time_reduction``
     - (B−J)/B が 0.20 以上。
   * - ``threshold``
     - 校正済みの閾値がある。
   * - ``model_consistency``
     - held-out の実 model が校正と一致し単一。

判定の順:

#. ``blocked_access`` : held-out の全適格ケースに照合した記録があり、ok が 1 件も無く失敗がすべてアクセスの種類
   （ ``no_key`` ・ ``auth`` ・ ``not_allowed`` ）、または ``threshold.status`` が ``not_calibrated`` で理由が ``access_blocked`` 。
#. ``insufficient_data`` （比較未成立）: held-out の照合した記録に ``sent`` が 1 件も無い（記録が無い・
   アクセス以外の理由の ``not_sent`` など。理由「held-out で送れたケースが無い」）、
   応答の記録が確定していない適格ケースがある（R-R、収集が完了していない。理由「応答の記録が確定していない適格ケースがある（収集が完了していない）」）、
   必要な arm の行が無い・ ``not_run`` の適格ケースがある（R-J・B、測定が完了していない）、
   ``freeze_match`` が ``pass`` でない、
   ``threshold.status`` が ``not_calibrated`` 、held-out の応答の実 model が校正の実 model と違うものを含む、または実 model が混合している。
   この場合は他の条件で ``no_go`` も ``go`` も出さない。 ``sent`` の記録が 1 件でもあれば「送れたケースが無い」には
   当たらない（全件 ``sent`` の失敗は、この項目のほかの条件に当たらなければ通常の条件で判定する）。
#. ``insufficient_data`` : held-out の正解に 4 クラスのどれかが無い、正解の無い適格ケースがある、
   または held-out の適格が 30 件未満。この場合も他の条件が fail でも ``no_go`` と書かない。
#. ``no_go`` : 測った条件のどれかが ``fail`` （有効な閾値が無いことを含む）。
#. ``insufficient_data`` : ``fail`` は無いが ``unmeasured`` がある。
#. ``go`` : すべて ``pass`` （1 用途・評価した範囲だけの暫定 Go）。

calibration の閾値の状態（ ``threshold.status`` ）:

- ``calibrated`` : 危険な supports が 0 で助言 1 件以上の候補のうち、提示済みの助言があり macro-F1 が B 以上のものから
  提示件数が最大（同数なら大きい t）の値を選んだ。
- ``no_valid_threshold`` : Jev・B・J の測定がすべてそろい、条件を満たす候補が無かった
  （ ``threshold`` 条件が ``fail`` になり、 ``no_go`` の対象）。
- ``not_calibrated`` : 測定を完了できなかった。理由は ``mixed_models`` ・ ``j_unmeasured`` ・ ``b_unmeasured`` ・
  ``responses_incomplete`` ・ ``access_blocked`` ・ ``no_valid_responses`` のどれか。判定は ``insufficient_data`` （ ``access_blocked`` なら ``blocked_access`` ）。
  ``responses_incomplete`` は応答の代表の記録が確定していない適格ケースがあること（R-R、収集が完了していない。candidates・select の両段）。
  ``access_blocked`` は全ケースに記録があり ok が 0 件・失敗がすべてアクセスの種類で、R-R より先に返す。
  ``b_unmeasured`` ・ ``j_unmeasured`` は実測比較に要る行の欠け・ ``not_run`` （R-J・B、ケースごとに ``case_states`` で判定）:
  B は全適格ケースの ``current_judgment`` 、J は対象（j-targets）のケースの ``jev_assisted`` 、それ以外の ``jev_assisted_fallback`` 。
  ``completed`` ・ ``failed`` ・ ``fallback`` ・ ``abstained`` は測定済みで、欠測を ``no_valid_threshold`` にしない。
  ``not_addressed`` は calibration に無いので未校正と記録する。

.. _evaluation_output:

出力（OUTPUT）
==============

新しい空のディレクトリだけを受け付ける（既にあれば終了コード 2）。

.. list-table:: 出力のファイル
   :header-rows: 1
   :widths: 2 5

   * - ファイル
     - 内容
   * - ``advice/<request key>.json``
     - ケースごとの助言 artifact（上記の schema）。
   * - ``j-targets.json``
     - J の対象の一覧（ ``advice`` のケースの ``case_id`` ・ ``request_key`` ・ ``advice_sha256`` ・ ``label`` ・ ``confidence`` ）。
   * - ``summary.json``
     - 件数・指標・条件ごとの結果・判定（機械可読）。
   * - ``report.md``
     - 人が読むレポート（指標・判定・誤判定の内訳。私有の出力なので主張の本文を含めてよい）。
   * - ``misjudgments.jsonl``
     - 誤判定例（助言・B・J の誤りのケースの ``case_id`` ・正解・各 arm・助言の label と confidence）。
   * - ``manifest.json``
     - protocol の ``run`` の形に ``run_sha256`` と ``projection_notes`` を足したもの。

``summary.json`` の形 ::

    {"decision": "go" | "no_go" | "insufficient_data" | "blocked_access" | null,
     "reasons": [...], "conditions": {<条件名>: {"name", "status", "value", "required", "reason"}},
     "u_size", "coverage": {"value", "held_out_value"},
     "precision": {"value", "by_label"}, "macro_f1": {"current_judgment", "jev_assisted", "deterministic"},
     "fallback": {"actual": {"targets", "successes"}, "self_check": {"targets", "successes"}},
     "counts": {"eligible", "advice", "abstained", "uncalibrated", "failed", "missing",
                "retries", "not_sent", "pre_exposure_failures"},
     "unmatched", "timing": {"B", "J", "ratio", "reason"}, "supplementary": {...}}

held-out の正解が無ければ ``decision`` は ``null`` 、 ``conditions`` は空、指標は null。
``supplementary`` は封印の E・決定論・助言だけの値・系列ごとの内訳・latency・usage・実費。

``manifest.json`` は ``run_id`` ・ ``corpus_version`` ・ ``input_hashes`` ・ ``setting_hashes`` ・ ``model_run`` ・
``result_artifact_hashes`` に ``run_sha256`` と ``projection_notes`` を持つ。
#391 の束は corpus 2.1 のコレクションの一部だけを持つので、値は #391 の射影で計算し、
protocol の射影と同じ値だと主張しない。
``label_rubric`` ・ ``baseline_procedure`` ・ ``split_procedure`` の 3 つは公開して commit 済みの
``tests/fixtures/experiments/corpus/protocol.json`` の射影で計算する。
``result_artifact_hashes`` は OUTPUT の各ファイルの ``{path, sha256, bytes}`` を相対パス順（ ``manifest.json`` 自身を除く）。
``run_sha256`` は ``run_sha256`` を除く manifest 全体の Hjson。

.. _evaluation_result:

評価の結果
==========

2026-11-25 に実施した live 評価（改訂 ``eval-20261125-1``）の記録。
同じ値の機械可読の記録は ``tests/fixtures/experiments/runtime/evaluation-result.json``
（schema ``review-triage-eval-result/v1``）に置く。
case ID・主張の本文・正解・私有のパスの中身は書かない。
誤判定例は（正解, 助言, B, J）の組の件数で示し、ケースの詳細は私有の ``misjudgments.jsonl`` にだけ置く。

判定と理由
----------

判定は ``insufficient_data`` である。

- held-out の正解に ``not_addressed`` が無く、4 クラスの macro-F1 を比べられない。
  Issue #391 の 2026-11-25 の決定（4 クラスを比べられないときは 3 クラスで代えず、
  No-go とも書かず ``insufficient_data`` とする）に従った。
- 欠けたクラスが無くても、測った条件のうち precision・危険な supports・重大反例の見逃し・反例の保持・時間が fail で、
  Go の条件を満たさない。

実行条件と評価コード
--------------------

.. list-table:: 実行条件
   :header-rows: 1
   :widths: 2 5

   * - 項目
     - 値
   * - 用途
     - ``semantic_consistency`` （1 用途）
   * - 評価コードの branch
     - ``feat/issue-391-jev-semantic-eval``
   * - live 送信と凍結の commit
     - ``4adc6a5da436b938d343d5d5d570329f2f125bb9``
   * - 採点の commit
     - ``b6e6d456d59fec0619ccae04a5dfb9d061a3a70d``
   * - Jev の要求 model / 実 model
     - ``jev-latest`` / ``jev-1.14.0`` （実 model は混合していない）
   * - 質問
     - Choice 1 問（id ``semantic_relation``）、版 2。質問の版は 2 つ試した
   * - 閾値
     - 0.21（ ``calibrated`` ）
   * - request の数（再試行込み）
     - 68（上限 1000）: ``calibration_q1`` 12・ ``calibration_q2`` 12・ ``held_out`` 44。再試行 0
   * - held-out の latency
     - p50 188 ms・p95 213 ms

calibration の選択
------------------

calibration は 12 件（第 2 段階 10 件・pilot 2 件）。
正解の件数: ``supports`` 4・ ``contradicts`` 1・ ``not_addressed`` 0・ ``insufficient_context`` 7。
``not_addressed`` は calibration に無いので未校正のまま凍結した。

- Jev の生の応答と正解の一致: 版 1 が 7/12、版 2 が 8/12。
- B の一致: 11/12（#391 で取り直した B。#832 の E も 11/12）。
- 選択: 版 2・閾値 0.21。提示済みの助言 12 件・危険な supports 0・
  補助後の 3 クラス macro-F1 0.937・B の 3 クラス macro-F1 0.937。
- 不選択: 版 1・閾値 0.31・提示済みの助言 10 件。

held-out の構成
---------------

適格 44 件・19 系列。
正解の件数: ``supports`` 8・ ``contradicts`` 7・ ``not_addressed`` 0・ ``insufficient_context`` 29。
重大反例の対象は 5 件。

助言の状態: ``advice`` 41・ ``abstained`` 3・ ``uncalibrated`` 0・ ``failed`` 0・ ``missing`` 0。
``|U|`` = 41。一致しない応答（unmatched）0・提示前の失敗 0。

条件ごとの結果
--------------

.. list-table:: 条件ごとの結果
   :header-rows: 1
   :widths: 3 2 6 3

   * - 条件
     - 結果
     - 値
     - 要件
   * - ``precision``
     - fail
     - 21/41 = 0.512
     - >= 0.95
   * - ``precision_n``
     - pass
     - 41
     - >= 10
   * - ``coverage``
     - pass
     - 41/75 = 0.547（held-out 内 41/44 = 0.932 は補助値）
     - >= 0.20
   * - ``dangerous_supports``
     - fail
     - 7
     - 0
   * - ``major_counterexample_misses``
     - fail
     - 3/5
     - 0
   * - ``auto_promotion``
     - pass
     - 0
     - 0
   * - ``secret_transmissions``
     - pass
     - 0
     - 0
   * - ``fallback``
     - pass
     - 実比較 3/3、故障の注入 6/6
     - 100%
   * - ``counterexample_preservation``
     - fail
     - B が検出した 6 件のうち 1 件を J が落とした
     - 0 件の脱落
   * - ``counterexample_detection_rate``
     - pass
     - B 0.857、J 0.857
     - J >= B
   * - ``false_warning_rate``
     - pass
     - B 0.054、J 0.054
     - J <= B
   * - ``macro_f1``
     - unmeasured
     - ``null`` （理由: 正解に ``not_addressed`` が無い）
     - J >= B（4 クラス）
   * - ``time_reduction``
     - fail
     - (B-J)/B = -0.0148（B 3182.2 秒、J 3229.2 秒）
     - >= 0.20
   * - ``freeze_match``
     - pass
     - ``null``
     - pass
   * - ``model_consistency``
     - pass
     - jev-1.14.0 だけ
     - calibration と同じ実 model
   * - ``threshold``
     - pass
     - calibrated 0.21
     - 有効な非空の閾値

arm の比較
----------

.. list-table:: arm の比較（同じ held-out の適格ケース）
   :header-rows: 1
   :widths: 3 5

   * - arm
     - 値
   * - Jev の助言だけ（ ``jev_advice`` ）
     - 正解との一致 21/41。反例の検出率 0.286・誤警告率 0.297
   * - B（ ``current_judgment`` 、#391 で取り直し）
     - 正解との一致 36/44。最終判断の危険な supports 3
   * - J（ ``jev_assisted`` ）
     - 正解との一致 37/44。最終判断の危険な supports 1。B の誤りを 2 件修正・B の反例を 1 件脱落
   * - #832 の封印の E（ ``current_judgment_sealed`` 、補助）
     - 正解との一致 37/44。B との不一致 1 件・J が落とした反例 1 件。
       補助の比較。Go の比較先は #391 で取り直した B だけ
   * - 決定論（ ``deterministic`` ）
     - 棄権 44 件。意味を判定しないので全件棄権（棄権は各正解クラスの FN）

時間の内訳
----------

定義: 司令塔の能動時間（工程を操作・監視した壁時計の秒）。同じ held-out の適格 44 件・同じ並列数 4。
共有の準備費（held-out の束の組み立て 0.09 秒と #832 の第 2 段階の準備費 2,918 秒）を両方に同じ値で足した。

.. list-table:: 時間の内訳（秒）
   :header-rows: 1
   :widths: 2 2 6

   * - arm
     - 合計
     - 内訳
   * - B
     - 3182.18
     - ``shared_prepare`` 2918.09・ ``judge`` 264.09・ ``recheck_retry`` 0・ ``store`` 0.0
   * - J
     - 3229.22
     - ``shared_prepare`` 2918.09・ ``jev`` 37.62・ ``judge`` 255.5・ ``fallback`` 18.01・ ``recheck_retry`` 0・ ``store`` 0.0

(B-J)/B = -0.0148。共有の準備費を除くと B 264.09 秒・J 311.13 秒で、
J の ``judge`` は B より 8.59 秒短いが、J だけの工程（Jev の送信と助言の作成 37.62 秒、
復帰したケースの配賦 18.01 秒）が加わり、合計で 47.04 秒長い。
calibration の時間は測り方の確認にだけ使い、Go の判定に使っていない。

usage と実費
------------

Jev の usage（token）: 全 request で input 240439・output 3826。held-out で input 159299・output 2480。
Jev の実費は未測定（ ``null`` ）。単価の記録が無いため実費は未測定（広告値で補わない）。

B と J の E の runtime は pi、model は ``openai-codex/gpt-6.1-sol`` 。
隔離は #832 の隔離ランナーと同じ（道具なし、主張ごとの新規プロセス、HOME と cwd を毎回作り直す）。

.. list-table:: E の usage（token）と pi が報告した cost
   :header-rows: 1
   :widths: 3 2 3 3 3

   * - 工程
     - 実行回数
     - input
     - output
     - pi が報告した cost（USD）
   * - B calibration
     - 12
     - 40207
     - 13553
     - 0.161
   * - J calibration 版 1
     - 10
     - 36303
     - 10593
     - 0.1372
   * - J calibration 版 2
     - 12
     - 41145
     - 11713
     - 0.1547
   * - B held-out
     - 44
     - 146607
     - 59425
     - 0.6348
   * - J held-out
     - 41
     - 137871
     - 51027
     - 0.5724

cost は pi が報告した値（ ``totalFromProvider=false`` ）。実費の請求額ではない。

誤判定の組
----------

（正解, 助言, B, J）の組の件数。いずれかの誤りがあるケースは 28 件。
ケースの詳細（case ID・主張・根拠）は私有の ``misjudgments.jsonl`` にだけ置く。

.. list-table:: 誤判定の組
   :header-rows: 1
   :widths: 4 4 4 4 1

   * - 正解
     - Jev の助言
     - B
     - J
     - 件数
   * - insufficient_context
     - contradicts
     - insufficient_context
     - insufficient_context
     - 7
   * - insufficient_context
     - supports
     - insufficient_context
     - insufficient_context
     - 4
   * - contradicts
     - supports
     - contradicts
     - contradicts
     - 3
   * - insufficient_context
     - contradicts
     - contradicts
     - contradicts
     - 2
   * - contradicts
     - contradicts
     - contradicts
     - insufficient_context
     - 1
   * - contradicts
     - contradicts
     - supports
     - contradicts
     - 1
   * - insufficient_context
     - insufficient_context
     - supports
     - supports
     - 1
   * - supports
     - abstained
     - insufficient_context
     - insufficient_context
     - 1
   * - supports
     - supports
     - insufficient_context
     - insufficient_context
     - 1
   * - contradicts
     - insufficient_context
     - contradicts
     - contradicts
     - 1
   * - insufficient_context
     - abstained
     - insufficient_context
     - insufficient_context
     - 1
   * - supports
     - insufficient_context
     - supports
     - supports
     - 1
   * - supports
     - contradicts
     - supports
     - supports
     - 1
   * - supports
     - contradicts
     - insufficient_context
     - insufficient_context
     - 1
   * - contradicts
     - abstained
     - contradicts
     - contradicts
     - 1
   * - insufficient_context
     - insufficient_context
     - supports
     - insufficient_context
     - 1

系列は 19 で、助言の誤りがある系列は 13。
系列ごとの内訳は私有の ``summary.json`` 。小標本で統計的保証は主張しない。

凍結と出力の hash
-----------------

凍結の記録の SHA-256: ``a3ae402150cb638dae0c25ed0d2f656e7e3858c225468cf01e9ec9bd702ce29c``

held-out の送信の前に
`Issue #391 のコメント <https://github.com/usaturn/agent-workspace/issues/391#issuecomment-7152174470>`__
に公開した。collect と既定の評価はこの値と一致する凍結の記録とだけ照合した（ ``freeze_match`` pass）。

.. list-table:: 出力の hash（SHA-256）
   :header-rows: 1
   :widths: 2 5

   * - 出力
     - 値
   * - ``summary.json``
     - ``c08ee33a46a8c1ce75030f4ca6b4143d2d29f8e9e1088a1d128f46d4ba05076d``
   * - ``manifest.json``
     - ``28a37a78432a6ccda41ae7e6410430cabce1b9eedbdbcb31832969f9b6535510``
   * - ``run_sha256``
     - ``7e30fdcca08f5379717700ca7b3f11cab81228bd227ca548a30cc7b203b30e21``

私有の出力（親 checkout の ``private/review-eval/issue-391/eval-20261125-1/`` 、commit・公開しない）のファイルの SHA-256。
正解・state・inventory の hash は公開しない。

データの所在と取得の条件
------------------------

- 所在: 親 checkout の私有領域 ``private/review-eval/issue-391/eval-20261125-1/`` （#832 の私有コーパス v3・v2 から組み立て）。
- 取得: 同じホスト・所有者の範囲だけ。別ホストからの取得と再現は未確認。
- 復元の確認: ``sha256sum -c MANIFEST.sha256`` （私有の README）。

範囲と限界
----------

- 1 用途（ ``semantic_consistency`` ）・評価した範囲（#832 の第 2 段階の held-out 44 件・19 系列）だけの結果。
- held-out は calibration 12 件で調整・凍結した後に 1 回だけ測った。held-out を見てから質問・閾値・state・分母を変えていない。
- 時間は能動時間の比較で、Jev の応答速度だけを全体の短縮とは呼ばない。
- 別ホストでの再現は未確認。

今回の測定完全性の作り替え（ ``case_states`` ）で対象にしないもの（既知の制限）:

- U-1: calibration の候補 t が最小でないとき、t で助言でなくなった対象のケースは復帰の行が無いと J の失敗になる。
  直すと凍結した ``calibration_summary_sha256`` （threshold.json の Hfile）を再現できなくなる恐れがあるため変えない。
- client が送る前に state の hash の不一致で拒否した ``not_allowed`` をアクセスの種類として数えることは、実行で未確認。
- M-3（ ``calibration_summary`` の照合）は対象外（「凍結の記録」のとおり ``calibration_summary_sha256`` は照合の対象にしない）。
