汎用の非対話エージェント実行器 v1
==================================

この文書は #560 が定義する共通インターフェースを示す。
ランタイムの具体的な起動処理は #565 / #566 が実装する。
PR レビューの保存・ロック・GitHub 操作、修正計画や loop は本実行器の責務ではない。

設定
----

TOML の ``schema_version = 1`` と以下の三層を使う。
未知のキー、版、不正な型・参照を拒否する。資格情報の値は書かない。

``agents.<agent_id>``
  ``runtime``: claude-code / devin / pi / codex / cursor / agy / muse。
  ``command``: 空でない argv 配列。シェル文字列・alias ではなく実行可能なコマンド。
  ``model``: 空でないモデル値。
  ``model_key``: 任意の空でない文字列。重複判定用の追加識別子で、実行するモデルや事後観測値は変えない。
  ``provider`` / ``effort``: 任意の文字列。
  ``approval``: noninteractive のみ（既定）。
  ``skill_sources``: スキルの読み込み元の配列（既定は空）。
  ``args``: 追加 argv の配列（既定は空）。
  ``env``: 引き継ぐ環境変数の名前の配列（値ではない、既定は空）。

``roles.<role>``
  ``skills``: 使用するスキルの名前・パスの配列（無しも可）。
  ``writes``: worktree に書き込む仕事かを示す bool。
  ``deadline_seconds``: 有限の正数。
  ``result_shape``: json（空でない object）または text（空白だけでない string）。

``workflows.<workflow>.assignments.<role>``
  ``agents``: 並行担当の agent_id の配列、または ``["self"]`` のみ。
  ``fallback``: 明示した順序の代替候補の配列（既定は空、self は不可）。
  未対応・失敗を理由に別モデルや対話方式へ暗黙に切り替えない。
  fallback は役割内の共有候補で、一つの候補を複数の並行担当へ割り当てない。
  使用済み候補しか残らなければ、元の失敗と fallback_exhausted を返す。

``workflows.<workflow>.exclude_same_model_as``
  任意の role → 他の role の table。
  両役割で同じモデルを使わない制約を明示する。
  指定しなければ役割間で同じモデルを使ってよい。

``workflows.<workflow>.after_run``
  CLI が result.json を保存した後に順に起動する argv の配列（既定は空）。
  各要素は空でない argv の配列で、先頭は空白だけでない文字列。詳細は「後処理」の節。

各 agent は ``model`` と、指定されていれば ``model_key`` の両方を比較用の識別子として持つ。
同じ役割の agents と fallback の全候補では、同じ agent 名の重複を ``duplicate_agent`` として拒否し、
識別子（``model``・``model_key``）が同じ別の agent は並べてよい。
``exclude_same_model_as`` で指定した役割間には、両役割の agents と fallback の全候補に同じ比較を適用し、
識別子が一つでも共通する agent があれば ``duplicate_model`` として拒否する。
command や provider が違っても同じ識別子なら重複とする。
``model_key`` は ``model`` を置き換えないため、片方だけに指定されていても ``model`` が同じなら拒否する。
比較は識別子の文字列の完全一致。別名の自動解決やモデル名の正規化は行わない。
``self`` は予約名で、agent として定義できない。

上書きの優先順位は、雛形 < CLI/API の割り当て。
``--assign role=a,b`` は agents を置換し、
その役割の明示済み fallback は保持する。最終形の参照・重複を検証する。

後処理を止めるには、``after_run = []`` を書いた設定を ``--template`` に渡す。

Python の ``load_config(template, *, assignments=None, workflow=None)``
は、``template`` に ``assignments`` の上書きを適用し、検証済みの設定を返す。
``validate_config(config, workflow=None)`` は直接 API に渡す設定も同じルールで検証する。
``ConfigError.category`` は schema_version / unknown_key / invalid_type /
invalid_value / invalid_reference / duplicate_agent / duplicate_model / config_io / invalid_toml /
nested_invocation / invalid_config。原文・値・Git 診断は返さない。

ランタイム別モジュール
----------------------

各ランタイムの adapter モジュールが ``ADAPTER`` を公開する。新しいランタイムを追加するときは、
``tools/agent_runner/models.py`` の ``Runtime`` と、
``tools/agent_runner/adapters/__init__.py`` の ``_MODULES`` に登録する。
導入全体の手順は `コーディングエージェントの導入チェックリスト <../../.agents/agent-onboarding.md>`__ を参照。

.. list-table::
   :header-rows: 1

   * - ランタイム
     - モジュール
   * - claude-code
     - tools.agent_runner.adapters.claude_code
   * - devin
     - tools.agent_runner.adapters.devin
   * - pi
     - tools.agent_runner.adapters.pi
   * - codex
     - tools.agent_runner.adapters.codex
   * - cursor
     - tools.agent_runner.adapters.cursor
   * - agy
     - tools.agent_runner.adapters.agy
   * - muse
     - tools.agent_runner.adapters.muse

agy の起動・出力検査・スキル指定と制約は `agy ランタイム <runtimes/agy.rst>`_ を参照。
Muse Code の起動・最終応答の判定・使用量と制約は `muse ランタイム <runtimes/muse.rst>`_ を参照。

型は ``tools.agent_runner.adapters`` で定義する。

.. code-block:: python

   class Adapter(Protocol):
       capabilities: Capabilities

       def prepare(self, context: AdapterContext) -> LaunchSpec: ...
       def collect(self, context: AdapterContext,
                   stdout_path: Path, stderr_path: Path) -> AdapterOutcome: ...

``Capabilities(noninteractive=True, stdin=True)``
  両方が literal True の場合だけ起動する。
  機能宣言はランタイム担当が実機で確かめる。対話への代替は不可。

``AdapterContext(request, agent, role, work_dir, receipt_path, environment=None, response_sink=...)``
  request は現在の識別情報と依頼、agent/role は有効な設定。
  receipt_path は attempt 領域の新規ファイル。
  スキル・追加引数・モデル・effort・承認設定を実際の CLI に適用するのは adapter の責務。
  ``AdapterContext`` 自体は不変で、adapter は試行ごとに用意される可変の ``response_sink: ResponseSink`` に診断用の値を書く。

``ResponseSink(text=None, error=None, json_reason=None)``
  ``text`` はランタイムの規則で選んだ最終応答の本文（``str | None``）で、境界を確定した時点で payload や Receipt を作る前に書く。
  ``error`` は結果を作れなかった理由（``ResponseError | None``）で、``response_missing`` / ``json_object`` / ``response_empty`` / ``response_not_completed`` のいずれかを使う。
  ``json_reason`` は ``error`` が ``json_object`` のときの補足（``JsonReason | None``）で、runner は ``ResultError.detail`` に記録する。
  本文を取得できた場合は、認証・承認待ちなどで早期に戻るときも ``text`` に書くが、診断の有無で ``AdapterOutcome`` の返し方や判定は変えない。

``json_result.json_object_reason(text, *, first)``
  ``first=True`` は ``first_json_object``、``first=False`` は ``json_object`` と同じ規則で走査し、取り出せない理由（``JsonReason``）を返す。
  取り出せる場合は ``None`` を返し、adapter は結果を取り出せなかったときだけこの関数を呼ぶ。
  戻り値は理由の分類であり、位置は報告せず、既存の先頭・最後の選択や壊れた候補の扱いは変えない。
  先頭選択と最後選択を使い分ける理由、空の object や配列の扱い、抽出規則を変更するときの手順は
  `JSON 結果の抽出規則 <json-results.rst>`__ を参照。

  - ``no_candidate``: 候補が無い（``first=True`` で空の object しか無い場合を含む）。
  - ``malformed_candidate``: object の候補を JSON として読めない。
  - ``malformed_container``: object の候補を含む配列や object に似た囲いが壊れている。
  - ``not_object``: ``first=False`` で、本文全体が有効な JSON だが object ではない。

``LaunchSpec(argv: tuple[str, ...], stdin: bytes, env: dict[str, str] = {})``
  プロンプトは stdin または request ファイルで渡す。argv に埋め込まない。
  シェルは使用しない。env は明示的な追加だけ。
  入れ子の深さ（下の「入れ子の深さ」）と Git routing の除外は runner が強制する。

``AdapterOutcome(receipt=None, identity=Identity(), state=None, reported_state=None, denied_tools=[], collection_diagnostic=None)``
  collect は CLI イベント・終了情報を解釈し、receipt と実測の identity を返す。
  receipt ファイルを使わず、CLI 出力から抽出した Receipt を返すことも可能。
  状態だけの success は受け入れない。
  認証・承認待ちを state として返せるため、receipt が無い失敗も分類できる。
  receipt ファイルがある場合は、その内容も runner が独立に検証する。
  reported_state は、adapter 自身の後段の検査で state を置き換えた場合の元の観測値。
  State または null（既定）で、State 以外の値は無視する。
  参考記録に限り、runner の state 判定や fallback の判断には使わない。
  denied_tools は試行中に拒否を観測したツール名の一覧（既定は空）。
  reported_state と同じく参考記録に限り、runner の state 判定や fallback の判断には使わない。
  collection_diagnostic は collector が付ける有限分類の診断（既定は null）。
  ``token_usage`` は試行のトークン数を表す ``TokenUsage``（既定は ``not_supported``）。
  現在は Claude Code の最後の ``result`` の ``modelUsage``、Pi の assistant の ``message_end``、
  Devin の ``export.json`` の ``final_metrics``、Muse Code の ``run.usage`` の ``payload.models`` から読む。
  記録する数は、これらの欄でランタイムが報告した使用量の合計で、
  その欄で報告されなかった呼び出しの分は含まない。
  Claude Code は ``modelUsage``（モデルごとの合計。主ループのほか、サブエージェントと compaction の呼び出しを含む）を
  全モデルについて合計する。
  Pi は assistant の ``message_end`` の ``usage`` を、出力にある分だけ合計する。途中で止まった試行も、
  止まるまでに出力された分を記録する。
  Muse Code は対象の実行に対応する ``run.usage`` が 1 件のとき、モデル別の入力・出力・キャッシュ読み出しを合計する。
  キャッシュ書き込みは ``null`` で記録する。詳細は `Muse ランタイムの説明 <runtimes/muse.rst>`__ を参照。
  読む欄が無いか、数として読めない値がある試行は ``not_reported`` にする。
  どのランタイムでも、入力・出力がどちらも 0 の値は計測済みにせず ``not_reported`` にする。
  読み取りや検証に失敗しても、receipt・payload の採否、state や fallback は変えない。

``CollectionDiagnostic(reason=None, terminal=...)``
  reason は collector が最初に拒否した検査の有限分類（成功時は null）、
  terminal は生出力が宣言した終端 status の有限分類。
  どちらも ``tools.agent_runner.models`` の Literal で定義した固定値だけで、
  例外文・入力本文・stdout/stderr の本文・result.error の本文・JSON 断片を値にしない。
  terminal は拒否の後に診断目的だけで観測する宣言であり、検証済みの成功ではない。
  診断の形が不正な場合はその診断だけを落とし、receipt・state・payload の採否は変えない。
  有効な診断に ``reason`` があれば、結果の診断を付ける試行では ``collection`` の ``detail`` にも記録する。
  参考記録に限り、runner の state 判定や fallback の判断には使わない。
  記録に無い場合は null として読む。

``Identity``
  model / provider / effort / session_id / cli_version は実測値または null。
  skill_versions は実際に読み込んだスキルの版の map。
  要求した設定を実測値としてコピーしない。未観測の項目は null / 空 map。
  collect はローカルの出力解析だけを行い、プロセスを起動したり無期限に待ったりしない。

最終応答の保存
--------------

runner は、結果の ``payload`` とは別に、JSON の抽出前の ``ResponseSink.text`` を保存する。
``json`` と ``text`` のどちらの役割でも、説明を含む最終応答を切り詰めずに残す。
試行の成功・失敗や本文の大きさでは除かない。ループやスキルが試行の作業領域を片付けた後も読める。

``Attempt.response_record``
  起動した試行の保存結果を示す ``ResponseRecord | None``。
  ``state`` は ``saved`` / ``skipped`` / ``failed``、``reason`` は以下の分類または ``null``。
  ``path`` は ``saved`` のときだけ保存ファイルのパスで、それ以外は ``null``。
  起動前に終わった試行（準備の失敗・``unsupported``・起動前の中断など）や、この欄が無い古い記録では ``null`` として読む。
  CLI の ``result.json`` や、呼び出し元が ``Attempt`` を保存する記録に残る。
  理由に例外のメッセージや本文は含めない。保存・判定・片付けの失敗は、試行の ``state``・``payload``・fallback の判断・バッチの ``state`` を変えない。

保存の判定は、起動した試行ごとに次の順で行い、最初に該当した理由を記録する。

#. ``stop_confirmed`` が偽なら ``skipped`` / ``stop_unconfirmed``。
#. ``sensitive_paths`` が空でないなら ``skipped`` / ``sensitive``。
#. 次の条件をすべて満たさなければ ``skipped`` / ``no_response``。

   - ``ProcessResult.state`` が ``None`` かつ ``exit_code`` が ``0``（runner の監督結果が正常終了）。
   - ``ResponseSink.error`` が ``None`` または ``json_object``（完了した本文から JSON を抽出できなかった場合）。
   - ``collection_diagnostic.reason`` が無いか、最終応答を確かめた後の拒否 ``invalid_response`` / ``receipt_present`` / ``receipt_unavailable`` のいずれか。
   - ``ResponseSink.text`` が文字列で、空文字列でも空白だけでもない。

#. runner の checkout の雛形（``.devcontainer/agent-runner.toml``）に ``agent_id`` と ``runtime`` の組が無ければ ``skipped`` / ``not_in_template``。雛形を読めなければ ``failed`` / ``template_unreadable``。
#. 全試行で runner が把握した秘密（環境から読んだ値や adapter が追加した値）を本文・参照から安全に伏せられなければ ``failed`` / ``redaction_failed``。例えば、重なった秘密をすべて伏せられたか確かめられないときが該当する。

``保存先``
  ``<ワークスペースの main worktree>/tmp/agents/agent-runner-responses/<YYYY-MM-DD>/<run_id>.<request_id>.attempt-<n>.json``。
  runner のモジュールの置き場所から、``agent_tmp.py root`` と同じ規則で main worktree を解決する。
  Git の common dir の名前が ``.git`` で、その親が ``git rev-parse --show-toplevel`` の結果と一致することを確かめる。
  feature worktree から実行しても親の main worktree に書く。
  ``tmp/agents`` が Git に無視されていることを確かめ、シンボリックリンクで別の場所へ転送されるパスは使わない。
  日付は保存時点の UTC、``run_id`` と ``request_id`` は runner が生成する UUID v4 の 32 桁の 16 進文字列で、同時実行でも名前が衝突しない。
  保存先と日付のディレクトリは 0700、ファイルは 0600。
  保存先を解決・検証できない場合や、保存先・日付のディレクトリがシンボリックリンクまたはディレクトリ以外の場合は、書かずに ``failed`` / ``store_unavailable`` とする。
  同じ日付のディレクトリの一時ファイルに書いて ``fsync`` し、``os.replace`` で配置する。
  容量不足や UTF-8 に変換できない本文などで書き込めなければ、一時ファイルがあれば削除し、``failed`` / ``write_failed`` とする。
  書けたときは ``saved`` とする。runner が知らない秘密や私的な内容は残りうるので、保存先は私的なデータとして扱う。

``run_workflow(..., references: Sequence[str] = ())``
  呼び出し元が構造として持つ対象の PR・Issue を、``https://github.com/<owner>/<repo>/pull/<number>`` または ``https://github.com/<owner>/<repo>/issues/<number>`` の形で渡すキーワード引数。
  番号は先頭に 0 を付けない正の整数。文字列を直接渡した場合や、要素がこの形式に合わない場合は、作業領域を作る前に ``RunnerError`` で拒否する。
  保存する ``subject_references`` にだけ使い、依頼文や結果の判定には使わない。
  レビュー修正ループの ``loop.py`` のレビュアー起動、review-fix-planning の ``run_roles.py``、review-verify の ``dispatch.py`` の fix-check が対象 PR をこの引数で渡す。
  fix-check は確認済み一覧の ``pr`` からリポジトリと番号を取得できないときは渡さない。

``run_workflow(..., response_store: Path | None = None)``
  保存と片付けの対象を差し替えるキーワード引数。``None`` なら上記の既定の保存先を使う。
  テストでは ``tmp_path`` を渡して実際の保存先を使わずに検証できる。

保存する形式は 1 試行につき 1 ファイルの JSON object。

.. list-table::
   :header-rows: 1

   * - キー
     - 中身
   * - ``schema_version``
     - ``1``。
   * - ``saved_at``
     - 保存時刻。UTC の ISO 8601 で秒まで、末尾に ``Z`` が付く。
   * - ``run_id`` / ``request_id`` / ``attempt``
     - 試行の識別情報。``attempt`` は 1 から始まる試行番号。
   * - ``workflow`` / ``role`` / ``agent_id`` / ``runtime`` / ``result_shape``
     - 依頼の識別情報。
   * - ``state``
     - 試行の最終状態（``Attempt.state``）。
   * - ``subject_references``
     - 呼び出し元が ``references`` で渡した対象の参照を伏せ字にした文字列の配列。件数の上限は設けない。
   * - ``prompt_references``
     - 依頼文から取り出した参照を伏せ字にした文字列の配列。件数の上限は設けない。
   * - ``response``
     - 伏せ字にした最終応答の全文。JSON を取り出す前の、説明を含む本文を切り詰めずに残す。
   * - ``response_length``
     - 伏せ字にした後の UTF-8 のバイト数。

``prompt_references``
  呼び出し元の依頼文から次の参照だけを取り出し、重複を除いて出現順に並べる。
  runner が前置する作業範囲の指示は対象にせず、依頼文の全文も保存しない。
  構造で渡された ``subject_references`` を補うための欄であり、依頼の対象を特定するときはこの欄だけに頼らない。

  - GitHub の Issue・PR の URL（``https://github.com/<owner>/<repo>/issues/<number>`` または ``https://github.com/<owner>/<repo>/pull/<number>``。後続の ``#...``・``?...``・``/files`` などは落とす）。
  - ``<owner>/<repo>#<number>``。
  - ``#<number>``。``#1155-feat/...`` のようなレビューディレクトリ名の一部も含む。直前の文字が ASCII の数字・``&``・``#`` のときは取り出さない（例: 文字参照 ``&#123;``）。英字・かな・漢字の直後は取り出す。

``保持と片付け``
  保持期間は 30 日。runner は、上の保存条件 1〜4 を通った試行があるバッチでのみ保存先を解決し、バッチの保存判定後に 1 回、保存先を検証してから片付ける。
  既定の保存先を解決できない場合や検証に通らない場合、保存先がまだ無い場合は何もしない。保存先の外は見ない。
  保存先直下の、名前が ``YYYY-MM-DD`` の実在する UTC の日付で、シンボリックリンクではないディレクトリのうち、今日（UTC）から 30 日より前のものだけを対象にする。
  その中の通常ファイル（シンボリックリンクを除く）で、次の照合により runner が書いたと確認できるものだけを ``unlink`` する。

  - ファイル名が ``<32 桁の 16 進文字列>.<32 桁の 16 進文字列>.attempt-<試行番号>.json`` の形である。
  - JSON object として読め、``schema_version`` が ``1`` で、``run_id``・``request_id``・``attempt`` がファイル名と一致する。
  - ``saved_at`` の UTC の日付がディレクトリ名と一致する。

  照合できないファイル、読めないファイル、異常終了で残った一時ファイルなど別の名前のファイルは消さない。
  空になった日付のディレクトリだけを ``rmdir`` し、保存先自体は残す。
  同時実行で先に消された場合などの ``OSError``（``FileNotFoundError`` を含む）は無視する。
  片付けの失敗は ``response_record`` にも影響しない。
  この保存先はセッションディレクトリではなく、``agent_tmp.py rm`` の対象外。人もエージェントも手で消さない。

request と receipt
------------------

``tools.agent_runner.models`` の Pydantic モデルを使う。
全モデルは未知キー禁止、型の暗黙変換禁止、非有限数禁止。

Request の JSON フィールド:

- schema_version: 1
- run_id / request_id / agent_id / role: 識別子
- work_dir: 専用 worktree の絶対パス
- prompt: 作業範囲の指示（呼び出し側が許可した例外の列挙を含む）を加えた依頼
- deadline_seconds: 残り時間
- result_shape: json または text

Receipt の JSON フィールド:

- schema_version: 1
- run_id / request_id / agent_id / role: Request と全一致する値
- status: success / awaiting_authentication / awaiting_approval / response_failed / interrupted
- payload: JSON object または string または null

成功時は role の result_shape と payload の型・非空を確認する。
識別欄が一致し、payload がこの確認に通った場合だけ、Python API の ``payload_check`` が指定されていれば呼ぶ。
``True`` 以外を返すか例外を出したら invalid_result とする（明示 fallback の次の候補に進む）。
途中 JSON、古い ID、他の agent/role、未知版・キー、不正な payload は invalid_result。
ファイルは準備時に存在してはいけない。symlink の receipt も拒否する。
receipt は停止確認後に読む。リンク・特殊ファイル・16 MiB を超えるファイルを
adapter が読む前に拒否する。停止未確認なら収集・書き換え自体を行わない。
終了コード 0 だけでは成功にしない。非ゼロ終了で success receipt があっても失敗。
非ゼロ終了に receipt が無い場合も response_failed とし、明示的な認証/承認待ちの診断を優先する。
内容の意味（例えばレビュー指摘の正しさ）の検証は各 workflow の利用側が担う。

結果
----

Python API は BatchResult を返す。CLI は result.json と短い JSON summary を保存・表示する。
summary は run_id / state / artifact_dir / result_path / after_run。
after_run は後処理ごとの index / state / exit_code / stop_confirmed / stdout_path / stderr_path の配列で、
後処理が無ければ空。引数の値は出さない。

BatchResult
  schema_version / run_id / state / assignments / results / outside_changes /
  unprotected_changes / checkout_audit / elapsed_seconds / artifact_dir。
  assignments は self を含む有効な一次担当。成功・失敗混在は partial_success。
  state は success / self / partial_success / failed。
  outside_changes・unprotected_changes・checkout_audit は下の「期限と保持」の監査の結果。

Result
  request_id / role / requested_agent / actual_agent / state / attempts / fallback_exhausted。
  attempts には明示 fallback を含む実際の起動順が残る。

Attempt
  agent_id / state / reported_state / identity / exit_code / elapsed_seconds / stop_confirmed /
  work_dir / stdout_path / stderr_path / request_path / sensitive_paths / payload / denied_tools /
  collection_diagnostic / preparation_diagnostic / result_diagnostic / response_record / token_usage。
  response_record の詳細は「最終応答の保存」の節。
  sensitive_paths は、停止未確認または安全な redact ができず、秘密が残る可能性のある
  receipt やランタイムの既知保持物（Devin の ``export.json`` など）のパス。
  プロセス作成前の unsupported などでは path が null の場合がある。
  reported_state は、adapter の後段の検査や runner の終了コード・期限などの検査で
  state が置き換わる前の観測値（State または null、既定は null）。有効な adapter.reported_state、
  無ければ adapter の success 以外の state、無ければ receipt.status、無ければ adapter.state
  （null または success）の順に採る。起動前の失敗、停止未確認や Devin の export を redact できず
  収集しない場合、収集が例外で中断した場合、adapter が許されない state を返した場合は null。
  receipt のモデル検証後に、識別情報の照合や payload の形・payload_check で却下されても観測値は残る。
  参考記録に限り、state 判定や fallback の判断には使わない。
  denied_tools は adapter が拒否を観測したツール名の一覧（既定は空）。
  文字列の要素だけを残し、payload と同じ redact を通す。判定が失敗でも観測した拒否は残るが、
  収集の前に失敗した試行は空。参考記録に限り、state 判定や fallback の判断には使わない。
  denied_tools の無い古い記録は空として読む。
  collection_diagnostic は collector が付ける有限分類の診断（既定は null）。
  reason が最初に拒否した検査、terminal が生出力の終端 status の宣言を表す。
  runner は診断の形が不正ならその診断だけを落とし、state や payload の採否を変えない。
  参考記録に限り、state 判定や fallback の判断には使わない。
  collection_diagnostic の無い古い記録は null として読む。
  ``token_usage`` は試行ごとの参考記録。fallback で別の担当を起動した場合も試行ごとに残す。
  収集後の検査で失敗しても取得済みの値は残り、この項目が無い古い記録は ``null`` として読む。

``TokenUsage`` の計測値は 0 以上の整数。``input_tokens`` はキャッシュの読み出し・書き込みを含む入力の合計、
``output_tokens`` は出力の合計。入力の内訳である ``cache_read_tokens`` と ``cache_write_tokens`` は、
値が分からなければ ``null`` になる。未計測の場合は 4 つの数がすべて ``null`` になり、
``unmeasured_reason`` に次のいずれかを記録する。

- ``not_supported``: adapter がトークン数を読まない。ランタイムがトークン数を出さないという意味ではない。
- ``not_reported``: adapter は出力を読んだが、計測に必要な値が無いか、形式が合わなかった。
- ``not_collected``: 起動の失敗、停止未確認、Devin の export の秘匿処理の失敗などで、
  runner がトークン数を収集できなかった。

Attempt / Result の state は success / self / unsupported / launch_failed /
awaiting_authentication / awaiting_approval / response_failed / missing_result /
invalid_result / timed_out / interrupted。
``stop_confirmed = false`` は停止未確認を示す。成功にせず、fallback も開始しない。
ログ・worktree は残し、パスを報告する。

結果を受け取れなかった試行の診断
--------------------------------

``Attempt.result_diagnostic`` は ``ResultDiagnostic | None`` で、古い記録に欄が無ければ ``null`` として読む。
最終の ``state`` が ``response_failed`` / ``invalid_result`` / ``missing_result`` の試行だけに付けるが、``preparation_diagnostic`` の対象となる準備の失敗には付けない。
起動前から receipt がある場合や、終了コード・停止確認・秘密を伏せる処理で失敗した場合も、上記の状態なら対象になる。
この診断は参考記録であり、``state``・fallback・結果の採否の判断には使わない。

``ResultDiagnostic`` の欄:

- ``response: str | None``: adapter が選んだ最終応答の本文を、秘密を伏せてから上限まで残す。
- ``response_length: int | None``: 秘密を伏せた後、切り詰める前の UTF-8 バイト数で、本文が無ければ ``null``。
- ``response_truncated: bool``: 本文を切り詰めた場合に ``true``（既定は ``false``）。
- ``errors: list[ResultError]``: 実施した検査のうち落ちたものを検出順に記録する。
- ``payload_check: PayloadCheckDiagnostic | None``: 呼び出し側の検査の拒否または未実施の内訳で、記録が無ければ ``null``。

``ResultError`` は検査の分類 ``check: ResultCheck`` と、任意の ``field: str | None``、``detail: str | None`` を持つ。
receipt の識別欄の照合と payload の型・非空の検査は独立で、該当するエラーを両方とも記録する。
不正な receipt ファイルのモデル検証で止まった場合は adapter を呼ばず、``response`` は ``null`` になる。
停止を確認できず ``response_failed`` になった場合は収集せず、``stop_unconfirmed`` の 1 件だけで ``response`` は ``null`` になる。

``ResultCheck`` の値と意味:

- ``adapter_state``: adapter が許されない ``state`` を返した。
- ``collect_exception``: 収集中の例外で、``detail`` に例外の型名だけを入れる。
- ``receipt_invalid``: receipt のモデル検証で落ちた検査ごとに、``field`` に ``loc`` を ``.`` でつないだ位置、``detail`` に ``type`` を入れる。
- ``receipt_missing``: receipt を得られなかった（例: ファイルが無く、adapter も返さなかった）。
- ``receipt_preexisting``: 起動前の確認で receipt のパスに既存ファイルなどがあるか、シンボリックリンクだった。
- ``receipt_mismatch``: receipt の識別欄が Request と一致せず、``field`` に異なる欄の名前を入れる。
- ``payload_empty``: success の receipt で payload が ``null``、空の object、または空白だけか空の文字列だった。
- ``payload_shape``: payload が ``result_shape`` に対応する型（json は object、text は文字列）でなかった。
- ``payload_check``: 呼び出し側の検査が ``True`` を返さなかったか、例外を送出した。
- ``response_missing``: adapter が最終応答を見つけられなかった。
- ``json_object``: 最終応答から JSON object を取り出せず、理由があれば ``detail`` に入れる。
- ``response_empty``: text を求めたときに最終応答が空か空白だけだった。
- ``response_not_completed``: 最終応答は取得できたが、ランタイムの完了条件が満たされなかった。
- ``exit_code``: 終了コードが 0 でなく、``detail`` にその値の文字列表現を入れる（取得できなければ ``"None"``）。
- ``process_state``: プロセスの監視が ``response_failed`` を返した（例: 出力の読み取りに失敗した）。
- ``collection``: collector の検査で拒否され、``detail`` に ``CollectionDiagnostic.reason`` を入れる。
- ``stop_unconfirmed``: プロセスの停止を確認できず、収集しなかった。
- ``redaction_failed``: receipt、Devin の export、または結果の診断から秘密を安全に伏せられなかった。

診断には例外のメッセージや Pydantic の ``input``・``msg`` を入れない。

呼び出し側は、失敗した ``Attempt`` の ``agent_id`` で担当を確かめ、``result_diagnostic.errors`` で落ちた検査を、``result_diagnostic.response`` で秘密を伏せた原文を読む。
ログのパス（``stdout_path``・``stderr_path``）や ``sensitive_paths`` も確認し、秘密が残る可能性のあるファイルの内容は転載しない。
形式の不備は `.agents/recoverable-failures.md <../../.agents/recoverable-failures.md>`_ の「形式の不備の補正と再依頼」に従い、値が根拠から一意に決まれば A（根拠による補正）で正規の検査に戻す。
根拠が足りないか内容の追加・変更が必要なら、B（原因を伝えた再依頼）で全検査エラー、求める形式、原文またはその保存先、再利用できる成果を伝える。
試行の ``state`` や終了コードだけを根拠に作業全体を終えない。

期限と保持
----------

同時実行数は assignment 単位。role の期限は実行枠を得た時点から数え、
worktree の準備と明示 fallback を含む。準備の git checkout と hook/filter も
非同期の監督下で実行し、期限・中断で停止する。準備ログは worktree.stdout.log /
worktree.stderr.log とし、不完全な worktree も保持する。
プロセスの停止確認に必要な猶予は期限を超えることがある。
trusted adapter の prepare/collect は同期処理なので、短いローカル処理だけに限定する。
SIGINT は共有 cancel event をセットし、所有するプロセスを停止して結果を保存する。

試行ごとの監督プロセスが Linux の独立 process group を保持し、元の CLI の
終了状態を標準出力とは別の制御 channel で返す。終了コードは監督プロセスではなく
元の CLI の実測値である。監督プロセスは子孫の停止処理が終わるまで残る。
/proc の PID/starttime により、通常の子孫と観測済みの setsid 子孫を
TERM → KILL で止め、停止を確認する。
数値の PGID だけで所有とみなさず、元の leader / 観測済み group member の
PID/starttime が一致する場合だけ追加の group member を観測する。
所有を確定できないときは無関係な PID へ signal を送らず、停止未確認とする。
終了した leader が残した子孫も停止する。zombie は実行中として数えない。
これは sandbox ではなく、観測を逃れる悪意ある二重 fork/setsid の封じ込めは保証しない。
停止未確認・失敗・成功を問わず、ログと worktree を自動では削除しない。

runner の後片付けは、担当が起動した、ほかのプロセスと共有するバックグラウンドの
プロセス（Devin の daemon など）も、担当の子孫として止める。それに相乗りしていた
ほかのセッション（別の runner の担当、利用者が対話で起動した CLI）も落ちる。
``stop_confirmed`` の条件は変えない。ランタイムごとの有無と観測の記録は
``runtimes/<name>.rst`` の「共有のバックグラウンドのプロセス」の節にある。
観測をやり直すときは、probe（``tools.agent_runner.evals.issue_1071_probe``）で
runner の CLI を包んで起動する。引数と出力の詳細は probe の docstring にある。
起動の例:

.. code-block:: bash

   uv run --project tools/devenv --no-sync python -m tools.agent_runner.evals.issue_1071_probe \
     --output <JSON のパス> [--interval 0.01] [--linger 3] [--watch-exe <basename>]... \
     -- run --workflow <workflow> --repository <repository> \
     --prompt-file <prompt> --assign inspect=<agent>

監査は開始前から登録されていた checkout の HEAD・index・tracked ファイル・
非 ignored untracked ファイルの内容を比較する。initialized submodule も含む。
Gitignored 資源、symlink の参照先、Git 外の任意のディレクトリ、実行中に登録された
checkout（runner の試行を含む）は監査範囲外。
外部セッションによる変更と委譲先による変更の因果までは断定しない。

runner は、渡された repository の checkout（対象）を保護する。main worktree
（``git worktree list`` の先頭。ワークスペースなら親の main worktree、プロジェクトなら
登録された clone）は、対象と異なるときは監査しない。repository に自身の checkout が無い
（bare repository など）ときは、登録されたすべての checkout を保護する。checkout_audit は
観測ごとに path / kind / reason / locked / prunable / protected / target を返す。
target は識別した対象の所見だけ真。kind は次のどれか。

- unavailable_before: 開始前から監査できず、終了後も登録が残っている（保護対象は登録の有無にかかわらずこれ）
- unavailable_after: 終了後に読めず、登録は残っている（または登録を一覧できない）
- content_changed: 内容が変わった（開始前に無かったパスが現れた場合を含む）
- removed: 開始前または終了後に読めず、登録も無くなった（``git worktree remove`` などで回収された）

head_moved は古い記録を読むために kind の値として残るが、監査は新しく出さない。
実行中に変更して元に戻した行為の帰属は前後の観測から保証できない。

保護対象でない登録のパスのエントリが開始前に無いときは、指紋の代わりに開始前に無いと記録する。
終了後もパスが無ければ、その登録は所見に出さない。開始後にパスが現れたときは、読めれば
content_changed、読めなければ unavailable_after（登録も消えていれば removed）とする。

outside_changes は、識別した対象以外の監査できない登録（unavailable_before・unavailable_after）
のパス。unprotected_changes は非 blocking な観測の集合で、対象とそれ以外の checkout の内容の変化・
回収と、対象自身の監査の失敗を含む。前者の多くはほかのセッションの worktree が読めなくなった
（接続の破損・回収の途中など）ものである。
どちらも警告として返し、runner の処理自体は止めない。
厳密な利用側（issue-to-pr の implement_task・review_spec、review-verify の dispatch の accept、
review-fix-planning の run_roles）は outside_changes があれば受け取らず、
unprotected_changes は理由にしない。判定は ``workspace.blocks_acceptance`` の 1 か所にある。
protected の無い古い checkout_audit は保護として読み、target の無い古い記録は対象以外として読む
（古い unavailable_* の記録は受け取りを止める側になる）。unprotected_changes の無い古い結果は
空として読む。

厳密な利用側は起動前に ``workspace.require_auditable_checkouts`` で全登録の指紋を取る。
パスのエントリが無い保護対象でない登録は、待たずに不在として記録し、起動を拒否しない。
保護対象でない登録の指紋を取れないときは、登録の一覧を上限 30 秒まで読み直し、
登録が消えたもの（ほかのセッションの ``git worktree remove`` の途中）は起動前から
存在しなかったものとして対象から外す。登録が残るもの、登録を一覧できないものは、
これまでどおり起動を拒否する。対象が分からないときは、保護対象の失敗は待たずに拒否する。
識別した対象自身の失敗は起動を拒否せず、回収待ちの対象からも外し、
unavailable_before（target: true）として記録して続ける。

環境変数は agent.env の名前だけ引き継ぎ、PATH が無ければ os.defpath を使う。
PATH を引き継ぐとき、runner を動かす venv（起動時の環境の ``VIRTUAL_ENV``）の ``bin`` と
一致する項目は外し、ほかの項目と順序は保つ。``VIRTUAL_ENV`` が無ければ PATH は変えない。
これは、``uv run --project`` で起動した runner の venv の実行ファイルを、``.venv`` の無い
worktree の担当が黙って使わないようにするためである。
引き継ぐ値は runner プロセスの起動時環境から読み、
起動後に os.environ へ加えた変更は渡さない。
SECRET / TOKEN / CREDENTIAL / PASSWORD / API_KEY を含む名前の環境値を
stdout/stderr・返す payload/identity から redact する。
チャンク境界をまたぐ値も対象。停止確認後に retained receipt も JSON の成否によらず
ストリーミングで redact して置き換える。同様に、receipt と同じ attempt 領域に
ランタイムが書く既知の保持物（例: Devin の ``export.json``）も、収集の前に
同じ redact 経路で置き換える。安全に置き換えられない場合、または停止未確認の
あいだはそのファイルを読み書きせず sensitive_paths に残し、成功として返さない。
そのパスの内容をログやレビュー資料へ転載しない。
意図的に保存する prompt は資格情報を含めないこと。

結果の診断では、全試行で把握した秘密をまとめ、全試行が終わってから ``response``・``field``・``detail``・``payload_check.exception_type``・``payload_check.problems`` の文字列を伏せる。
既知の秘密の値に完全一致する範囲と、JSON のエスケープで表された同じ値（混在やサロゲートの組を含む）に一致する範囲を、置き換え前の文字列から求める。
一致する範囲が重なる場合はまとめて ``[REDACTED]`` に置き換える。
置き換え前の診断文字列にすでに ``[REDACTED]`` があり、秘密の出現範囲が重なり得る場合は、stdout のストリーム処理で秘密の一部だけが伏せられた可能性があるため、伏せる処理の失敗として扱う。
重なりの判定には元の値と JSON でエスケープした形（ASCII に限定する場合としない場合）を使う。
異なる形の一方が他方を含む場合や、一方の末尾が他方の先頭と部分的に一致する場合を対象とする。
同じ形でも、値全体より短い先頭部分と末尾部分が一致すれば、繰り返し現れたときに重なり得ると判断する。
本文が正しい JSON であることを前提とせず、改行や日本語などの内容を補正しない。
伏せた後に ``response`` は UTF-8 の先頭 128 KiB（131,072 バイト）以内で文字の境界まで、ほかの文字列は先頭 1,000 文字までを残す。
伏せる処理に失敗した場合は、本文と補足文字列を ``null``、``problems`` を空の一覧にし、有限の分類値を残して ``redaction_failed`` を追加する。
receipt や Devin の export を安全に伏せられない場合も ``response`` は ``null`` とし、``redaction_failed`` を記録する。
伏せる前の本文は ``BatchResult`` に含めない。
JSON エスケープ以外の変形・エンコード（base64 など）や、名前から秘密と判別できない値までは自動で検出できない。

入れ子の深さ
------------

- 深度は controller が 0、子が 1、孫が 2。
  ``tools.agent_runner.config.MAX_DEPTH``（2）に達した担当は runner を起動できない。
- ``AGENT_RUNNER_DEPTH`` が未設定・空なら深度 0（controller）として扱う。
- runner は担当に呼び出し元の深度 + 1 を付け、adapter の ``LaunchSpec.env``・
  ``agents.<agent_id>.env``・API の ``environment`` の値より優先する。
  これらの設定から子の深度を下げることはできない。
- CLI の ``run`` と ``run_workflow`` は深度 0・1 のときだけ起動する。
  深度 2 以上（``MAX_DEPTH`` 以上）、ASCII の数字以外を含む値、整数変換の桁数上限を超える値は、
  出力先・worktree を作る前に ``nested_invocation`` で拒否する。
  CLI の ``run`` は設定を読む前に深度を検査する。
- CLI の ``check``・``list`` は担当を起動しないので、
  ``AGENT_RUNNER_DEPTH`` の値（未設定・数字以外を含む）にかかわらず使える。
- 後処理には ``MAX_DEPTH`` を付ける（後処理の節を参照）。
- 担当のプロセスが自分で変数を外す・書き換えることは防がない（sandbox ではない）。

中断後の停止確認
----------------

``run_workflow`` は出力先を作った直後、worktree 作成や担当の CLI を起動する前に
``runner.json`` を書く。中身は ``{"schema_version": 1, "run_id": ..., "owner": {...}}``。
``owner`` は、runner を呼んだプロセスの ``boot_id``、``pid_namespace``、``pid``、
``starttime``（``/proc/<pid>/stat`` の 22 番目の項目）を持つ。既存の記録は上書きせず、
書けなければ ``RunnerError("output_io")`` を送出し、試行を起動しない。

``git worktree add`` と担当の CLI には ``AGENT_RUNNER_RUNS`` を渡す。引き継ぐ値が空か未設定なら
自分の run ID だけを設定し、入れ子の run では引き継いだ値の後ろに ``:`` と自分の run ID を足す。
adapter の ``LaunchSpec.env`` ではこの値を上書きできない。親を失った子や孫も、
この値を引き継いでいれば元の run のプロセスとして見つけられる。

``tools.agent_runner.liveness.check_stopped`` は、まず ``runner.json`` を読み、無ければ
呼び出し側が記録した ``owner`` を使う。出力先がディレクトリでないかシンボリックリンクの場合、
刻印を読めない場合、両方の刻印が食い違うかどちらも無い場合は ``unknown`` を返す。
今の ``boot_id`` を読めなければ ``OSError`` を送出する。呼び出し側は停止を確認できなかったものとして扱う。
起動時の ``boot_id`` が変わっていれば ``stopped``（``boot_changed``）、同じ起動でも PID 名前空間が
違えば ``unknown`` を返す。PID と ``starttime`` が一致する持ち主がまだ生きていれば ``running``。
持ち主が止まり、``runner.json`` が無ければ、子を起動した記録がないときは ``stopped``
（``not_launched``）、起動した記録がある（``launched=True``）ときは ``unknown`` を返す。

持ち主が止まっても ``runner.json`` がある場合は、``/proc`` で run ID が完全一致する
目印を探す。生きているプロセスが見つかれば ``running`` を返す。走査中に親が fork して終了した場合に
子を見落とさないよう、環境を確かめる前に消えたプロセスがあれば一覧を取り直し、PID と ``starttime`` の組で
未確認のプロセスを調べる。新たに見つかったプロセスでも、環境を確認できれば一覧は取り直さない。
実ユーザ ID が自分と同じプロセスの環境を権限エラーで読めないときに、``/proc/<pid>/exe`` のリンク先を
読もうとして ``FileNotFoundError`` になった場合は、終了途中ですでに環境を失ったものとして一覧を取り直す。
走査は最大 8 回で、上限まで毎回消えたプロセスがある場合や、実ユーザ ID が自分と同じ生きているプロセスの環境を
読めない場合は ``unknown`` を返す。該当するプロセスがいないと確認できれば ``stopped``（``no_live_process``）を返す。
ゾンビや終了済みのプロセス（状態 ``Z``・``X``）は生きているものとして数えない。
この確認はプロセスにシグナルを送らず、経過時間も停止の根拠にしない。
sandbox ではないため、環境変数を消して二重に fork した子孫や、ほかの PID 名前空間の
担当の停止は確認できない。

後処理
------

``after_run`` は、CLI の run が result.json を保存した後に、設定の順に起動する。
Python API の run_workflow は起動しない（result.json の保存が CLI の責務のため）。

- 各引数の中の ``{result}`` を result.json の絶対パスに置き換える。ほかの文字は置き換えない
- シェルを介さず、試行と同じ監督プロセス（独立 process group、期限、停止確認、ログの redact）で動かす。
  期限は 1 件 60 秒（``tools.agent_runner.hooks.AFTER_RUN_DEADLINE_SECONDS``）
- cwd は runner のある checkout の root（既定の雛形と同じ基準）
- 環境変数は runner の起動時の環境から ``GIT_*`` を除いたもの。``AGENT_RUNNER_DEPTH`` には
  ``MAX_DEPTH`` を付け、どの深度の run の後処理からも runner を起動させない
  （「入れ子の深さ」を参照）
- ログは artifact_dir の ``after-run-<番号>.stdout.log`` / ``after-run-<番号>.stderr.log``
- 失敗・期限切れでも、CLI の終了コードと result.json の state は変えない。結果は summary の after_run にだけ出す。
  state は success / failed / timed_out / interrupted / launch_failed / response_failed
- SIGINT で中断した run では起動せず、interrupted と報告する
- runner は後処理の中身（例えば pr-review の実行記録の形式）を知らない。
  雛形の workflow ``review`` は pr-review の ``review_run.py attach-runner --result {result}`` を呼ぶ

CLI と API
----------

.. code-block:: bash

   uv run --project tools/devenv python -m tools.agent_runner check
   uv run --project tools/devenv python -m tools.agent_runner list
   # 雛形の workflow は review・fix・issue だけなので、例の workflow audit を足した設定を作って --template で渡す
   d="$(mktemp -d)"
   cat .devcontainer/agent-runner.toml > "$d/audit.toml"
   cat >> "$d/audit.toml" <<'TOML'

   [workflows.audit.assignments.inspect]
   agents = ["claude-code_opus_xhigh"]
   TOML
   uv run --project tools/devenv python -m tools.agent_runner --template "$d/audit.toml" \
     run --workflow audit \
     --repository /path/to/repository --revision HEAD \
     --prompt-file /path/to/prompt.txt --concurrency 2 \
     --assign inspect=claude-code_opus_xhigh,devin_swe2_max --output-dir "$d/run" \
     --write-exception '/path/to/notes: the notes this run may write'

グローバルの --template はサブコマンドの前に置く。
output-dir は既存 directory/symlink を拒否する。省略時は /tmp 内の一意の directory。
``--write-exception`` は API の ``write_exceptions`` の 1 件にあたる。繰り返し指定でき、指定した順に並ぶ。
workflow のすべての役割に同じ例外が付く（役割ごとには分けない）。
値の条件と拒否は下の API の段落に従う（CLI では検査せず、run_workflow が拒否する）。
``-`` で始まる値は、argparse が別の引数をオプションと読むことがある（``--write-exception -x`` は invalid_input になる）ので、
``--write-exception=-x`` のように ``=`` でつないで書く。
値は CLI が標準出力に出す JSON（結果の要約・エラー）には出さないが、request.json のプロンプトには残る。
check/list はコマンドや環境変数の値を表示せず、設定と導入状態を JSON で返す。
ランタイムが未導入でも、設定自体が妥当なら check/list は終了コード 0。
run は同期で全依頼の終了・停止確認まで待つ。
終了コードは success/self=0、失敗/部分成功=1、設定/入力=2、SIGINT=130。

.. code-block:: python

   from tools.agent_runner import load_config, run_workflow

   # template は上の CLI の例で作った audit.toml のパス
   config = load_config(template, assignments={"inspect": ["devin_swe2_max"]}, workflow="audit")
   result = run_workflow(config, "audit", prompt, repository,
                         revision="HEAD", concurrency=2, output_dir=None, cancel=None)

API は既存 asyncio event loop 内からは呼ばない。
``write_exceptions`` は、呼び出し側が作業範囲の指示（``Work in this worktree only`` と ``writes=...``）への
例外として許可するものの列。runner は空でなければ、その 2 行の直後に見出しと ``- <値>`` の行を順に置くだけで、
内容を解釈・強制しない（sandbox ではない）。
例えば PR レビューの loop と review-fix-planning の self-review は、pr-review の helper が書く実行記録・保存先・保存ロックなどを、
review-verify の fix-check は一時ディレクトリ・再現用 worktree の登録などを渡す。
見出しは ``Caller-authorized exceptions to the rules above (only these; everything else stays forbidden):`` で、
一覧に無い書き込みは禁止と読まれる。プロンプトの本文にだけ書いた許可も禁止と読まれうるので、
例外を渡すときは、許可する書き込みをすべてこの一覧に並べる。

各値は、次の条件をすべて満たす文字列とする（実装は ``runner.py`` の ``_single_line``）。

- 空でない
- 前後に空白が無い。ここでの空白は ``str.strip()`` が取り除く Unicode の空白で、
  全角空白（U+3000）・NBSP（U+00A0）を含み、ゼロ幅文字などの Cf（U+200B など）は含まない
- ``str.splitlines()`` で 1 行になる（LF・CR・U+2028 などの改行類を含まない）
- Unicode の Cc（制御文字。タブ・NUL を含む）を含まない

行の途中の全角空白・NBSP と、Cf・Co（私用領域）・Cn（未割り当て）の文字は受け付ける。
Cf は前後にあっても受け付けるので、ゼロ幅文字 1 文字だけの値も通る（指示に空に見える行が 1 行増える）。
条件に合わない値と、列の代わりに文字列を 1 つそのまま渡した場合は、出力ディレクトリなど何も作る前に
RunnerError で拒否する（CLI では ``{"error": "invalid_input"}``、終了コード 2）。
列が空なら（CLI で ``--write-exception`` を付けなければ）、指示は従来と同じ文字列になる。

``payload_check`` は、成功した試行の payload が呼び出し側の期待する形かを確かめる ``Callable[[Payload], object] | None``（既定は ``None`` で、検査しない）。
例えば issue-to-pr の ``implement_task.py`` は、担当の結果が ``TaskResult`` に合うかを渡す。
戻り値が ``True`` そのものの場合だけ受理し、それ以外の戻り値や例外は通常 ``invalid_result`` になり、役割の期限の中で明示 fallback の次の候補を試す。

結果の診断を付ける場合、``PayloadCheckDiagnostic.outcome`` は次のように記録する。

- ``false``: 戻り値が ``False``。
- ``exception``: 例外を送出し、``exception_type`` に型名だけを残す。
- ``problems``: 戻り値が空でない list または tuple で要素がすべて文字列なら、``problems`` に全件を順に記録する。
- ``other``: そのほかの戻り値（``None``、数値、空の list など）。
- ``skipped``: 収集に入ったが、receipt の識別欄の一致や payload の形などの前提が成り立たず、指定された関数を呼ばなかった。

``True`` の場合や、関数を指定していない場合は、``PayloadCheckDiagnostic`` を付けない。
停止未確認の試行では呼ばれず、fallback も始めない。timed_out・interrupted の試行も fallback を始めない（上の扱いのまま）が、
止まる前に担当が success の receipt を書いていれば、停止を確認した後に関数が呼ばれる。
通らなければその試行の payload は null になり、state は timed_out・interrupted のまま変わらない。
CLI からは指定できない。関数には redact の前の payload が渡るので、関数の中で値をログなどに出さない。
試行を進める event loop の中で同期に呼ぶので、短いローカル処理に限る。

``adapter_loader`` はテスト用に差し替えられる。既定は固定モジュールの loader。
run_workflow は外部 checkout の警告を含む完全な結果を返すが、自動保存は CLI の責務。

停止を確認し、成果物を保存した後の回収は、個々の worktree を対象 repository から
``git worktree remove <work_dir>`` で行う。変更がある worktree を勝手に force で消さない。
登録を外した後に、所有する artifact directory だけを削除する。
停止未確認の領域は回収しない。他の run の領域や既存の /tmp 残骸には触らない。

実行結果の集計（batch_stats）
-----------------------------

ワークスペースのルートから、集計したい JSON ファイルを 1 件以上指定する。
入力ファイルを書き換えない読み取り専用ツールで、
``.devcontainer/agent-runner.toml`` は読まず、runner の設定や agent の導入状態にも依存しない。

.. code-block:: text

   uv run --project tools/devenv --locked python -m tools.agent_runner.batch_stats [--format table|json] [--slow-threshold-minutes 30] <JSON>...

``BatchResult`` を直接保存した JSON と、トップレベルの ``batch`` キーに
``BatchResult`` を持つ JSON を受け付ける。ファイル名ではなく JSON の構造で読み分ける。
既定では表を表示し、``--format json`` では診断を含む単一の JSON オブジェクトを標準出力に出す。
長時間試行には、指定したしきい値（既定 30 分）を超えた試行だけを載せる。

同じ ``run_id`` で内容が同じ記録は 1 件にまとめ、入力ファイルのパスを出所として残す。
同じ ``run_id`` で内容が異なる場合は、その ID の全記録を集計から除外して診断を出す。
読み込みや検証に失敗したファイルも診断に記録し、残りのファイルは集計する。
診断には ``payload`` や応答本文、未知のキー名を転載しない。

終了コード:

- ``0``: 重複統合・競合除外後に採用した batch が 1 件以上ある。診断がある場合や、試行のない ``self`` のみの batch も含む。
- ``1``: 採用した batch が 0 件。空の集計と診断を出力する。
- ``2``: 引数エラー。

工程ごとのトークン集計（token_stats）
--------------------------------------

ワークスペースのルートから、工程名と、その工程に属する JSON ファイルを指定する。
工程ごとに ``--stage`` を繰り返す。runner の設定や登録プロジェクトの clone は読まず、入力も書き換えない。

.. code-block:: text

   uv run --project tools/devenv --locked python -m tools.agent_runner.token_stats --stage 実装 <TASK_RECORD>... --stage レビュー <JSON>...

``BatchResult``、レビューの ``review.json``、実装の ``TASK_RECORD``、PR 修正ループの ``cycle-<n>.json`` を
JSON の構造で読み分ける。自分で行ったレビュー（``mode: self``）および ``record-self`` の記録は runner の試行 0 件とする。
``batch`` の無い外部レビューは、同じディレクトリの ``close.json`` の ``check.evidence`` が ``not_launched`` のときだけ試行 0 件とし、それ以外は終了コード 2 で止まる。
サイクルの記録からは修正の試行に加え、記録が指すレビューの初回と再実行の batch を読む。
その batch の JSON（``review-result.json``・``rerun-result.json``）は別に渡さない。

標準出力に、工程ごとの ``stages`` と全工程の ``total`` を持つ JSON を 1 つ出す。
試行数、計測数、未計測数（理由別）、各トークン数の合計 ``sum`` と集計対象件数 ``n`` を報告する。
``token_usage`` の無い試行は ``not_recorded`` として数える。``n`` が 0 のとき、``sum`` は 0 ではなく ``null`` になる。

終了コード:

- ``0``: 集計した。試行が 0 件の工程も含む。
- ``2``: 引数エラー、ファイルが読めないか形式が合わない、同じファイルまたは同じ ``run_id`` の batch を複数回指定した、
  または試行数を確定できないサイクルの記録（レビューを起動した後で ``batch`` がない、または計画の途中で止まった）を渡した。
  部分的な集計は出さず、標準エラー出力に理由を 1 行出す。
