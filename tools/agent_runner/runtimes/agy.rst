agy ランタイム（Antigravity CLI）
=================================

``runtime = "agy"`` の adapter（``tools.agent_runner.adapters.agy``）の起動と判定を示す。
2026-11-13 に Dev Container の実機 CLI ``1.5.8`` で確認した stream-json 形式に基づく。
通常のテストは ``tools.test_support.agy`` の fake を実プロセスとして起動し、実 agy・認証・ネットワークを使わない。

起動と入力
----------

``prepare`` はローカル処理だけを行い、次の argv と stdin を返す。

.. code-block:: text

   <agent.command...> --input-format stream-json --output-format stream-json \
     --model <agent.model> --dangerously-skip-permissions <agent.args...>

``agent.command`` は複数要素のラッパーもそのまま使う。shell は使わず、本文を argv に含めない。
``agent.effort`` から ``--effort`` は生成しない。必要な effort は利用者が指定する model slug に含める。
モデル一覧・別名変換・暗黙の代替は adapter に持たせない。
``agent.args`` で入力形式や継続会話などを意図的に変えた場合は、単発実行の保証対象外になる。

stdin は UTF-8 の NDJSON で、次の user event をちょうど 1 件送って閉じる。
改行・日本語・引用符は JSON の serialize により保持する。

.. code-block:: json

   {"event":"user","message":{"content":"依頼本文\n次の行"}}

content は ``request_prompt(request.prompt, request.result_shape)`` に必要なスキルの指示を改行で結合したもの。
JSON の役割には既存の単一 JSON object を求める指示が加わる。text の役割にはこの指示を加えない。

常に ``--dangerously-skip-permissions`` を付け、無人実行で承認待ちを避ける。
推奨する設定は ``env = ["HOME", "PATH"]`` と ``approval = "noninteractive"``。
adapter は環境変数を追加しない。runner が明示 allowlist・Git routing の除外・秘密の秘匿・期限管理を行う。
Google 認証は利用者が別途行う。adapter がログインや再試行を代行することはない。

出力形式
--------

各非空行を厳密な UTF-8 の標準 JSON object として解釈する。
壊れた行・不正な envelope を読み飛ばして成功を救済しない。未知の追加フィールドは許す。
成功候補の構造は次のとおり。tool 使用や複数の agent_response は同じ依頼内で許す。

.. code-block:: json

   {"event":"init","conversation_id":"conversation-a","init":{"model":"observed-model"}}
   {"event":"step_update","step_update":{"conversation_id":"conversation-a","step_index":0,"state":"DONE","step_type":"user_input"}}
   {"event":"step_update","step_update":{"conversation_id":"conversation-a","step_index":1,"state":"DONE","step_type":"agent_response"}}
   {"event":"step_update","step_update":{"conversation_id":"conversation-a","step_index":2,"state":"ACTIVE","step_type":"tool"}}
   {"event":"step_update","step_update":{"conversation_id":"conversation-a","step_index":2,"state":"DONE","step_type":"tool"}}
   {"event":"step_update","step_update":{"conversation_id":"conversation-a","step_index":3,"state":"DONE","step_type":"agent_response","text_delta":"途中の観測"}}
   {"event":"step_update","step_update":{"conversation_id":"conversation-a","step_index":4,"state":"ACTIVE","step_type":"tool"}}
   {"event":"step_update","step_update":{"conversation_id":"conversation-a","step_index":4,"state":"ERROR","step_type":"tool"}}
   {"event":"step_update","step_update":{"conversation_id":"conversation-a","step_index":5,"state":"ERROR","step_type":"tool"}}
   {"event":"step_update","step_update":{"conversation_id":"conversation-a","step_index":6,"state":"DONE","step_type":"agent_response"}}
   {"event":"result","result":{"conversation_id":"conversation-a","status":"SUCCESS","response":"{\"answer\":true}","num_turns":1}}

- 先頭の init は 1 件だけ。トップレベルの conversation_id と init.model は非空文字列であること。
- step_update と末尾の result は init と同じ conversation_id を持つこと。
  重複 result・result 後のイベント・未知 event・途中切れは拒否する。
- step_index は bool でない 0 以上の整数。新規 index は既出の最大値より大きいこと。
  連続性は要求しない。最初の step は user_input で、異なる index の入力はちょうど 1 件。
  agent_response が入力より後に少なくとも 1 件必要である。
- step_type は非空文字列。同じ index の種類を変えず、状態は ACTIVE / DONE / ERROR を受け付ける。
  ERROR は step_type が tool と完全一致する場合だけ許す。tool は初出が ERROR の場合と
  ACTIVE から ERROR へ遷移する場合の両方を受け付ける。
  ERROR は DONE と同じく終端状態であり、同じ index の再更新・種類変更は拒否する。
  ACTIVE の繰り返しと DONE のみの出現は許し、DONE 後の更新は拒否する。
  result の時点で、すべての step が DONE または tool の ERROR であること。
  ACTIVE のまま残る step があれば拒否する。
- tool の ERROR を含む場合、最後の ERROR より大きい index の DONE agent_response を必要とする。
  ERROR の後に応答が続かない stream は、終端 result が SUCCESS でも成功にしない。
- text_delta は途中の観測であり、payload の組み立てには使わない。
  num_turns・duration_seconds・usage は統計情報で、単一依頼の判定根拠にしない。

成功・失敗の判定
----------------

文法と step の完了に加え、次をすべて満たす場合だけ成功にする。

- result.status が SUCCESS、error が省略 / null / 空白だけの文字列。
- finished_reason が省略 / null / 空文字列。未観測の成功値は推測しない。
- 最終 result.response が非空白の文字列。
  text はそのまま保持し、json は共有の ``json_object`` で取り出した object が非空の場合に限って受け付ける（ ``70bc280b`` 時点）。
  抽出の詳細は `JSON 結果の抽出規則 <../json-results.rst>`__ を参照。
- init.model が要求した agent.model と完全一致すること。要求値から観測値を補完しない。
- receipt_path にエントリが無いこと。agy は receipt ファイルを使わない。
  success receipt が置かれても、symlink を含め必ず response_failed にし、成功の根拠にしない。

認証・承認の判定には terminal error の文字列と stderr の明示的な診断だけを使う。
認証要求・認証失敗・無効な credentials 等は awaiting_authentication、承認要求・permission denied 等は
awaiting_approval とする。成功回答や text_delta に現れる認証用語では分類しない。
init が無い ERROR envelope も失敗情報として扱い、JSON に見える response があっても成功にしない。
それ以外の不正出力・未完了・モデル欠落 / 不一致は response_failed。
ここで扱う ERROR は result.status の ERROR であり、tool step の ERROR とは別である。
tool step の ERROR は、その後に完了した agent_response がある場合だけ復旧として受理する。

すべての失敗は AdapterOutcome.state に明示する。成功時だけ現在の request ID を持つ Receipt を
最終 response から作り、返り値として渡す。receipt_path へは書かない。
reported_state は CLI の分類を参考記録として残すもので、受け入れ条件を置き換えない。
非 0 終了・停止未確認・期限切れの最終判定は既存 runner が行う。

拒否理由と終端の診断
--------------------

collect は失敗を後から切り分けられるよう、``AdapterOutcome.collection_diagnostic`` に
有限分類だけを付ける。``tools.agent_runner.models`` の Literal で定義した固定値だけで、
例外文・入力本文・stdout/stderr の本文・result.error の本文・JSON 断片を含めない。
この診断では state・reported_state・receipt・payload の採否を変えない。

収集の走査が ``result`` に達して文字列の ``response`` を取得したら、後続の検査で拒否する場合も ``response_sink.text`` に入れる。
先に拒否して ``result`` に届かない場合など、本文を取得できなければ ``response_missing`` とする。
未完了の理由や空の JSON object の拒否（``invalid_response``）は ``collection`` に記録し、``response_not_completed`` は使わない。

- ``reason`` は最初に拒否した検査の分類で、成功時は null。値は unreadable_output /
  malformed_json / unsupported_event / event_after_result / duplicate_init /
  step_before_init / missing_init / invalid_init / invalid_step / invalid_result /
  conversation_mismatch / incomplete_stream / incomplete_steps / model_mismatch /
  unsuccessful_result / unsupported_finished_reason / invalid_response /
  receipt_present / receipt_unavailable のいずれか。
- ``terminal`` は生出力の result が宣言した status の分類で、success / error / other /
  ambiguous / absent / unreadable のいずれか。拒否の後も診断目的だけで走査し、
  元の Stream・receipt・state・reported_state は更新しない。ambiguous は重複した result や
  形の不正、unreadable は判読できない出力、absent は result が無いことを示す。
- ``terminal`` はいずれも検証済みの成功ではなく、成功の根拠にしない。
  未知・重複・他の会話の result は正常の証明として扱わない。

この診断は ``Attempt.collection_diagnostic`` として review.json の batch に残る。
実装 Task（issue-to-pr の ``implement_task.py``）では、cleanup が ``TASK_RECORD`` の
``summary.attempts[]`` に ``collection_diagnostic`` と ``reported_state`` を残す。
既存 cleanup は runner の worktree と出力先だけを削除するため、生ログを消した後も分類を読める。

実観測の identity
-----------------

- model は init.model のみ、session_id は対応するトップレベルの conversation_id のみから取得する。
  モデル不一致でも観測した値を残し、要求 model で置き換えない。
- provider / effort / cli_version はその run のイベントから確実に観測できないため null。
  実機の版をこの文書に記録することと、各 run の identity を推測することは分ける。
- skill_versions は空 map。ファイルの存在やスキルの使用指示だけでは、読み込み済みの版を証明できない。
- denied_tools は対応する確かな観測が無いため空。成功判定には使わない。

スキルの指定と native 探索
--------------------------

公式資料は ``.agents/skills``、親ディレクトリから repository root まで、個人・plugin の配置を探索すると説明する。
``agent.skill_sources`` の既定は空のままで、adapter 独自の native 探索・コピー・hash 推測は行わない。
``role.skills = []`` なら CLI の native 探索に任せる。

必須スキルを ``role.skills`` に指定した場合は、全件を起動前に解決する。

- 名前は ``skills.configured_skill_paths`` で、設定順の最初の既存 ``<source>/<name>/SKILL.md`` を使う。
  source は work_dir 相対または絶対パス。既存 helper の source 内制限に従い、source 外へ出る symlink は採用しない。
  解決できた名前には ``skills.prompt_lines``（prefix なし）の指示を渡す。
- 明示パスは実在する SKILL.md またはそれを含むディレクトリ。
  絶対パスと work_dir 基準の相対パス（例: ``./my-skill``）を受け付ける。
  名前として未解決でも、work_dir 直下の実在するスキルディレクトリなら明示パスとして扱う。
  検証した絶対パスを読むよう指示し、設定 source の内側にあることは要求しない。
- 必須指定を解決できなければ prepare が ValueError を出し、runner は launch_failed にする。
  未確認のパスをモデルに探させたり、必須名を黙って無視したりしない。
  native 探索にしかない名前を必須指定するには、明示 skill_sources または実在するパスの設定が必要。

これは「使用を依頼する」ための伝達であり、読込み完了や版の証明ではない。

実機で確認した範囲と制約
------------------------

CLI 1.5.8 では、上記 stream 入力を stdin へ 1 件送って閉じると、1 ターンの result を出して終了した。
日本語・改行・引用符を含む JSON 指示は exit 0（約 9 秒）。
未知モデルは ERROR envelope と exit 1（約 4.9 秒）、一時 HOME での未認証は ERROR envelope と
stderr の authentication required、exit 1（約 0.7 秒）を観測した。
``-p`` を bool flag とみなす方式は次の flag を prompt として消費して exit 2 になり、採用していない。
これは入出力のスモークであり、全モデルの評価や、この adapter 経由の全機能の実機検証ではない。
通常の回帰検証は実測に沿った fake を使う。

保存済みの実 stream（#971 の local-run、154 イベント）では、``read_file`` の tool step が
ACTIVE から ERROR へ遷移した後、同じ会話で agent_response が続き、終端 result は SUCCESS だった。
この stream を変更せずに collector へ通すと、JSON / text の両方で最終 payload を保持して受理し、
ERROR の後の応答を欠く変形は受理しなかった。
これは 1 件の保存 stream の観測であり、ERROR の発生理由や全モデルの挙動を網羅しない。
公式資料は headless CLI の入出力と終端 status を説明するもので、この adapter の step 受理条件や
tool ERROR 後の復旧条件を定義するものではない。状態遷移は実観測に合わせた collector の条件であり、
公式仕様の保証ではない。

``writes = false`` は runner の指示であり、読み取り専用 sandbox を保証しない。
CLI に sandbox flag があることも、その保証にはならない。review-verify の許可リストには追加しない。
新 sandbox、CLI/backend の虚偽報告、回答の意味的な正しさ、意図的な command / args 差替えは防御範囲外。

共有のバックグラウンドのプロセス
--------------------------------

2026-11-18〜19 に Issue #1071 の観測をした（agy 1.5.11）。方法は probe
（``tools.agent_runner.evals.issue_1071_probe``）で runner の CLI を包み、
runner が送った signal と supervisor の子孫を記録する。起動の例は
`「期限と保持」 <../interfaces.rst>`_ にある。依頼は ``roles.inspect``
（``result_shape = "json"``、読み取りだけ）で、``git rev-parse HEAD`` を 1 回
実行させた。

観測した起動経路は ``agy_gemini4-argon_high``（``agy``）。agy のほかの agent も
同じ ``command`` で起動する。success、exit 0、stop_confirmed true、52.4 秒
（gemini-4-argon-high）。runner の送信は 0 件。CLI の本体が TCP の port を 2 つ
listen し、CLI とともに終わった。MCP server（``npm exec @upsta…`` → ``node``。
stdio で CLI の子）も CLI とともに終わった。短命の setsid の ``agy`` の補助
（約 0.9 秒）も自分で終わった。listen している TCP の port は CLI の本体自身
のもので、CLI とともに終わり、runner の送信は受けていない。担当専用。

試行の前後とも remote-control の daemon は動いていない。

ヘルプには ``agy remote-control start/status/stop``（remote-control の daemon。
この container では systemd が無いので status も取れない）がある。adapter は
``agy ...`` を使い、remote-control を使わない。

未観測の起動経路: runner の起動（``agy``）には無い。daemon を使う
remote-control は adapter が使わない起動経路で、観測していない。

公式資料
--------

- `Headless CLI <https://antigravity.google/docs/cli/headless>`_
- `Skills <https://antigravity.google/docs/skills/>`_
- `Customization discovery <https://antigravity.google/docs/customization-discovery/>`_
- `Antigravity CLI repository <https://github.com/google-antigravity/antigravity-cli>`_
