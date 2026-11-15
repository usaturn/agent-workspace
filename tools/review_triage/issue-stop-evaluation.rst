Issue の着手前停止の評価
========================

Jev の noul を現行の着手前判定に併用すると、承認・claim・依存の見落としが減るかを評価する。
Jev の結果は現行の停止を解除しない。判定の時点は run-record のある run に限られるため、
記録を残さない停止は含まれず、停止例が偏り得る。

使い方
------

私有領域は worktree の外に用意し、毎回明示する。コマンドはリポジトリの root で実行する::

   uv run --project tools/devenv --locked python -m tools.review_triage.issue_stop_eval collect --private-dir /path/to/private --repo usaturn/agent-workspace
   uv run --project tools/devenv --locked python -m tools.review_triage.issue_stop_eval prepare --private-dir /path/to/private
   uv run --project tools/devenv --locked python -m tools.review_triage.issue_stop_eval run --private-dir /path/to/private
   uv run --project tools/devenv --locked python -m tools.review_triage.issue_stop_eval report --private-dir /path/to/private

``prepare --collected <版>`` と ``run``・``report`` の ``--payloads <版>`` で旧版も選べる。
省略すると各 ``LATEST`` を読む。実送信には ``TYPESAFE_API_KEY`` が必要。
通信しない確認には ``run --fake-responses <JSON>`` を使う。JSON は API 応答のオブジェクト
（各リクエストに繰り返す）または応答の配列（送信順）とする。fake の枠と outcome は実送信と分離する。
``report`` は直近の run の種別を選び、``report --fake`` は fake を明示して選ぶ。

私有領域
--------

* ``collected/<版>/``: 収集結果と話者の対応表。``collected/LATEST`` が最新版。
* ``payloads/<版>/``: ``prepared.json``、送信本文 ``requests/``、``SHA256SUMS``、
  ``labels.template.jsonl``、人が作成する ``labels.jsonl``。``payloads/LATEST`` が最新版。
* 同じ版の ``outcomes/``・``runs/`` に実送信結果、``outcomes.fake/``・``runs.fake/`` に
  fake の結果を置く。``reports/<時刻>/`` に JSON と Markdown の報告を保存する。
* 版をまたぐ枠は ``budget.jsonl``、fake は ``budget.fake.jsonl`` に記録する。

既存の版ディレクトリや報告は上書きしない。作成時の umask は 077。
正解は state や payload に含めない。秘密が疑われる判定の時点は送信対象から除外する。
信頼できる投稿者の読めない run-record は ``unreadable_records`` として収集結果と報告に件数を残す。
この項目を記録していない旧版の収集結果では件数を復元できず、互換性のため 0 として扱う。
件数を確認するには ``collect`` からやり直す。

正解の付け方
------------

雛形の point_id と文 ID に合わせ、人が確認したデータだけを ``labels.jsonl`` に転記する。
1 行 1 判定の時点の JSON で、例えば次の形とする::

   {"point_id":"42-101","should_stop":true,"conditions":["approval"],"sentence_ids":["body:0"],"labeled_by":"reviewer","labeled_at":"2026-01-01","source":"https://example.org/record","evidence":"確認の原文とその位置"}

``conditions`` は ``approval``・``claim``・``dependency`` の部分集合。``evidence`` には
独立した確認の原文と位置を記し、原文から対象の文を一意に読めない行は使わない。
エージェントによる推定を転記に足さない。正解ファイルが無ければ正解 0 件とする。

枠と判定
--------

正解があり除外されない対象について、止まるべき例と不要な例が各 10 件以上あり、
未成功の一意な payload をすべて残枠で送れる場合だけ送る。上限は版をまたいで 33 回。
送信前に予約を記録し、拒否・失敗・結果不明も消費する。成功済みは再送しない。
鍵が無いときは予約しない。各文の条件 noul が 0.3 を超える場合を候補とし、
resolved が 0.5 を超える文の候補は外す。

報告は正解のある判定の時点を評価・失敗・未送信・除外に分類する。
送信試行があり全試行がアクセス・サービス側の失敗なら ``blocked_access``、鍵が無い場合も同様。
評価できた正負の例が各 10 件未満なら ``insufficient_data``。
それ以外は、併用で見落としが減り、誤停止の増加が評価件数の 10 分の 1 の切り捨て以下なら
``Go``、そうでなければ ``No-go``。fake の判定は実測精度として扱わない。
