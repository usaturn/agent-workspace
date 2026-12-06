.. _screening_shadow_records:

==============================================
Jev のふるいの比較記録の保存と読み出し
==============================================

.. _screening_shadow_records_overview:

概要
====

``tools/review_triage/screening_records.py`` は、現行の fix_check と並べて取った Jev の答え（ ``screening.rst`` の結果レコード）を、実際の判定への参照と組にして保存し、重複を除いて読み出す。
通信はしない。API キーと認証情報を読まず、保存するのは呼び出し側が渡した値だけである。
公開名とシグネチャは、この文書に書いたものを固定する。変える場合は、変える側が Issue #1470 と親 #1454 にコメントしてから、別の PR で変える。

.. _screening_shadow_records_location:

保存先と消し方
==============

既定の保存先は、親の main worktree の ``tmp/agents/jev-screening-records/`` である（ ``RECORDS_DIRNAME`` ）。

- ``default_records_dir() -> Path`` が求める。呼び出し元の cwd ではなく、このモジュールのファイルの場所を起点に ``tools.workspace.git.main_worktree`` で main worktree を決めるので、linked worktree（feature worktree・レビュー用の worktree）の中のコードから呼んでも、親の main worktree の下になる
- 先に ``tools.workspace.git.reject_git_location_overrides`` を呼ぶ。 ``GIT_DIR`` ・ ``GIT_WORK_TREE`` ・ ``GIT_COMMON_DIR`` があれば ``WorkspaceError`` になる（別の checkout に黙って書かないため）
- ``tmp/`` は Git が無視するので、main worktree の ``git status`` にも runner の checkout の監査にも出ない。レビューディレクトリ（ ``reviews/`` ）の外なので、 ``dispatch.py accept`` の監査の対象にも入らない
- 名前に ``.`` を含まないので、 ``agent_tmp.py mkdir`` が作るセッションディレクトリの形にならない
- ``write_record`` と ``read_shadow_records`` の ``directory`` で保存先を差し替えられる（テストは一時ディレクトリを渡す）

消し方: 自動では消さない。エージェントは手で消さず、 ``agent_tmp.py rm`` の対象にもしない。不要になったら利用者が消す。書き込みの途中で止まったときの一時ファイル（ ``*.tmp`` ）も残りうるが、読み出しの対象にはならない。

.. _screening_shadow_records_format:

ファイルの形
============

1 記録 1 ファイルで、名前は ``<キーの SHA-256>.json`` 、中身は ``ShadowRecord`` の JSON（UTF-8）である。
キーの SHA-256 は、下の重複を決めるキーの 5 項目を JSON の配列（ ``ensure_ascii=False`` 、区切り ``(",", ":")`` ）にして UTF-8（ ``surrogatepass`` ）にしたバイト列の SHA-256 である。
run の ID はキーに入るので、別の run の記録は別のファイルになり、互いを上書きしない。

.. list-table:: ``ShadowRecord``
   :header-rows: 1

   * - キー
     - 意味
   * - ``record_version``
     - 形式の版。今は ``1`` だけを読む（ ``SHADOW_RECORD_VERSION`` ）
   * - ``record``
     - ``screening.rst`` の ``ResultRecord`` 。準備・検査・通信の時間はこの ``timings`` にあり、ここに重ねて持たない
   * - ``fix_check``
     - 実際の判定への参照（ ``FixCheckRef`` ）。判定の内容は写さない
   * - ``predicted_skip``
     - Jev の答えから見た仮の省略の予測（ ``Prediction`` または ``null`` ）。呼び出し側が ``predict_skip`` で決めた値
   * - ``save_time``
     - 保存の時間（ ``PhaseTime`` ）。書き終えるまで分からないので、通常は ``missing_reason`` を持つ。書いた後で値を足す仕組みは無い

.. list-table:: ``FixCheckRef``
   :header-rows: 1

   * - キー
     - 意味
   * - ``path``
     - 保存された ``verified/<修正後 HEAD の先頭 12 文字>.fix-check.json`` のパス（呼び出し側の値のまま）
   * - ``sha256``
     - 記録の時点のそのファイルの SHA-256（ ``accept.json`` の ``files.fix_check.sha256`` と同じ値）。同じパスの内容が置き換わったかどうかは、読む側がこの値と照合する
   * - ``source_candidate_id``
     - 元の候補 ID（ ``S-1`` など）

.. _screening_shadow_records_key:

重複を決めるキー
================

``record_key(record: ShadowRecord) -> tuple[str, str, str, int, str]`` が返す ``(run_id, case_id, candidate_id, candidate_version, case_sha256)`` である。
値はすべて ``record.record`` から取り、 ``candidate_id`` と ``candidate_version`` は ``record.record.definition`` の値（候補定義の ID と候補の版）を使う。 ``fix_check.source_candidate_id`` は使わない。
送信内容のハッシュ（ ``request_sha256`` ）は、リクエストを組み立てなかった記録では ``null`` なので使わない。

.. _screening_shadow_records_functions:

書き込みと読み出し
==================

``write_record(record: ShadowRecord, *, directory: Path | None = None) -> WriteResult``

- 同じキーのファイルが既にあれば、何も変えずに ``exists`` を返す。残るのは最初に書いた記録である（受け取り直しで Jev の答えや時間の値が変わっていても置き換えない）
- 無ければ、同じディレクトリの一時ファイルに書き終えてから ``os.link`` で公開し、 ``saved`` を返す。同時に別の書き手が同じキーを公開していれば ``exists`` になる
- 保存先を決められない・作れない・書けないときは、例外を外へ出さず ``failed`` と理由（ ``reason`` ）を返す。形の誤ったレコードは、 ``ShadowRecord`` を作る時点で ``pydantic.ValidationError`` になる

``WriteResult`` は ``status`` （ ``WriteStatus`` の ``saved`` ・ ``exists`` ・ ``failed`` ）、 ``path`` （公開先のファイル。保存先を決められなければ ``None`` ）、 ``reason`` （ ``failed`` のときの理由）を持つ。

``read_shadow_records(directory: Path | None = None) -> list[ShadowRecord]``

- 保存先の ``*.json`` をファイル名順に読み、同じキーの記録はファイル名順で最初の 1 件だけを残して返す
- 保存先をディレクトリとして確認できなければ空のリストを返す。見つかったファイルの読み取りや JSON の検証でエラーが起きたら、例外をそのまま呼び出し元に伝える

.. _screening_shadow_records_scope:

対象にしないもの
================

厳密な 1 回だけの送信、すべての記録の回収の保証、永続のキューと再試行、記録の自動の片付け、参照先の SHA-256 の照合、渡された文字列の秘密の検査、保存先の symlink の差し替えなど意図的な改変への防御、ケースの無い記録の保存。
