.. _json-results:

===================
JSON 結果の抽出規則
===================

agent-runner の JSON の役割（ ``result_shape = "json"`` ）で、adapter が最終テキストから結果の JSON オブジェクトを取り出す処理を扱う。
今後の実装で守るルールと、 `70bc280b <https://github.com/usaturn/agent-workspace/commit/70bc280bead76dfde1420662c97b720d00a27f56>`__ で確認した現行の挙動は分けて説明する。
text の役割は対象外とする。

処理の段階
==========

#. **最終テキストの確定:** adapter がランタイムの出力から、結果の抽出に使う文字列を決める。
#. **結果の抽出:** adapter はその文字列を共有 helper の ``json_object`` または ``first_json_object`` に渡す。
   helper はオブジェクトまたは ``None`` を返す。 ``None`` の場合は、同じ選択方式を指定して ``json_object_reason(text, first=...)`` で理由（ ``JsonReason`` ）を得られる。

   - ``no_candidate``: 対象となる候補がない。先頭選択で空オブジェクトしかない場合も含む。
   - ``malformed_candidate``: オブジェクトの候補を JSON として読み取れない。
   - ``malformed_container``: オブジェクトの候補を含む配列や、オブジェクトに似た囲いが壊れている。
   - ``not_object``: 最後選択で、テキスト全体が有効な JSON だがオブジェクトではない。

#. **adapter の失敗:** 抽出できなかった場合、adapter は ``ResponseSink.error`` に ``json_object`` を、 ``json_reason`` に補足の理由を記録する。結果を作れなかった試行は ``response_failed`` になる。
   helper がオブジェクトを返した後に adapter が拒否する場合もある。agy の空オブジェクトの扱いは後述する。
#. **runner の検査:** success の receipt が返っても、runner は payload を別途検査する。空オブジェクトなどの空の payload は ``payload_empty`` 、型が役割に合わない場合は ``payload_shape`` で検出し、 ``invalid_result`` とする。

``ResponseSink`` の診断や runner の ``ResultCheck`` の詳細は `interfaces.rst <interfaces.rst>`__ を参照。

実装ルール
==========

1. 独立した結果のうち最後を選ぶ
-------------------------------

新規実装と、明示的に承認された選択ポリシーの改定では、共有 helper の ``json_object`` による最後選択を原則とする。
各 ``{`` から順に JSON として読み取り、入れ子のオブジェクトで外側の結果を上書きする方式には戻さない。

理由: 応答に独立した訂正結果が続いたときに、訂正後の結果を採るため。

適用範囲: 拒否条件に該当しない応答内の有効な候補の選択。既存 adapter の互換性の例外はルール 6 に従う。

2. コンテナを丸ごと処理し、不正な結果から救出しない
---------------------------------------------------

JSON として読み取れたコンテナは末尾まで一まとまりとして消費し、入れ子のオブジェクトを独立した結果候補にしない。
壊れた結果候補や不正な囲い（wrapper）から、先行する結果や内側のオブジェクトを救出しない。

- **拒否の条件:** 裸の候補、言語名が ``json`` で始まるフェンス（大文字・小文字は区別せず、 ``jsonc`` ・ ``json5`` も含む）、言語指定のないフェンスでは、結果候補や結果候補を含む囲いが壊れていれば、先行・内側に正常なオブジェクトがあっても応答全体を拒否する。
  ``json`` で始まらない言語名を指定した閉じたフェンスと、閉じたインラインコードは明示的な例として扱う。その中では壊れた候補を読み飛ばす。それだけで正常な結果を拒否せず、壊れた候補の入れ子も取り出さない。
- **選択の規則:** 拒否条件に該当しない場合に、有効な候補の中から先頭または最後を選ぶ。例の中にある有効なオブジェクトも候補になる。

理由: 外側の結果を入れ子で上書きせず、壊れた訂正に気付かないまま古い結果を成功として扱うことも防ぐため。

適用範囲: 選択順にかかわらず共通。先頭を選ぶ場合も最後まで走査する。最後選択は壊れた訂正を飛ばしてよいという意味ではない。配列内のオブジェクトを取り出す既存の例外は後述する。

たとえば、 ``{"status":"RESULT"}`` の後ろに同じ末尾カンマ付きオブジェクト ``{"status":"X",}`` を置いた場合、囲いだけで扱いが異なる（ ``70bc280b`` で確認）。

- 閉じた ``json`` フェンス: 両方式とも ``None`` （ ``malformed_candidate`` ）。応答全体を拒否する。
- 閉じた ``text`` フェンス: 両方式とも先行する ``{"status":"RESULT"}`` を返す。

3. ランタイムの完了情報で最終テキストを決める
---------------------------------------------

結果用テキストの境界はランタイムの完了イベントなどで決める。無関係な途中メッセージやツール出力を adapter が連結して候補を増やさない。

理由: 結果用の本文とは別に出たオブジェクトを誤って採らないため。

適用範囲: helper で走査する前の、adapter による本文の選定。ランタイム側が複数の本文をまとめたフィールドを渡す場合、adapter が連結しなくても途中の本文が含まれうる。
現行の cursor の ``result`` は CLI の定義上その例に当たる（ ``70bc280b`` で確認）。実出力では未確認であり、詳細は下の表に示す。

4. 構文と明示した仕様で例と結果を区別する
-----------------------------------------

ルール 2 のように構文上の境界を使い、周囲の自然言語から書き手の意図を推測しない。
後続の有効なオブジェクトは例でも最後選択の候補になる。JSONC や JSON5 で書かれた例を結果と区別できるかどうかは、選択順だけでは解決しない。

理由: 説明文の言い回しや候補の位置だけでは、例と本物の結果を判別できないため。

適用範囲: 最終テキスト内の例示境界と候補の判定。引用符の読み直しなど、現行 scanner の細かな判定を将来まで保証するものではない。

5. 成功結果は非空オブジェクトとする
-----------------------------------

JSON の役割では非空オブジェクトを成功結果とする。配列内のオブジェクトを取り出すかどうか、空オブジェクトをどの段階で拒否するかを暗黙に変えない。
helper の返り値、adapter の失敗、runner の ``invalid_result`` は区別する。

理由: JSON として読み取れたことと、利用側が使える結果が得られたことは別であり、拒否される段階によって診断や最終状態も変わるため。

適用範囲: helper から adapter と runner を経て成功と判定するまで。helper 自体が空オブジェクトを返さないという意味ではない。

6. 既存の先頭選択は互換性の例外として扱う
-----------------------------------------

codex と cursor の先頭選択は現行仕様として記録し、今回の文書化では変更しない。
最後選択への統一や、配列の受理、空オブジェクトの扱い、失敗分類、例示の境界を変える場合は、別の変更として受け入れ条件と移行上の影響を定める。互換性の例外には理由を残す。

理由: 既存の入力から採られる結果や失敗時の状態が変わると、結果を利用する処理にも影響するため。

適用範囲: 既存 adapter の抽出規則を変更する場合。新規実装に先頭選択を引き継ぐための規則ではない。

現行の adapter の違い
=====================

以下は ``70bc280b`` 時点の挙動。codex と cursor の先頭選択は、入れ子のオブジェクトが外側の結果を上書きする不具合の修正で導入され、共通化の際に互換性のため残った（ルール 6）。

最終テキストの境界と helper
---------------------------

.. list-table::
   :header-rows: 1
   :widths: 15 62 23

   * - ランタイム
     - helper に渡す最終テキスト
     - helper
   * - claude-code
     - 完了した場合の、最後の ``result`` イベントの ``result`` 文字列。
     - ``json_object``
   * - devin
     - CLI が標準出力に書く最終回答の本文。export の最後の agent step に非空白の ``message`` があることが条件。
     - ``json_object``
   * - pi
     - 最後の ``agent_end`` にある最後の assistant メッセージの本文。文字列の ``content`` 、または同じメッセージ内の text 部分を連結した文字列。
     - ``json_object``
   * - agy
     - 最終の ``result.response`` 文字列。
     - ``json_object``
   * - codex
     - 最後の ``item.completed`` の ``agent_message`` の ``text`` 。
     - ``first_json_object``
   * - cursor
     - ``result`` イベントのうち、最後に取得できた文字列の ``result`` をそのまま渡す。
       CLI の公式定義では assistant の応答本文の連結であり、複数のメッセージにまたがりうる。 `runtimes/cursor.rst <runtimes/cursor.rst>`__ の記録どおり、実出力では未確認。
     - ``first_json_object``

どの adapter も、無関係な途中メッセージやツール出力を自分で連結して結果候補にしてはいない。pi の連結は同じメッセージ内に限る。cursor では、adapter が連結しないことと、CLI が作った ``result`` に途中の assistant 本文が含まれないことは別である。

空オブジェクトと配列の扱い
--------------------------

.. list-table:: helper の返り値と adapter・runner での扱い
   :header-rows: 1
   :widths: 20 25 30 25

   * - 入力
     - 先頭選択（codex・cursor）
     - 最後選択（claude-code・devin・pi）
     - 最後選択（agy）
   * - ``{}`` のみ
     - helper が ``None`` （ ``no_candidate`` ）を返す。adapter の抽出失敗（ ``json_object`` ）により ``response_failed`` 。
     - helper が ``{}`` を返す。adapter は success の receipt を返すが、runner が ``payload_empty`` で検出し ``invalid_result`` とする。
     - helper が ``{}`` を返す。adapter が ``invalid_response`` （ ``collection`` に記録）で拒否し、 ``response_failed`` になる。
   * - 非空オブジェクト → ``{}``
     - 先行する非空オブジェクトを採る。
     - ``{}`` を採る。runner の ``payload_empty`` により ``invalid_result`` 。
     - ``{}`` を採る。adapter が ``invalid_response`` で拒否し、 ``response_failed`` になる。
   * - ``[{"status":"NEW"}]`` のみ
     - 配列内の最初の非空オブジェクトを採る。
     - helper が ``None`` （ ``not_object`` ）を返す。抽出失敗で ``response_failed`` 。
     - helper が ``None`` （ ``not_object`` ）を返す。抽出失敗で ``response_failed`` 。
   * - 散文の中の ``[{"status":"NEW"}]``
     - 配列内の最初の非空オブジェクトを採る。
     - 配列を丸ごと消費し、候補は得られない。helper が ``None`` （ ``no_candidate`` ）を返し、抽出失敗で ``response_failed`` 。
     - 配列を丸ごと消費し、候補は得られない。helper が ``None`` （ ``no_candidate`` ）を返し、抽出失敗で ``response_failed`` 。

代表例
======

`#1016 <https://github.com/usaturn/agent-workspace/issues/1016>`__ の調査をもとに、 ``70bc280b`` で確認した helper の返り値を示す。runner 全体の結果ではない。空オブジェクトや配列がどの段階で拒否され、 ``invalid_result`` または ``response_failed`` になるかは、前節の「空オブジェクトと配列の扱い」を参照。

.. list-table::
   :header-rows: 1
   :widths: 52 24 24

   * - 入力
     - ``first_json_object``
     - ``json_object``
   * - 説明文の後に、 ``json`` フェンスで囲んだ ``{"findings":[{"id":"F1"}],"count":1}``
     - 外側のオブジェクト
     - 外側のオブジェクト
   * - ``json`` フェンスの ``{"status":"OLD"}`` → 訂正文 → ``json`` フェンスの ``{"status":"NEW"}``
     - ``{"status":"OLD"}``
     - ``{"status":"NEW"}``
   * - ``text`` フェンスの例 ``{"status":"EXAMPLE"}`` → 裸の結果 ``{"status":"RESULT"}``
     - ``{"status":"EXAMPLE"}``
     - ``{"status":"RESULT"}``
   * - 裸の結果 ``{"status":"RESULT"}`` → ``text`` フェンスの例 ``{"status":"EXAMPLE"}``
     - ``{"status":"RESULT"}``
     - ``{"status":"EXAMPLE"}``
   * - ``{"status":"RESULT"}`` → ``{}``
     - ``{"status":"RESULT"}``
     - ``{}``
   * - ``[{"status":"NEW"}]`` のみ
     - ``{"status":"NEW"}``
     - ``None`` （ ``not_object`` ）
   * - ``{}`` のみ
     - ``None`` （ ``no_candidate`` ）
     - ``{}``
   * - ``{"status":"OLD"}`` → 途中で切れた訂正 ``訂正: {"status": "NE``
     - ``None`` （ ``malformed_candidate`` ）
     - ``None`` （ ``malformed_candidate`` ）
   * - 不正な外側のオブジェクト ``{"outer": [1, 2,, ], "inner": {"status":"X"}}`` 、または疑似 wrapper ``[ {"status":"X"}, oops ]``
     - ``None`` （外側のオブジェクトは ``malformed_candidate`` 、疑似 wrapper は ``malformed_container`` ）
     - ``None`` （外側のオブジェクトは ``malformed_candidate`` 、疑似 wrapper は ``malformed_container`` ）

既知の制約と保証しない範囲
==========================

候補の位置だけでは例と結果を区別できない
----------------------------------------

結果の後ろに別の有効なオブジェクトがあれば、最後選択はそれが例であっても採る。閉じたインラインコード内の有効なオブジェクトでも同じである（ ``70bc280b`` で確認）。
先頭選択は後ろに例がある場合に、最後選択は結果の前に例がある場合や結果が後から訂正された場合に有利だが、先頭選択で後続の例を必ず排除できるわけではない。
位置だけでは意図を判定できないため、保証が必要なら結果専用の境界を設けるか、曖昧な複数候補を拒否するかを別途決める。

JSONC・JSON5 と例示の境界
-------------------------

行コメントや末尾カンマなどを含む JSONC・JSON5 の候補は、有効な JSON としては採らない。例の外で不正な結果候補と判定されれば拒否し、ルール 2 で定めた明示的な例の中では読み飛ばす。
``70bc280b`` では、閉じた ``jsonc`` ・ ``json5`` フェンス内のこうした候補は例ではなく結果候補として扱われる。正常な結果が先にあっても、両方式とも ``None`` （ ``malformed_candidate`` ）を返し、応答全体を拒否する。
先頭・最後を切り替えても、この境界や構文の扱いは変わらない。任意の Markdown や疑似言語を完全に解析することは保証しない。

非 JSON の例で対のない引用符を読み直す処理
------------------------------------------

`#920 <https://github.com/usaturn/agent-workspace/issues/920>`__ に対応した `PR #1108 <https://github.com/usaturn/agent-workspace/pull/1108>`__ は 2026-11-18 にマージされた（ `5f70e7a <https://github.com/usaturn/agent-workspace/commit/5f70e7a16458b578a8aa09bc3d123e202091d23f>`__ ）。以下は ``70bc280b`` 時点で残る制約であり、細かな判定を今後も維持するという仕様ではない。

- **現行の挙動:** ルール 2 で定めた明示的な例の中で、対のない二重引用符のため壊れた候補の範囲が例の終わりまで続くことがある。その場合、引用符で始まる文字列がその行の中で終わるものとして読み直す。後続のオブジェクトを隠していた引用符が、空白を挟まず文字や数字の直後にあれば、読み直しで見つけたオブジェクトを独立した候補として扱う（ ``_reread_frees_result`` と ``_follows_word`` ）。
- **既知の制約:** その引用符が実際には文字列の始まりだった場合、文字列中のサンプルを結果として採ることがある。たとえば ``{"note": x"本文 }`` や ``x" 本文`` 、全角数字の直後の引用符、C++ の raw 文字列の ``R"(`` 、Python の ``f"`` でもこの判定が起きうる。先頭選択の codex・cursor では、例の後ろにある本物の結果より先にサンプルを採る。PR の変更前（ `3f210da <https://github.com/usaturn/agent-workspace/commit/3f210da42ae95ee38f7e8c622f6b73acbc1131b9>`__ ）には、サンプルだけなら ``response_failed`` となり、本物の結果が後ろにあればそちらを採っていた。
- **受け入れた理由:** この読み直しは、#920 で扱ったインチ記号（ ``27" monitor`` ）に対処するために導入した。実際に文字列が始まる場合（ ``x"本文`` ）も、文字や数字の直後に引用符が続く点は同じで、構文だけでは区別できない。利用者はこの制約を割り切りとして受け入れた。詳しくは `PR #1108 の判断記録 <https://github.com/usaturn/agent-workspace/pull/1108#issuecomment-6977139158>`__ を参照。
- **実データ:** 2026-11-18 に確認した実際の応答 11,564 件（各ランタイムのセッション記録にある担当の応答 11,509 件、agent-runner の最終応答 55 件）のうち、読み直しが働いたものは 0 件だった。
- **見直す条件:** 実際の応答で、例の中のサンプルを誤って採用した場合や、codex・cursor が本物の結果の代わりにサンプルを返す場合が観測されたら見直す。

変更するときの手順
==================

選択ポリシー（先頭・最後）、配列の受理、空オブジェクトの扱い、失敗分類、例示の境界を変える場合は、別の Issue として起票し、実装前に次を定めて承認を得る。

- 対象の adapter と、変更後の受け入れ条件。
- 受理・拒否が変わる入力、および選ばれる結果が変わる入力の具体例。
- runner の状態の変化。adapter で結果を作れず ``response_failed`` になる場合と、runner の検査で ``invalid_result`` になる場合を区別する。
- 利用側への移行上の影響。レビュー結果の取り込みなど、選ばれた結果や状態に依存する処理を確認する。
- 変更後の挙動を守るテストの要否と確認方法。 `AGENTS.md <../../AGENTS.md>`__ の「テストの採用基準」に従う。

互換性のために例外を残すときは、対象の adapter、維持する挙動、残す理由を文書に記録する。

経緯
====

`#1016 <https://github.com/usaturn/agent-workspace/issues/1016>`__ の調査をもとに、先頭選択が導入され、共通化後も維持された経緯をまとめる。

- Codex の追加時（ `a02354f <https://github.com/usaturn/agent-workspace/commit/a02354f0a25b339775949f0bf67134cbdb9efd9f>`__ ）と Cursor の追加時（ `c49e4f4 <https://github.com/usaturn/agent-workspace/commit/c49e4f4702823a575bdaae7b534caa1d31df523a>`__ ）は、各 ``{`` から読み取った非空オブジェクトで結果を更新したため、内側のオブジェクトが外側の結果を上書きすることがあった。
- `f70284f <https://github.com/usaturn/agent-workspace/commit/f70284f84969c6acf9991e1dbefc474fde4a3869>`__ で、両 adapter は先頭を返すようになった。目的は外側の結果を保持することであり、後続の例を避けるための保証ではなかった。
- `#877 <https://github.com/usaturn/agent-workspace/issues/877>`__ ・ `PR #886 <https://github.com/usaturn/agent-workspace/pull/886>`__ の `ac4f505 <https://github.com/usaturn/agent-workspace/commit/ac4f5052722896bb19bc68e767b17d4334564355>`__ は、読み取ったコンテナを丸ごと消費する走査を導入した。入れ子を独立した候補にせず、独立した候補の間では訂正を採るために最後を選ぶ。codex と cursor の選択順はこの時点では変えていない。
- `#887 <https://github.com/usaturn/agent-workspace/issues/887>`__ ・ `PR #915 <https://github.com/usaturn/agent-workspace/pull/915>`__ の `9b61a683 <https://github.com/usaturn/agent-workspace/commit/9b61a683f11786ed3e064b13fdc694fccd563fca>`__ で走査を共通化し、codex と cursor の選択順は ``first_json_object`` で維持した。
- 後続の修正: `#919 <https://github.com/usaturn/agent-workspace/issues/919>`__ 、 `#920 <https://github.com/usaturn/agent-workspace/issues/920>`__ 、 `#1011 <https://github.com/usaturn/agent-workspace/issues/1011>`__ 、 `#1012 <https://github.com/usaturn/agent-workspace/issues/1012>`__ 、 `#1013 <https://github.com/usaturn/agent-workspace/issues/1013>`__ 。

`ページの先頭へ <json-results_>`__
