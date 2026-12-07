.. _recurrence_verdict:

次のサイクルの追加修正の予測: 判定と根拠
============================================

判定
----

**データ待ち。** held-out・calibration ともに正解が分かっている正例・負例が必要数に届かなかった（前提 A 未達）。
Jev への送信、閾値の選定、freeze は行わず、基準線とも比較していない。
Go・No-go のどちらでもない。今回分かったのは比較に必要な件数がそろっていないことであり、Jev の性能を評価したわけではない。

前提・基準ごとの実績
--------------------

``definition.toml`` の ``acceptance`` に従って判定した。比較集合 H は、held-out の正解既知のケースのうち、
``recurrence-baseline.json`` に同じ ``case_id`` があるものを指す。

.. list-table::
   :header-rows: 1

   * - 条件
     - 実績
     - 達否
   * - 段階 1・E: 入力元を参照できなかったことによる除外の確認
     - ``unconverted`` 0 件、``unreadable_records`` 0 件、``runs_without_run_json`` 0 件
     - 達成
   * - 段階 1・A: 適格性が ``sendable``（calibration の正例・負例が各 20 件以上、
       ``held_out`` の正例・負例が各 30 件以上）
     - ``eligibility-prepare.json`` の ``verdict`` は ``awaiting_data``。
       calibration は正例 8/20・負例 11/20、``held_out`` は正例 9/30・負例 7/30
     - 未達
   * - 段階 1・B1: H での基準線の予測陽性が 10 件以上
     - 14 件（TP 9 + FP 5）
     - 達成
   * - 段階 2 の C・D・B2 と段階 3 の 1〜3
     - 段階 1 でデータ待ちと判定したため、以降の段階には進んでいない
     - 評価せず

分割ごとの集計
--------------

.. list-table::
   :header-rows: 1

   * - 項目
     - calibration
     - held-out
   * - ケース数
     - 25
     - 21
   * - PR 数
     - 15
     - 10
   * - 正解不明
     - 6
     - 5
   * - 正解既知 N
     - 19
     - 16
   * - 正例（``needed``、``tp + fn``）
     - 8
     - 9
   * - 負例（``not_needed``、``fp + tn``）
     - 11
     - 7

出典は ``recurrence-baseline.json`` の ``splits``。正例・負例はそれぞれ ``tp + fn``、``fp + tn`` から求めた。
いずれも ``eligibility-prepare.json`` の ``shortfalls[].given`` と一致する。

基準線の参考成績
----------------

ファイルの重なりを使う規則（``previous-finding-files-overlap/v1``）の成績を示す。
この成績は Jev との比較にも、質問・閾値・基準の選び直しにも使っていない。

.. list-table::
   :header-rows: 1

   * - 項目
     - calibration
     - held-out
   * - TP
     - 8
     - 9
   * - FP
     - 11
     - 5
   * - FN
     - 0
     - 0
   * - TN
     - 0
     - 2
   * - 前倒し候補の的中率
     - 8/19 = 42.1%
     - 9/14 = 64.3%
   * - 前倒し候補率
     - 19/19 = 100.0%
     - 14/16 = 87.5%
   * - 取りこぼし（FN）
     - 0
     - 0

除外の内訳
----------

``recurrence-baseline.json`` の ``excluded`` による内訳は次のとおり。

- 対象外のサイクル（``not_target``）: 1 サイクル目 107 件、``no_fix_needed`` で終わったサイクル 35 件、
  ``state`` が ``planning`` のサイクル 2 件、``reviewing`` のサイクル 1 件
- 入力不足（``unconverted``）: 0 件
- 読めない記録（``unreadable_records``）: 0 件
- ``run.json`` の無い run（``runs_without_run_json``）: 0 件
- 重複（``duplicate_cases``）: 0 件
- 食い違う重複（``conflicting_duplicate_cases``）: 0 件

使った定義と再現
----------------

- コードの SHA: ``899e426f8b7f1429bcb7c7b7fd70a292c758164c``（作業の起点の main）
- 定義: ``definition.toml``（``candidate_version`` は 1）。
  ``definition_sha256(load_definition(path))`` は
  ``73cfa01ccda5025caaee13f759c6e1ab5a8303627b31cc1760a477e72621240c`` で、
  ``report.json`` の ``definition.definition_sha256`` と一致する。
  freeze していないため、``freeze.json`` はなく、``report.json`` の ``frozen`` は ``null``。
  凍結時のハッシュは照合していない。
- 閾値: 初期値 0.5 のまま。calibration を送信していないため選定していない。
  選定規則は定義の ``evaluation`` に記載している（候補は 0.3・0.5・0.7）。
- 入力: 親の main worktree ``/workspaces/agent-workspace`` の ``reviews/usaturn/agent-workspace/`` にある全 94 ディレクトリ。
  checkout は ``usaturn/agent-workspace=/workspaces/agent-workspace``。
- 出力: ``/workspaces/agent-workspace/tmp/agents/jev-replay-recurrence.q_cihbcb/prepare-01``
  （``prepare.json`` や ``report.json`` など）。再集計の出典として保管する。
  出力が消えても、同じ定義と記録で prepare をやり直せば作り直せる。記録が増えれば件数は変わる。

以下のコマンドは worktree のルートで実行する。通信や API キーは不要。
prepare をやり直すときは ``<新しい OUT>`` を新しい出力先のパスに置き換える。

.. code-block:: bash

   args=(); for d in /workspaces/agent-workspace/reviews/usaturn/agent-workspace/*/; do args+=(--review-dir "${d%/}"); done
   uv run --project tools/devenv --locked python -m tools.review_triage.screening_recurrence prepare \
     --definition tools/review_triage/candidates/recurrence/definition.toml --output-dir <新しい OUT> \
     "${args[@]}" --checkout usaturn/agent-workspace=/workspaces/agent-workspace

保存済みの出力から再集計するには、次を実行する。

.. code-block:: bash

   uv run --project tools/devenv --locked python -m tools.review_triage.screening_report --output-dir /workspaces/agent-workspace/tmp/agents/jev-replay-recurrence.q_cihbcb/prepare-01

評価の範囲と制約
----------------

正解は、同じ run の次のサイクルで追加の修正を push したかどうか（``needed``・``not_needed``）である。
同じ欠陥が再発したか、根本原因の調査が必要だったか、調査を前倒しした効果、通常処理を変えた効果、
真の再発率は測っていない。基準線の的中率も、追加の修正を push したかどうかを基準とする。
対象は ``usaturn/agent-workspace`` のレビュー記録だけで、同じ PR のケースは互いに独立した試行ではない。

次に必要な条件
--------------

必要数から実数を引くと、``held_out`` は正例 21 件・負例 23 件、calibration は正例 12 件・負例 9 件が不足している。
記録がたまったら同じ定義で prepare からやり直す。段階 1 の条件を満たせば、calibration の送信、閾値の選定、
freeze、held-out の評価に進む。必要数・質問・閾値候補・合格基準は変えない。
変える場合は理由を記録して ``candidate_version`` を上げる。
