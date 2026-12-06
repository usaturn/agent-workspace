.. _screening_fix_check:

==========================================================
fix_check の候補と判定から Jev のふるいのケースを作る
==========================================================

.. _screening_fix_check_overview:

概要
====

``tools/review_triage/screening_fix_check.py`` は、レビューディレクトリの ``verified/`` にある fix_check の文書の候補（ ``<12>.statement-candidates.json`` ）と判定（ ``<12>.fix-check.json`` ）を、Jev のふるいへ送るケース（ ``screening.Case`` ）と評価用の正解（ ``screening.CaseTruth`` ）に変換する。
通信はしない。再生と併走が同じ関数を呼ぶ。
形式は ``.agents/review-findings.md`` の 5 章（判定）と 5.1 節（候補）に従う。

.. _screening_fix_check_api:

公開名
======

.. code-block:: python

   class UnconvertedKind(enum.StrEnum):
       UNUSABLE = "unusable"                      # 評価不能
       INSUFFICIENT_INPUT = "insufficient_input"  # 入力不足

   class Unconverted(_Model):
       kind: UnconvertedKind
       reason: str
       review_dir: str
       head12: str
       candidate_count: int | None = None

   class Conversion(_Model):
       cases: tuple[Case, ...] = ()
       truths: tuple[CaseTruth, ...] = ()
       unconverted: tuple[Unconverted, ...] = ()

   def convert_record(definition: CandidateDefinition, candidates_path: Path, fix_check_path: Path, checkout: Path) -> Conversion
   def convert_review_dir(definition: CandidateDefinition, review_dir: Path, checkout: Path) -> Conversion

- ``convert_review_dir`` は ``<review_dir>/verified/`` の ``<12>.statement-candidates.json`` と ``<12>.fix-check.json`` を先頭 12 文字で組にし、昇順に ``convert_record`` を呼んで結果を連結する。片方しか無い組は評価不能（ ``missing statement-candidates file`` ・ ``missing fix-check file`` ）。 ``verified/`` が無いかディレクトリでないときは ``FileNotFoundError`` を送出する（パスの誤りを記録 0 件と区別するため）。
- ``convert_record`` は、2 つのファイル名がそれぞれ上の形式に合い、先頭 12 文字（小文字の 16 進数）が同じで、パスを解決した後の親ディレクトリも同じ場合だけ組として扱う。違えば評価不能（ ``not a pair in the same verified directory`` ）。
- 記録単位の失敗は例外にせず、 ``unconverted`` に 1 件入れる。その記録からはケースも正解も作らない。最初に当たった理由で止める。
- ``candidate_count`` は、候補ファイルの ``candidates`` が配列として読めたとき、理由によらずその件数を入れる。読めなければ ``None`` 。

.. _screening_fix_check_steps:

変換の手順
==========

.. list-table::
   :header-rows: 1

   * - 順
     - 確かめること
     - 合わないとき
   * - 1
     - 両ファイルを JSON の object として読める
     - 評価不能（ ``cannot read`` ・ ``is not a JSON object`` ）
   * - 2
     - 判定ファイルの ``schema`` が ``review-findings/v1`` か ``review-findings/v2`` 、候補ファイルが ``review-findings/v1``
     - 評価不能（ ``unsupported schema`` ）
   * - 3
     - 読むキーの形（判定: ``pr`` ・ ``fix_check.from`` ・ ``fix_check.to`` ・ ``statement_candidates.judgments`` 。候補: ``from`` ・ ``to`` ・ ``terms`` ・ ``candidates`` ）。ほかのキーは読まない
     - 評価不能（ ``invalid shape`` ）
   * - 4
     - 候補と判定の ``from`` ・ ``to`` が一致し、 ``to`` の先頭 12 文字がファイル名と同じ
     - 評価不能（ ``sha mismatch`` ）
   * - 5
     - 候補 ID と判定の ID が 1 対 1 に対応する（重複も無い）
     - 評価不能（ ``id mismatch`` ）
   * - 6
     - 候補が 0 件なら、ケース 0 件で返す（評価不能ではない。Git を読まない）
     - ―
   * - 7
     - ``checkout`` に ``from`` ・ ``to`` の commit がある
     - 入力不足（ ``missing commit`` ）
   * - 8
     - ``from..to`` の差分を取れる
     - 入力不足（ ``git diff failed`` ）

Git は ``GIT_`` で始まる環境変数を除き、 ``GIT_NO_LAZY_FETCH=1`` ・ ``GIT_OPTIONAL_LOCKS=0`` ・ ``GIT_TERMINAL_PROMPT=0`` を足して実行する。partial clone の不足したオブジェクトを取りに行かない。

.. _screening_fix_check_case:

ケース
======

- ``case_id`` : ``<repository>#<pr>@<to>:<候補 ID>`` （ ``to`` は完全なハッシュ）
- ``source`` : ``CaseSource(repository=repository, pr=pr, sha=to, source_candidate_id=<候補 ID>)`` 。repository と PR は判定ファイルの ``pr`` から取る
- ``source_group`` : ``<repository>#<pr>``
- ``state`` の節（この順）: ``candidate_path`` ・ ``candidate_text`` ・ ``terms`` （改行でつなぐ）・ ``diff``
- 判定ファイルの内容と、候補ファイルの ``claims`` ・ ``fix_ids`` ・ ``changed_files`` ・ ``common_terms`` は state に入れない

.. _screening_fix_check_truth:

正解
====

.. list-table::
   :header-rows: 1

   * - 判定の ``result``
     - ``CaseTruth.truth``
   * - ``consistent`` ・ ``inconsistent``
     - ``needed``
   * - ``unrelated``
     - ``not_needed``
   * - ``unchecked``
     - ``unknown``

``reason`` は ``fix_check judgment: <result>`` 。評価不能・入力不足を ``unknown`` に読み替えない。

.. _screening_fix_check_diff:

差分の抜粋
==========

- 差分は ``git -c core.quotePath=false -C <checkout> diff -U3 --no-color --no-ext-diff --no-textconv --src-prefix=a/ --dst-prefix=b/ <from>..<to>`` で 1 回だけ取り、hunk に分ける。パスは ``--- a/`` ・ ``+++ b/`` の行、範囲は ``@@`` の行から取る。
- 候補の語の出どころ（候補ファイルの ``terms[].origins`` 、 ``<path>:<line>`` ）が、新しい側か古い側の範囲に入る hunk を選ぶ。
- 語ごとの最初の hunk を候補の語順で先に、続けて残りを差分の中の順に、重複を除いて hunk 単位で ``DIFF_CHAR_LIMIT`` （8000 文字）まで足す。超えるところで止め、最初の hunk だけで上限を超える場合はその先頭 8000 文字を残す。省略した場合は末尾に ``\n…（以下省略）`` （ ``\n`` は改行）を付ける。
- 当たる hunk が無いときは ``（該当する差分なし）`` 。

既知の制約: 候補ファイルの ``origins`` は ``--no-textconv`` を付けない差分から作られる。textconv を設定したファイルでは行番号がずれ、そのファイルの抜粋が ``（該当する差分なし）`` になるか、別の hunk を選ぶことがある。
