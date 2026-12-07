.. _screening_recurrence:

====================================================
追加修正の予測ケースと基準線（screening_recurrence）
====================================================

レビュー修正ループの記録から、2 サイクル目以降で修正を push した時点ごとに「次のサイクルも修正を
push するか」を問うケースを作る。過去の指摘と今回の変更のファイルが重なるかどうかだけで予測し、
その成績を基準線として残す。同じ欠陥を指しているかどうかは判定しない。
Jev への送信、調査の起動、レビュー修正ループの変更は行わない。

起動の方法
==========

ワークスペースの変更用 worktree のルートで実行する。未セットアップなら先に
``uv sync --project tools/devenv --locked`` で依存を入れる。変換と集計は通信せず、API キーも使わない。
登録プロジェクトの clone は不要だが、ケースを作るには対象のコミット間の差分をローカルで読める checkout が必要。
元の記録と checkout は読み取りにだけ使う。

.. code-block:: bash

   uv run --project tools/devenv --locked python -m tools.review_triage.screening_recurrence prepare \
       --definition DEF.toml --output-dir OUT \
       --review-dir DIR [--review-dir DIR ...] [--checkout OWNER/REPO=PATH ...]

``--definition DEF.toml``
   既存形式の候補定義（ ``screening.rst`` を参照）。質問には定義の ``question`` をそのまま使う。
``--output-dir OUT``
   存在しないパスを指定する。新規作成だけで、既存の出力は上書きしない。
``--review-dir DIR``
   PR のレビューディレクトリ（ ``reviews/<owner>/<repo>/<PR dir>/`` ）。複数指定する場合は引数を繰り返す。
   解決後のパスが同じディレクトリは 1 回だけ読む。読み取り対象は ``DIR/loop/`` 直下の、名前が 32 桁の
   16 進表記（小文字）のディレクトリ。 ``investigations/`` などは読まない。 ``run.json`` の無い旧形式は復元せず、
   run の数だけを記録する。
``--checkout OWNER/REPO=PATH``
   差分を読む checkout。リポジトリ名の大文字・小文字は区別しない。同じリポジトリには 1 つだけ指定できる。
   複数のリポジトリを扱う場合は引数を繰り返す。対応する checkout が無いケースは入力不足として数える。

終了コード:

``0``
   正常。ケースが 0 件でも出力ファイルを作り、分割ごとの基準線の要約（ ``recurrence-baseline.json`` の
   ``splits`` の値）を標準出力に JSON で出す。
``2``
   使い方や入力の誤り（定義が読めない、出力先が既にある、 ``--review-dir`` のパスがディレクトリでない、
   ``--checkout`` の指定形式が不正など）や書き込みの失敗。標準エラーに理由を出す。

対象と分割
==========

現行形式（ ``pr-review-fix-loop/v1`` ）の ``run.json`` と ``cycle-<n>.json`` を読む。サイクル番号 ``n`` が
2 以上で、 ``state`` が ``ended`` 、 ``planning.outcome`` が ``fixes_pushed`` のサイクルだけが対象。
1 サイクル目、修正不要で終わったサイクル、中断・未完了などは理由別に件数だけを数える。

- ``case_id``: ``<repository>#<PR>/<run_id>/cycle-<n>`` 。リポジトリ名は ``run.json`` の値をそのまま使う。
- ``source``: ``repository`` と ``pr`` は ``run.json`` から取り、 ``sha`` は ``planning.commit`` 、
  ``source_candidate_id`` は ``<run_id>:<n>`` とする。
- ``source_group``: ``<リポジトリ名を casefold したもの>#<PR 番号>`` 。

同じ ``case_id`` の変換結果（ケース、正解とその理由、分割、重なり、予測）がすべて同じなら 1 件にまとめる。
どれかが食い違えば、その ID の変換結果はすべて除外する。読み取り順で採用する記録を決めたり、別の記録で
足りない項目を補ったりしない。

分割は ``sha256("screening-replay/split/v1\0" + source_group)`` の先頭 8 桁の 16 進数が ``2**31`` 未満なら
``calibration`` 、それ以外は ``held_out`` 。同じ PR のケースは run が違っても同じ分割に入る。

正解
====

同じ run の直後の ``cycle-<n+1>.json`` だけから正解を決める。欠番の先や別の run のサイクルで補わない。

.. list-table::
   :header-rows: 1

   * - 次のサイクルの記録
     - ``truth``
   * - ``state`` が ``ended`` 、 ``planning.outcome`` が ``fixes_pushed``
     - ``needed`` （追加修正あり）
   * - ``state`` が ``ended`` 、 ``planning.outcome`` が ``no_fix_needed``
     - ``not_needed`` （追加修正なし）
   * - 記録が無い・読めない、形式・run ID・サイクル番号が合わない、中断・未完了、 ``planning`` が ``null`` など
     - ``unknown`` （正解不明。理由は ``truths.jsonl`` の ``reason`` に残す）

予測の入力と規則
================

サイクル ``n`` の時点で分かっている情報だけを使う。次のサイクルの記録や ``run.json`` の最終結果は
予測用の ``state`` や固定規則に使わない。各ケースは 1 問だけを持ち、「はい」は追加修正あり（ ``read`` 側）を指す。
``state`` の 3 つの値はすべて文字列。

``findings``
   サイクル ``n`` の確認済み一覧から、指摘ごとの ``id`` ・ ``verdict`` ・ ``locations`` ・ ``property`` を
   JSON の配列にした文字列。日本語は Unicode エスケープに置き換えず、JSON を読み戻すと自由記述の改行や
   コードブロックも元のまま使える。再利用された指摘も確認済み一覧に含まれていれば使い、個々の候補一覧は読まない。
``fixed_files``
   サイクル ``n`` の修正で変更したファイル。対応する checkout で
   ``git diff --name-only --no-renames -z <cycle n の head> <planning.commit> --`` を実行して取得する。
   現在の HEAD や後続の差分は参照せず、不足した Git オブジェクトを取りに行かない。
``previous_finding_files``
   サイクル ``n-1`` の確認済み一覧で指摘が参照したファイルの集合（以下 ``prev_files`` ）。

``fixed_files`` と ``previous_finding_files`` はパスを文字列の昇順に並べ、改行で区切る。空なら ``（なし）`` とする。

指摘の位置からファイルを取り出す
--------------------------------

``verdict`` で絞らず、各指摘の ``locations`` を順に読む。行参照の表記は
``tools.review_triage.cli.location_refs`` に任せる。

1. バッククォートのない要素は、要素全体をバッククォートで囲んでから関数に渡す。
2. 行参照が返れば、そのパスだけを使う。 ``:586`` のようにパスが省かれた参照には、同じ指摘で直前に解決した
   行参照のパスを使う。該当するパスが無ければその参照は数えない。裸の ``path:10-12`` や ``path:L10–L20`` 、
   1 要素に複数の参照がある `` `a.py:41-48`、`a.py:57` `` もこの方法で読む。行番号の無い記述が同じ要素に
   混ざっていても、行参照が返った要素ではその記述を拾わない。
3. 行参照が返らなければ、バッククォートで囲まれた各部分（無ければ要素全体）の前後の空白を除き、空でない値を
   そのまま集合に加える。URL や「PR #N 本文」などの自由記述も入力不足にはしない。変更ファイルの名前と
   一致しなければ重なりに入らない。

``prev_files ∩ fixed_files`` が空でなければ前倒し候補（ ``read`` ）、空なら候補外（ ``skip`` ）とする。
重なったパスは文字列の昇順で保存する。指摘が 0 件なら空集合であり、入力不足ではない。

入力不足
--------

次の場合はケースを作らず、入力不足（ ``insufficient_input`` ）として理由を記録する。候補外には数えない。
``head`` と ``planning.commit`` は 40 桁の 16 進表記（小文字）を受け付ける。

- サイクル ``n-1`` の記録が無い・読めない、または ``n`` ・ ``n-1`` の ``head`` が SHA の形式に合わない。
- どちらかのサイクルの ``planning.verified_file`` や ``planning.verified_sha256`` が無い、一覧が読めない、
  または実際の SHA-256 が記録と違う。確認済み一覧は ``review-findings/v1`` または ``review-findings/v2`` 、
  ``kind: verified`` 、 ``mode: cycle`` で、 ``findings`` がオブジェクトの配列でなければならない。
- 一覧の ``reviewed_head`` が対応するサイクルの ``head`` と違う、または一覧のリポジトリ名（大文字・小文字を
  区別しない）か PR 番号が ``run.json`` と違う。
- ``planning.commit`` が無いか SHA の形式に合わない、値のある ``planning.pushed_sha`` が ``commit`` と違う、
  対応する checkout が無い、 ``git diff`` が失敗する、または記録から有効なケースを組み立てられない。

出力ディレクトリ
================

ファイルはすべて UTF-8 で新規作成する。基準線を除く 6 ファイルは ``screening_replay prepare`` と同じ形式。

.. list-table::
   :header-rows: 1

   * - ファイル
     - 内容
   * - ``prepare.json``
     - ``version: 1`` 、定義の参照、レビューディレクトリ、checkout、ディレクトリごとの変換時間
       （ ``prepare_ms`` 、ミリ秒）
   * - ``split.json``
     - ``version: 1`` 、 ``method: sha256-prefix/v1`` 、 ``groups`` （ ``source_group`` から分割への対応）
   * - ``cases.jsonl``
     - 1 行 ``{"split": ..., "case": Case}`` （ ``case_id`` の昇順）
   * - ``truths.jsonl``
     - 1 行 ``{"split": ..., "truth": CaseTruth}`` （ ``case_id`` の昇順）
   * - ``unconverted.jsonl``
     - 入力不足のうち現在のサイクルの ``head`` が有効な SHA の記録。 ``Unconverted`` の形式で
       ``review_dir`` 、 ``head12`` （SHA の先頭 12 桁）、 ``kind`` 、 ``reason`` を残す。
       ``head12`` を作れないものは基準線の件数だけに含める
   * - ``eligibility-prepare.json``
     - 定義と、分割ごとの正解が分かっているケースの件数による適格性の判定
   * - ``recurrence-baseline.json``
     - このモジュール固有の基準線。評価の定義は次節を参照

基準線の JSON
=============

``format`` は ``screening-recurrence-baseline/v1`` 、 ``rule`` は ``previous-finding-files-overlap/v1`` 。
``cases`` には ``case_id`` ・ ``split`` ・ ``source`` ・ ``overlap`` （重なったファイルの配列）・
``prediction`` （ ``read`` または ``skip`` ）・ ``truth`` をケースごとに保存する。

``splits.<分割>`` （ ``calibration`` ・ ``held_out`` ）:

.. list-table::
   :header-rows: 1

   * - キー
     - 意味
   * - ``cases`` ・ ``prs``
     - 全ケースの件数と、異なる ``source_group`` の数（どちらも正解不明のケースを含む）
   * - ``truth_unknown`` ・ ``n``
     - 正解不明の件数と、正解が分かっている件数（N）。 ``unknown`` は負例や N に入れない
   * - ``tp`` ・ ``fp`` ・ ``fn`` ・ ``tn``
     - 予測の陽性を ``read`` 、正解の陽性を ``needed`` とした、真陽性・偽陽性・偽陰性・真陰性の件数
   * - ``missed``
     - 取りこぼし件数（FN）。追加修正があったのに候補外とした件数
   * - ``candidate_rate``
     - 前倒し候補率 = (TP+FP)/N。正解が分かっているケースのうち前倒し候補とした割合
   * - ``precision``
     - 前倒し候補の的中率 = TP/(TP+FP)。正解が分かっている前倒し候補のうち追加修正があった割合

率は ``numerator`` （分子）・ ``denominator`` （分母）・ ``value`` ・ ``unevaluated_reason`` を持つ。
分母が 0 なら ``value`` は ``null`` で、 ``unevaluated_reason`` に理由を残す。分母が 0 でなければ理由は ``null`` 。

``excluded``:

.. list-table::
   :header-rows: 1

   * - キー
     - 意味
   * - ``not_target``
     - 対象外のサイクルの理由別件数
   * - ``unconverted``
     - ケースにできなかった記録の件数。 ``insufficient_input: <理由>`` ごとに数え、
       ``unconverted.jsonl`` に書けなかった分も含める
   * - ``unconverted_without_head``
     - ``unconverted`` のうち、現在のサイクルの ``head`` から ``head12`` を作れなかった件数
   * - ``runs_without_run_json``
     - ``run.json`` の無い run の数
   * - ``unreadable_records``
     - 読めないか、形式や識別情報が合わない ``run.json`` ・ ``cycle-<n>.json`` の数
   * - ``duplicate_cases``
     - 同一内容の重複を 1 件にまとめたときに除いた件数
   * - ``conflicting_duplicate_cases``
     - 同じ ID で変換結果が食い違い、評価から外した ``case_id`` の数

この集計は固定規則の成績であり、Jev の回答を評価する ``screening_report`` の ``miss_rate`` ・
``reduction_rate`` とは定義が異なる。 ``miss_rate`` の分母は省くと予測した正解既知の件数、
``reduction_rate`` の分母は正解不明も含む全ケース数。前倒し候補率は予測の割合であり、実際の調査の起動は数えない。

既存 CLI との接続
=================

同じ ``OUT`` を ``screening_replay freeze`` 、 ``screening_replay replay --split <分割> --send none`` 、
``screening_report`` の ``--output-dir`` にそのまま渡せる。コマンド例は ``screening-replay.rst`` と
``screening-report.rst`` を参照。 ``sendable`` の held-out を再生する場合は ``--send none`` でも先に
``freeze`` が必要。 ``screening_report`` は ``recurrence-baseline.json`` を集計しない。

#1491 への引き継ぎ
==================

出力は 1 時点につき 1 ケース、1 ケースにつき 1 問。3 問を合成する複合スコアは実装していない。
#1491 の着手時に複合スコアの記述をこの出力に合わせて整理する。3 問の個別評価が必要になれば別の作業とする。

件数に応じた評価基準案
======================

以下は #1491 に渡す案で、基準の確定は #1491 で行う。held-out の正解既知のケースが、正例・負例のどちらかで
30 件未満なら（親 Issue の初期基準は計 60 件）、held-out の成績で採否を決めず「データ待ち」とする。
calibration の成績で閾値や定義を見直してよいが、held-out の成績を見た後で基準を緩めない。
問いを増やして件数を水増ししない。
