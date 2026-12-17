muse ランタイムの観測記録
=========================

#1504 の adapter（``tools.agent_runner.adapters.muse``）が依拠する
Muse Code の非対話実行を記録する。観測は 2026-12-09 に、ブラウザで
サインイン済みの Dev Container 上の ``muse 1.4.28 (1.4.28-R10562.1)`` で行った。

起動
----

argv は次のとおり。
``muse exec --model <model> --contributor-mode on --yolo --json --prompt-file <attempt の prompt.txt> [--reasoning-effort <effort>] [args...]``
依頼本文は試行ディレクトリの ``prompt.txt`` に UTF-8 で書き、argv や stdin には含めない。

``result_shape = "json"`` のときは依頼本文の直後に、最終応答を単一の JSON object にする指示を加える。
``role.skills`` があるときは、スキルの利用指示を後ろに加える。
``agent.skill_sources`` の設定順で最初に実在する ``<source>/<スキル名>/SKILL.md`` があれば、
その絶対パスで読むよう指定する。設定から解決できない場合は CLI 側の探索に任せる。

- ``exec`` は非対話実行、``--json`` は stdout への JSONL 出力を指定する。
- ``--model`` には設定したモデルを渡す。``--reasoning-effort`` は設定時だけ渡す。
- ``--contributor-mode on`` は学習への利用を許可する。課金経路を選ぶフラグではない。
- ``--yolo`` は承認確認と sandbox を無効にし、その実行のワークスペースを信頼する。
  両モデルで常に指定するため、``role.writes = false`` でも OS レベルで書き込みは禁止されない。

標準設定の ``muse_wonder1_xhigh``・``muse_ember1_xhigh``・``muse_ember1_max`` は
effort（``xhigh``・``max``）を指定し、``--reasoning-effort`` で渡す。
``--assign`` または確認用の workflow で明示して選ぶ。既定の割り当ては変えない。

出力形式
--------

stdout は 1 行 1 イベントの JSONL。実測では ``run.lifecycle.started``、
``run.output.delta``、``task.lifecycle.completed``、``run.usage`` と
``run.terminal.completed`` を観測した。失敗時は ``run.terminal.failed`` が出て、
その観測では ``payload.text`` が空で終了コードは 1 だった。

1. stdout を UTF-8 で読み、不正なバイト列を置換する。空白だけの行は飛ばす。
   JSON object として読めない行が一つでもあれば ``response_missing`` とする。
2. ``payload_type`` が ``run.lifecycle.started`` の記録がちょうど 1 件あり、
   ``stream.id`` と ``payload.run_stream.id`` が空でない文字列の場合に限り、
   この組を対象の run とする。それ以外は ``response_missing`` とする。
3. 対象の組と一致し、``payload.kind`` が ``run_terminal`` の記録だけを終端として数える。
   ``run.output.delta`` の途中表示、``tool.result``、子タスクの ``task.lifecycle.*``、
   別の run の終端は応答本文に使わない。
4. 終端がちょうど 1 件で ``payload.terminal`` が ``completed``、かつ ``payload.text`` が
   文字列なら、その文字列を ``response_sink.text`` に入れる。終端なし、または完了した終端の
   本文が文字列でない場合は、本文を入れず ``response_missing`` とする。終端が複数なら本文を入れず
   ``response_not_completed`` とする。唯一の終端が ``completed`` 以外なら、空でない文字列の
   本文だけを診断用に保持して ``response_not_completed`` とし、保持できる本文がなければ
   ``response_missing`` とする。
5. text の役割では、本文を ``strip()`` して空なら ``response_empty`` とする。json の役割では
   `JSON 結果の抽出規則 <../json-results.rst>`__ に従って ``json_object`` で本文を読み、
   object を取り出せなければ ``json_object`` とする。本文の検査を通った場合にだけ、本文または
   抽出した object を payload とする成功の receipt を作る。上記の失敗は ``response_failed`` になる。
6. ``identity.session_id`` には対象の ``stream.id`` を記録する。
   ``identity.model`` は次の使用量イベントから確認できる場合だけ記録する。
7. ``payload_type`` が ``run.usage`` で同じ組に属する記録がちょうど 1 件の場合に限り、
   その ``payload.models`` を使う。実測では ``stream.kind`` は ``exec.usage`` だった。
   空でないモデル名が 1 種類に定まれば ``identity.model`` に採用する。
   各要素の ``input_tokens``、``output_tokens``、``cached_tokens`` を非負整数として読み、
   それぞれ合計して記録する（``cached_tokens`` は ``cache_read_tokens`` に記録）。
   使用量の記録がない、数値を読めない、入出力がともに 0 など検証を通らない場合は ``not_reported`` とする。

identity と使用量の記録範囲
---------------------------

JSONL から実行時の値を確認できない ``provider``、``effort``、``cli_version`` は記録せず、
設定値や推測で補わない。プロンプトにスキルの参照は入れるが、読み込みの成否や版は記録しない。
トークン数は参考情報であり、runner の成功判定には使わない。

外部の PR レビュー（``inspect``・``self-review``）では、準備時に現在の試行の
``--request`` を渡す。Muse Code 1.4.28 で Wonder 1.0 と Ember 1.1 を起動したときは、
最初の ``run.lifecycle.started`` より前に ``run.model.configured`` が届いた。
準備のヘルパーは改行まで揃った行から、同じ ``stream.id`` と ``payload.run_stream.id`` を持つ
一意の configured イベントの ``payload.model_id`` を使う。
レビュー結果を受け取る際は、その開始時のモデル・セッションと、停止確認済みの成功試行で
上記の手順により得た ``identity.model``・``identity.session_id``、保存されたレビューの識別情報を照合する。
観測の不足や食い違いがあれば受理を止める。

認証と失敗
----------

サブスクリプションのブラウザ認証を前提とする。adapter は ``META_API_KEY`` を子環境に追加せず、
親環境や保存済みの設定・資格情報を変更しない。未ログインでのモデル実行や認証待ちの分類は対象外。
CLI が非 0 で終了した場合は、成功の終端があっても runner は成功にしない。
