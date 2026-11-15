.. _issue_size_eval:

Jev による Issue 規模見積もりの評価
====================================

起票時点の本文だけを Jev に渡し、実行記録の実測と比較する。較正で選んだ併用規則を
held-out で評価する。ラベルの変更や起票手順への組み込みは行わない。

前提と保存先
------------

ワークスペースの worktree、依存関係、認証済みの ``gh`` が必要。実送信には
``TYPESAFE_API_KEY`` を設定する。実データ・応答・hash・送信記録は
``/workspaces/agent-workspace/private/issue-eval/issue-1028/`` の私有領域に置き、
README と hash 一覧を保存する。ディレクトリは 0700、ファイルは 0600 とし、既存の
データを上書き・削除しない。報告も同じ領域に置く。

手順
----

次の ``DIR`` はまだ存在しない私有ディレクトリ、``REPORT`` も存在しない出力先を指定する。
親ディレクトリは事前に作成する。各コマンドは worktree の root で実行する。

.. code-block:: bash

   uv run --project tools/devenv --no-sync python -m tools.review_triage.issue_size_eval collect --repo usaturn/agent-workspace --since 2026-10-01 --out-dir DIR
   uv run --project tools/devenv --no-sync python -m tools.review_triage.issue_size_eval send --out-dir DIR --ledger DIR/calls.jsonl --live
   uv run --project tools/devenv --no-sync python -m tools.review_triage.issue_size_eval evaluate --out-dir DIR --report-dir REPORT

送信前に ``hashes.txt`` に payload の hash と対象番号が追記される。既存の
``calls.jsonl`` を再開時も同じ ledger に指定する。失敗・再試行・結果不明の予約も含め
34 回までで、再試行は同じ件につき最大 2 回。アクセス失敗時は送信を停止する。
送信の痕跡がある場合、ledger が欠損・空、または保存済みの outcome や hash の行数より
予約が少ないときは送信しない。壊れた ledger でも送信しない。疎通確認の通信は行わない。

本文から metadata と規模の表行、次の操作の行を除く。除去後も規模の表行や数字を伴う
能動時間の記述が残る場合は、見積もりが送信されないよう対象から除外する。

実キーを使わない確認には ``--live`` の代わりに ``--fake-responses fake.json`` を指定する。
送信方法は ``DIR/send-mode.json`` に記録され、同じ DIR で異なる方法には切り替えられない。
evaluate は記録から mode を決め、記録がない場合は fake とし、send 未実行と注記する。
記録のない既存の送信結果や ledger は送信元を判別できないため再利用できない。
fake ファイルは ``[{"status": 200, "body": {...}}]``
形式の配列で、応答は実 API の応答形式に従う。``{"raise": "timeout"}`` や
``{"raise": "connection"}`` で失敗も再現できる。fake の報告は精度として扱わない。

判定と出力
----------

較正の全件を分母に、一致が最大で過小がラベルより増えない閾値を選ぶ。同点なら
ラベルに近い規則を選ぶ。held-out の主指標には失敗・棄権・未送信も含め、これらは
ラベルを予測として使う。アクセス失敗で評価できない場合は ``blocked_access``、成功が
較正 8 件または held-out 15 件に満たない場合は ``insufficient_data`` とする。
それ以外は併用の一致率が 42% と同じ held-out のラベルの高い方より 15 ポイント以上高く、
過小がラベル以下かつ 14% 以下なら ``Go``、それ以外は ``No-go`` とする。

collect は ``items.jsonl``、``excluded.jsonl``、``collect.json``、``bodies/`` を作る。send は
``outcomes.jsonl``、``hashes.txt``、指定した ledger に追記する。evaluate は新しい
``REPORT`` に ``report.json`` と Issue コメント用の ``report.md`` を作る。
