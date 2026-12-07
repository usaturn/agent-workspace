============================================
similar_locations のふるいの適格性
============================================

1. 結論
========

調査上の区分は「正解源未成立」である。同種の探索で見つかった箇所ごとの正例・負例を既存記録から機械的に取り出せない。
API の実結果は ``not_sendable`` （ ``truth_not_mechanical`` ）であり、件数不足（ ``awaiting_data`` ）ではない。

2. 省く作業・ケースの単位・予測の時点・質問
============================================

- 省く作業: pr-review の同種箇所の探索で見つかった各箇所を、レビュアー（LLM）が精読して指摘と同じ問題かを確かめる作業である。
- ケースの単位: 1 件の指摘と、レビュー対象の版でその指摘の探索により見つかった 1 箇所（ファイル・行）の組である。
- 予測の時点と入力: ``same_kind.search`` を実行した直後で、各箇所を読む前である。指摘の守るべき性質（ ``same_kind.property`` ）、探索の範囲と手段（ ``range`` ・ ``search`` ）、見つかった箇所の前後の行を使う。
- 質問（noul）: 「同種の探索で見つかったこの箇所は、指摘と同じ問題を持つ可能性があり、精読する必要がありますか。」守るべき性質に関係する処理で同じ問題があり得るなら「はい」、語が一致しただけで守るべき性質と関係しないなら「いいえ」である。

3. 調査した記録の範囲と代表的な出典
======================================

``reviews/usaturn/agent-workspace/`` の 89 ディレクトリ（PR #1221 以降）を調べた。
``findings/*.json`` の候補 565 件のうち、探索あり（ ``property`` ・ ``range`` ・ ``result`` ・ ``search`` ）は 401 件、 ``not_applicable`` は 52 件、 ``same_kind`` なしは 112 件であった。
``verified/*.json`` は 522 ファイルで、確認済みの指摘は 82 PR の 548 件であった。

代表例を以下に示す。出典は親の main worktree からの相対パスである。

.. list-table::
   :header-rows: 1

   * - 出典
     - ID と版
     - 確認した記述
   * - ``reviews/usaturn/agent-workspace/#1221-fix-issue-1101-preserve-missing-attempt-commits`` の ``findings/``
     - M-1、 ``reviewed_head``: ``0ed1370ac765``
     - ``same_kind.result``: 「review_spec.py の batch: null からの復元のみ。review_design.py が同じ cleanup を使う。……」
   * - ``reviews/usaturn/agent-workspace/#1223-fix-issue-1063-auth-text-misclassify`` の ``findings/``
     - M-1、 ``reviewed_head``: ``8d1fd9169511``
     - ``same_kind.result``: 「Cursor の _assistant_texts と _diagnostics の経路のみ。……」
   * - ``reviews/usaturn/agent-workspace/#1231-feat-issue-1189-registry-upstream-lazy`` の ``findings/``
     - M-1、 ``reviewed_head``: ``5633ec0fc822``
     - ``same_kind.result``: 「他になし。……」
   * - ``reviews/usaturn/agent-workspace/#1233-fix-issue-1161-cleanup-without-task-json`` の ``findings/``
     - L-1、 ``reviewed_head``: ``2fdb00220338``
     - ``same_kind.result``: 「implement_task.py:1152 の 1 箇所。preserve の呼び出し（implement_task.py:1393）は……同じ落とし方はしない」
   * - ``reviews/usaturn/agent-workspace/#1419-feat-issue-1417-convergence-eval-tally/verified/49fd2fff80f9.json``
     - V-1
     - ``variants``: 入力例ごとに「PR #1372 の実行記録」は ``violates`` 、「PR #1383 の未確認」は ``holds`` である。

4. 正解の取り出し方と限界
=========================

``findings/`` の ``same_kind.result`` は探索結果の自由記述による要約であり、見つかった箇所の一覧と、箇所ごとの「同じ問題がある／ない」の判断を分けて記録していない。
探索ありの 401 件中、 ``ファイル:行`` の形を含むのは 139 件であった。その形があっても、#1233 の例のように、箇所の列挙と「同じ落とし方はしない」という判断が同じ文章に混ざり、探索で見つかった全箇所の一覧にはなっていない。
「他になし」や「〜のみ」は要約であり、特定の箇所を読む必要がないと示す負例にはしない。

``verified/`` の ``variants`` 1082 件（ ``violates`` 557 件、 ``holds`` 460 件、 ``unchecked`` 65 件）は、検証者が選んだ入力例ごとの判定であり、探索で見つかった箇所への判定ではない。
入力が ``ファイル:行`` の形なのは 23 件だけであり、これらも探索結果と機械的に結び付かない。
``confirmed`` / ``not_reproduced`` や ``consistent`` / ``inconsistent`` も、箇所ごとの精読の要否を直接示すものではない。

入力に使うのは予測時点の情報だけである。その後の判断は、対応する箇所・版について精読の要否を示す場合に限って評価用の正解にできる。
次のレビューで同じ箇所が指摘されても、同じ条件の問題とは限らない。次の指摘や検索結果に箇所が現れないことも負例の根拠にはならない。
今回あらためて各箇所を読んで付けた判断は、既存記録から得た正解にはできない。

``findings/`` では、保存先と ``reviewed_head`` から ``CaseSource`` のリポジトリ・PR 番号・Git SHA を埋められる。
この候補で不足しているのは、出典の情報ではなく、箇所ごとの判断を取り出せる正解源である。

5. 件数
========

正解源が未成立のため、段階 3 の集計と分割は行っていない。calibration・held_out の正例・負例、正解不明・入力不足・範囲外、および出典 PR の件数は未計測である。未計測の値を 0 件とは扱わない。
探索ありの 401 件や ``ファイル:行`` を含む 139 件は記録の形を確認するための数であり、箇所単位のケース数ではない。これらは API に渡していない。

6. API の実行
=============

以下の定義を ``load_definition`` で読み、 ``judge_eligibility`` に渡した。 ``truth_source = "undecided"`` のため、件数には ``counts=None`` を指定した。Jev への通信は行っていない。
返却値が ``sendable`` ではなかったため、 ``definition.toml`` は作成せず、使った定義をここに載せる。

.. code-block:: toml

    format_version = 1
    candidate_id = "similar_locations"
    candidate_version = 1
    skipped_work = "pr-review の同種箇所の探索で見つかった各箇所を、レビュアー（LLM）が精読して指摘と同じ問題かを確かめる作業"
    truth_source = "undecided"
    threshold = 0.5
    evaluation = """
    held-out の判定に成功したケースを正解と照合し、取りこぼし（省くと予測したのに、同じ問題があって読む必要があった箇所）と削減率（省くと予測し正解が「読む必要がない」箇所 / 入力の総数）を数える。閾値は calibration の結果だけで決める。
    既存のレビューの記録には箇所ごとの判断が無いため、正解の作り方は未定（verdict.rst の 4・9 を参照）。
    """
    acceptance = """
    親 #1454 の初期基準: 照合できた held-out 60 件以上、取りこぼし 0 件、削減率 50% 以上。
    """

    [question]
    type = "noul"
    instructions = "同種の探索で見つかったこの箇所は、指摘と同じ問題を持つ可能性があり、精読する必要がありますか。state には、指摘の守るべき性質、探索の範囲と手段、見つかった箇所の前後の行が入る。"

    [question.criteria]
    true = "守るべき性質に関係する処理で、同じ問題があり得るので、精読する必要がある"
    false = "語が一致しただけで守るべき性質と関係しないので、精読する必要がない"

    [required.calibration]
    positive = 20
    negative = 20

    [required.held_out]
    positive = 30
    negative = 30

返却値は以下のとおりである。今回は正解源の宣言で判定が決まり、件数は照合されていない。

.. code-block:: json

    {
      "version": 1,
      "definition": {
        "candidate_id": "similar_locations",
        "candidate_version": 1,
        "definition_sha256": "cca9ffc29fe0e86fa6c9bb56557c32befec2c86be0e9db57348e4b68eabbca34"
      },
      "verdict": "not_sendable",
      "counts_checked": false,
      "shortfalls": [],
      "reasons": [
        "truth_not_mechanical"
      ]
    }

7. API の限界
=============

API は宣言した正解源と、渡された場合は件数を定義と照合するだけである。正解が質問に対して意味的に妥当か、全履歴に漏れがないかは保証しない。
``evaluation`` と ``acceptance`` は自由記述で、自動採点されない。 ``sendable`` も、精度の合格や実際に送信するための全条件がそろったことを意味しない。

8. 過去の実験の参照結果
=======================

PR #1129・#1106・#1117 に対応する記録は、 ``tmp/jev/proposals/`` （最も古いものは PR #1221）と ``tmp/jev/experiments/`` （31 ディレクトリ、最も古いものは PR #1222）には見つからず、所在は未確認である。
AUC 0.98 は、今回の性能、正解の妥当性、送信可の根拠に使わない。

``tmp/jev/proposals/2026-11-26-agent-workspace-pr-1397.md`` は、採用した Fix の説明の state に「同種範囲」を含む関連記録であるが、箇所ごとの精読の要否を問うものではない。

9. 再検討の条件
===============

同種の探索で見つかった箇所の一覧（ ``ファイル:行`` ）と、それぞれの「同じ問題がある／ない」の判断を対応付けて構造化した記録が必要である。
例えば、 ``same_kind`` に箇所ごとの配列として残せば、その記録をこの質問の正例・負例として取り出せるかを再検討できる。
蓄積の見込みは、根拠がないため未定である。
