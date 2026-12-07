.. _fix_check_doc_verdict:

fix_check の文書候補のふるい: 再生結果と判定
=============================================

判定
----

**No-go。** held-out では読む必要があった候補の取りこぼしは 0 件だったが、
削減率は 47/1,117（4.2%）で、合格基準の 50% に届かなかった。
照合件数と定義のハッシュは基準を満たしたが、このふるいは fix_check の判断には採用しない。

合格基準ごとの実績
------------------

.. list-table::
   :header-rows: 1

   * - 合格基準
     - 実績
     - 達否
   * - 1. held-out で閾値を適用でき、正解と照合できた正例・負例がそれぞれ 30 件以上
     - 閾値 0.08 を適用。正例 155 件、負例 962 件、正解不明 0 件（判定 1,117 件）
     - 達成
   * - 2. held-out の取りこぼし（``skip_truth.needed``）が 0 件
     - 0 件
     - 達成
   * - 3. held-out の削減率（``reduction_rate.value``）が 0.5 以上
     - 47/1,117（4.2%）
     - 未達
   * - 4. 最終の定義から計算したハッシュが ``freeze.json`` と ``report.json`` の凍結時の値に一致
     - 3 つの値が一致（「閾値と凍結した定義」を参照）
     - 達成

分割ごとの集計
--------------

.. list-table::
   :header-rows: 1

   * - 項目
     - calibration
     - held-out
   * - ケース数（``cases``）
     - 1,110
     - 1,117
   * - 判定できた件数（``judged``）
     - 1,108
     - 1,117
   * - 判定しなかった件数（``not_judged``）と理由
     - 2（正解不明で未送信: ``not_sent`` / ``truth_unknown`` 2 件）
     - 0（理由なし）
   * - 出典 PR 数（``source_groups``）
     - 14
     - 10
   * - 省くと予測した候補の正解（``skip_truth``）
     - 必要 0、不要 31、不明 0
     - 必要 0、不要 47、不明 0
   * - 取りこぼし率（``miss_rate``）
     - 0/31 = 0.0%
     - 0/47 = 0.0%
   * - 削減率（``reduction_rate``）
     - 31/1,110 = 2.8%
     - 47/1,117 = 4.2%

ケースに変換できなかった記録（``unconverted``）は、全件を調べた ``explore``、
選定後の ``replay-01`` ともに 0 件だった。

閾値と凍結した定義
------------------

calibration で送信済みかつ正解が ``needed``（読む必要あり）だった 331 件の
``noul`` の最小値 0.08 を閾値にした（Spec 3.3）。``noul`` が閾値を下回る場合だけ
読む作業を省くと予測する。held-out の送信前に、この閾値を含む定義と held-out の
ケース集合を凍結した。

凍結した定義の ``candidate_version`` は 2。最終の ``definition.toml`` から計算した
``definition_sha256`` は次の値で、``freeze.json`` の ``definition.definition_sha256`` と
``report.json`` の ``frozen.definition_sha256`` に一致した。

``1993e4285e33d8ab69c230922833063bf0cc4bf7668a85c733e49ca74dc322e9``

``report.json`` の ``definition`` は準備時点の定義（バージョン 1）を指すため、照合には使わない。

評価の範囲と制約
----------------

選定の上限は分割ごとに 1,200 件とし、ケースが 100 件以下の PR はすべて選んだ。
100 件を超える PR は ``sha256("fix-check-doc/sample/v1\0" + casefold した出典グループ)``
の昇順に、予算内に収まるものを選んだ（Spec 3.1、``\0`` は NUL 文字）。

- calibration（14 PR）: #1236、#1237、#1272、#1274、#1298、#1314、#1319、
  #1335、#1379、#1396、#1407、#1409、#1481、#1485
- held-out（10 PR）: #1233、#1270、#1303、#1317、#1340、#1346、#1348、#1365、
  #1398、#1476

選定したレビューディレクトリは 28 個で、このうち #1264、#1330、#1411、#1419 の
4 個は候補が 0 件だった。held-out の正例率は、選定前の全件では 269/2,752（9.8%）、
選定後では 155/1,117（13.9%）だった。評価結果は選定した範囲に限られ、
同じ PR の候補は互いに独立した試行ではない。

再集計の手順
------------

- 再生・集計に使用したコードの SHA: ``d686ac4b2074f192c0564f03e9d1b4392fde8a35``
  （凍結した定義はコミット ``b4e7db5e``）
- 出力セッション: ``/workspaces/agent-workspace/tmp/agents/jev-replay-fix-check.sp_2ezd2``
- 再生の出力: ``/workspaces/agent-workspace/tmp/agents/jev-replay-fix-check.sp_2ezd2/replay-01``
- 選定したレビューディレクトリの一覧:
  ``/workspaces/agent-workspace/tmp/agents/jev-replay-fix-check.sp_2ezd2/review-dirs.txt``

worktree のルートで次のコマンドを実行すると、保存した再生結果から通信せずに再集計できる。

.. code-block:: bash

   uv run --project tools/devenv --locked python -m tools.review_triage.screening_report \
     --output-dir /workspaces/agent-workspace/tmp/agents/jev-replay-fix-check.sp_2ezd2/replay-01
