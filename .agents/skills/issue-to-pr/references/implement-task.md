# Task の実装を runner の担当に依頼する（`self` 以外のとき）

`SKILL.md` の 4 章「Task の実装を runner の担当に依頼する（`self` 以外のとき）」の詳細である。runner の担当に任せる run（`implement_task.py check` の `self` が偽）で、最初の依頼を準備する前に読む。最初から `self` の run に適用するのは、5 の 5 の報告の規則だけである。`$SKILL_DIR` はスキルのルート（この `references/` の親）を指す。

`superpowers:subagent-driven-development` を読み、Task を実装するサブエージェントの代わりに、`implement_task.py` で runner の担当に Task を 1 つずつ順に依頼する（並行しない）。司令塔が Task ごとにレビューし、`implement_task.py accept` で取り込んだ commit を `TASK_RECORD` の連鎖に残すため、Plan 全体を 1 回で渡さない。

1. **出力先:** 「実装の作業領域」（[implement-workspace.md](implement-workspace.md)）で作った `IMPLEMENT_SESSION` を使い、依頼ごとにその直下の存在しないパス（例: `<IMPLEMENT_SESSION>/task-2-attempt-1`）を `RUN_DIR` にする（`TASK_RECORD` は `RUN_DIR` の兄弟として `IMPLEMENT_SESSION` の直下に残る。再開のとき、`resume_check.py` は `--state-root` の下の `issue-<N>-implement.*` の直下の `*.record.json` を読み、取り込んだ commit の連鎖を確かめる）。同じ `RUN_DIR` 名は `cleanup` で消した後も再利用しない。`TASK_RECORD` または pending（`<RUN_DIR 名>.pending.json`）が残る名前は、`run` が runner を起動する前に拒否する。ログを後で参照するため `/tmp` の下には置かない
2. **依頼の JSON（`REQUEST_JSON`）:** 次の 8 項目だけを書く。依頼の前に `implement_task.py isolate --implement-session "$IMPLEMENT_SESSION" --git-root "$TARGET_ROOT"` を実行し（`SKILL.md` の 4 章「採用した SHA との照合と隔離」）、出力の `worktree` を `repository` に、出力の `adopted` を `revision` にする（ずれが無ければ今の worktree・採用した SHA のまま）。
   - `repository`: 作業 worktree の root の絶対パス（上の `isolate` の出力の `worktree`）。`revision`: 採用した SHA の完全な SHA（今の HEAD ではない。未 commit の変更を残さない）。`branch`: この run の branch（Spec の決定記録の「作業場所」の branch。`run` は今の作業 worktree の branch がこれと違うときも、起動の前に終了コード 2 で拒否する）
   - `task`: Plan のその Task の見出し（`Task <n>: <名前>`）で始める 1 行の Task 名。指摘の修正・依頼し直しの依頼も、見出しそのものを `task` にし、後ろに区別を足さない。区別は `RUN_DIR` の名前と台帳の行、`prompt` に書く（`SKILL.md` の 4 章「連鎖で引き継いだ再開」の「Task 名の対応付け」は、`no_changes` の記録を見出しと一致するときだけ使う）。`allowed_files`: Plan のその Task の担当ファイル（root からの相対パス。`/` で終わればディレクトリ）
   - `commit_message`: Plan の commit の手順のメッセージ（担当が commit できなかったときに helper が使う）
   - `prompt`: 担当がそれだけで作業できる依頼。Plan のその Task の全文、Spec の関係する節、受け入れ基準（Task をレビューする担当と同じもの）、実行する関連テストと静的チェック、テストの要否と理由。担当がどのスキルを読めるかはランタイムで違うので、スキルを前提にしない。作業範囲・禁止事項・返す JSON の形は helper が足す
   - `red`（省略可能）: 足したテストの RED の指定。Plan のその Task の「テストの要否」が「書く」なら `{"pytest": {"argv": [...], "tests": [...], "support": [...], "cases": [...]}}` を書く（`argv` は pytest を起動する argv の前半。一時 worktree には `.venv` が無いので `uv run --project tools/devenv --locked pytest -c tools/devenv/pyproject.toml --rootdir .` のように同期する形にする。`tests` は足す・変えるテストのファイル。`support` には足す・変える conftest・fixture などテストケースを含まない補助だけを入れる。テストケースを含むファイルは `tests` に入れる。`support` に入れたファイルのケースは確認されない。`cases` は分かれば RED になるべきケースの node id。分からなければ省き、`accept --red` で確定する）。「書かない」Task は省略する。`accept` は、テストらしい名前（`test_*`・`test-*`・`*_test.*`・`*.test.*`・`*.spec.*`・`conftest.py`、`test`・`tests`・`__tests__`・`spec` の下）のファイルを追加・変更した Task を、指定でそのパスを覆わない限り取り込まない。RED の確認の pytest には、`PATH`・`HOME`・`LANG`・`LC_*` のほか、uv の場所や Python の選択（`UV_CACHE_DIR`・`UV_PYTHON_PREFERENCE` など）、XDG のディレクトリ（`XDG_CACHE_HOME` など）、ブラウザの置き場所（`PLAYWRIGHT_BROWSERS_PATH`）に使う許可リストの環境変数だけを引き継ぐ。資格情報らしい名前の変数と、URL に資格情報を含む値は渡さない。

   `red.pytest` を指定すると、helper はテストを先に書き、各ケースが実装前に本体で失敗することを確かめるよう依頼文に足す。実装し直さず結果だけを出し直す `resubmit` ではこの指示を足さない（`include_red=False`）。取り込み前の確認はどちらも `accept` で行う。
3. **依頼:** 「失敗からの復旧」の「新しい依頼の前の照合」で、前の依頼が残っていないか確かめる。依頼を出す前に、台帳（`<IMPLEMENT_SESSION>/progress.md`）に `- Task <n> dispatched: RUN_DIR <RUN_DIR の絶対パス>` を書く（指摘の修正・依頼し直しも同じ。「実装の作業領域」（[implement-workspace.md](implement-workspace.md)）の「台帳の書き方」）。依頼は同期で終わるまで待つ（`implement` の役割の期限は 90 分。`monitoring-long-tasks` で監視する）。

   ```bash
   set -o pipefail
   uv run --project "$PARENT/tools/devenv" --locked python "$PARENT/tools/agent_runner/with_keys.py" -- \
     python "$SKILL_DIR/scripts/implement_task.py" run \
     --request "$REQUEST_JSON" --output-dir "$RUN_DIR" [--implement <値>] \
     | tee "$IMPLEMENT_SESSION/<RUN_DIR 名>.run.json"
   ```

   `with_keys.py` は、ランチャー起動セッションでも runner に key を届ける wrapper である（`.devcontainer/README.md` の「API トークン」節）。`run` の標準出力は `RUN_DIR` の兄弟の `"$IMPLEMENT_SESSION/<RUN_DIR 名>.run.json"` に保存し（`cleanup` が `RUN_DIR` を消すため中に入れない）、`set -o pipefail` で `run` の終了コードを保ったまま終了コード（0・1・2）で分岐する（終了コード 2 は 5 の「`run` が戻らなかったとき・終了コード 2 のとき」を参照）。`recovery` はこの `.run.json` の出力のほか、`task.json` と、`cleanup` の後の `TASK_RECORD` の `summary.recovery` にも残る。`--implement` は利用者が指定したときだけ付け、再依頼・指摘の修正の依頼でも最初と同じ `--implement` を渡す（`--implement` を付けると、helper は担当を固定したものとして `recovery.takeover` を偽にする）。

   出力の `verdict` で次を決める。次の依頼を出す前・引き取る前・止まる前に、その依頼の `RUN_DIR` を 5 のとおり片付ける（`stop_unconfirmed` で止まるときは片付けない）。verdict の処理を終えたら、その結果を台帳に書く（「実装の作業領域」（[implement-workspace.md](implement-workspace.md)）の「台帳の書き方」）。

   | `verdict` | 次の操作 |
   | --- | --- |
   | `importable` | まず出力の `recovery.blockers` を見る。`sensitive_paths` があれば、出力の `attempts[]`（TASK_RECORD では `summary.attempts[]`）の `sensitive_paths` で試行とファイルを確かめる。receipt・export とその試行の標準出力は読まず、依頼文・報告・PR に内容を写さず、消さない。`accept` せず、5 の `cleanup` で `sensitive_paths` の無い取り込み対象の commit を ref に保全する。`sensitive_paths` のある試行は ref を作らず領域を残す。runner は隔離を提供せず、未加工のファイルを後の担当も読める。implement には redact や隔離の操作が無いので最終停止 3 とし、`blockers`・保全した ref・残した領域とファイルのパスを報告する。`pinned`（`--implement` で担当を固定したので引き取れないことを示すだけ）と、`awaiting_authentication`・`awaiting_approval`（先行の試行の記録で、runner の `fallback` が成功した）は、取り込みを止めない（`awaiting_*` は最終報告に書く）。`accept` の前に、試行の差分（`git -C <試行の worktree> diff <revision>` と `git -C <試行の worktree> status --porcelain` の未追跡のファイル）を見て、依頼の `red` で足りるか確かめる。足りなければ、依頼の `red` を写して完全な指定（`pytest` を使う場合は `argv`・`tests` も含む）を `<IMPLEMENT_SESSION>/<RUN_DIR 名>.red.json` に書き、`accept --red <そのパス>` で渡す（`--red` は依頼の `red` を置き換える）。足したケースは `cases` に入れる。`support` には conftest・fixture などテストケースを含まない補助だけを入れ、テストケースを含むファイルは `tests` に入れる（`support` に入れたファイルのケースは確認されない）。pytest 以外のテストは、司令塔が候補のテストのファイルだけを `revision` に重ねた状態で失敗し、候補で通ることを実行して確かめる。`manual` の各項目に対象の `paths`、ログの絶対パスを `evidence`、1 行の理由を `reason` として書く。RED の対象の無いテストらしい変更（テストの整理・挙動を変えない書き換え）は `exempt` に `paths` と 1 行の `reason` を書く。削除だけのパスは書かない。Plan が「書く」とした Task がテストを変えずに終わったなら `accept --no-red` で依頼の `red` を取り下げる。続けて下のコマンドで `accept` する。判定を今の状態でやり直し、担当が commit しなかったとき（`helper_commit`）は helper が `commit_message` で commit する。取り込みの前に採用した SHA（`revision`）と作業 worktree のずれ（Task が新しく追跡するパスと重なる ignore されたファイルを含む）を調べ、ずれていれば外部の変更と ignore されたファイルを残して隔離した新しい worktree に取り込む（ずれが無ければ今の worktree）。取り込みの merge は `--ff-only --no-overwrite-ignore` を使い、ignore されたファイルを上書きしない。ずれ無しの worktree への取り込みが止まったら `isolate` で観測し直し、ずれを確認できたときだけ隔離した worktree に取り込み、確認できなければ拒否する。出力の `worktree` を以降の作業 worktree にする。取り込み済みの Task の `accept` のやり直しは何もせずに拒否する |
   | `no_changes` | 取り込むものは無い。まず出力の `recovery.blockers` を見る。`sensitive_paths` があれば、試行とファイルの確認・保全・報告は `importable` の行と同じ。完了にせず、最終停止 3 とする。`pinned`・`awaiting_authentication`・`awaiting_approval` は、完了を止めない（`importable` の行と同じ。`awaiting_*` は最終報告に書く）。Task のレビューで、変更が要らないことを確かめる |
   | `retry`（担当が `BLOCKED`・`NEEDS_CONTEXT`） | `recovery.retry` が偽なら、`recovery.denied_by.retry` の理由ごとに「再依頼を妨げる条件」の表で確かめる。偽というだけでは止まらない。真なら「失敗からの復旧」の原因の表で手段を選ぶ |
   | `rejected`（`outside_changes`（識別した対象以外の監査できない登録）、取り込みの前の確認に反した） | `recovery.retry` が偽なら、`recovery.denied_by.retry` の理由ごとに「再依頼を妨げる条件」の表で確かめる。偽というだけでは止まらない。真なら「失敗からの復旧」の原因の表で手段を選ぶ。取り込まず、`reasons` と判断の理由を最終報告に書く。依頼の記録は 5 の `cleanup` が TASK_RECORD に残す（`stop_unconfirmed` は除く） |
   | `failed`（停止を確認できない、期限切れ・認証待ち・起動の失敗、`fallback` が尽きた。結果の形の誤り（`TaskResult` に合わない）は runner が `fallback` の次の候補を試し、候補が無いか尽きたらここに入る） | まず出力の `recovery` を見る。`recovery.retry` が偽なら、`blockers` を停止の報告に書いてその Task で止まる。真なら、`.agents/recoverable-failures.md` の (d) として下の「失敗からの復旧」で続ける。結果の形の誤り（`invalid_result`・`missing_result`・exit 0 の `response_failed`）の試行を helper が組み立て直せたときは、`verdict` が `importable` になり `reconstruction` が付く（`importable` の行に従い、取り込んだ後の確認は報告の `commands` に頼らず実行し、`reconstruction` を最終報告と PR 本文に書く）。出力に `rejection` が付くときは、`rejected`（帰属の食い違い）でもこの行に従い、表の前と 5 の「前の依頼の `RUN_DIR` を片付けてから新しい依頼を出す」の例外として、元の `RUN_DIR` を `cleanup` する前に、(d) の再依頼として `rejection.next_operations` の順に `implement_task.py resubmit --run-dir <元の RUN_DIR> --attempt <試行> --output-dir <新しい RUN_DIR>`（`--template` は `run` と同じ。`--implement` は付けない）を 1 候補ずつ実行する（台帳の依頼の行・`.run.json` の保存・verdict の処理は `run` と同じ）。最初に `importable` になったものを `accept` し、`importable` 以外の結果や `accept` の拒否ではその候補を使い切ったものとして次の候補へ進む。候補を取り込んだ後か、すべての候補を使い切った後（止まるときは停止の報告の前）に元の `RUN_DIR` を `cleanup` し、使い切ったときは通常の (d) の再依頼へ進む。`cleanup` の `raw_outputs`（原文の保存先）と残した ref を最終報告に書く |

   ```bash
   set -o pipefail
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/implement_task.py" accept \
     --run-dir "$RUN_DIR" [--red <指定のパス> | --no-red] \
     | tee "$IMPLEMENT_SESSION/<RUN_DIR 名>.accept.json"
   ```

   `--red` と `--no-red` はどちらも付けないか、必要な方だけを付ける。`--red` の指定には `pytest` と `manual` を併記できる。pytest の対象が無いときは `pytest` を省き、該当する `manual`・`exempt` だけを書く。

   `accept` は RED の確認で pytest を最大 3 回（コマンドごとの期限は既定 1200 秒、`--red-timeout-seconds` で変える）実行するので、`monitoring-long-tasks` で監視し、終了コード（0・1・2）で分岐する。司令塔のツールの期限で切れたときは、`<RUN_DIR>` の `accept.json`・`red.json`・`import-intent.json` で成否を照合してからやり直す（`.agents/recoverable-failures.md` の (f)）。各実行のログと pytest の報告は `<RUN_DIR>` の `red-<phase>.log`・`red-<phase>.jsonl` に残る。

   `failed` の行の「`blockers` を停止の報告に書いてその Task で止まる」は、次のように読む。`recovery.retry` が偽なら、`recovery.denied_by.retry` の理由ごとに「再依頼を妨げる条件」の表で確かめる。その表で続けられると確かめたら続ける。真なら「失敗からの復旧」の原因の表で手段を選ぶ。結果の形式の手順は `failed` の行のとおり。

   - `run` の出力の `retained_outside_agents_tmp` には、停止を確認した試行の有効な `TaskResult` で担当が残したと申告したパスのうち、解決した絶対パスが親の main worktree の `tmp/agents/` の配下にあると確認できなかったものが、申告どおりの形で入る。取り込みの判定にかかわらず、失敗した試行（`fallback` の前の試行を含む）の申告も入る。`tmp/agents/` 自体は配下に含めず、名前の形やファイルの有無は見ない。この項目は `verdict`・`reasons`・`recovery` に影響せず、取り込み・完了・再依頼の判断には使わない。
   - 空でなければ、Task 名とパスを最終報告（止まるときは停止の報告）に書く。司令塔はそのパスを消さず、移さない。`/tmp` の掃除は `.devcontainer/cleanup-workspace.bash` の役割である。
   - 同じ Task を依頼し直すときは、前の試行が残したファイルをその試行の結果として担当に読ませない。前の試行の `retained_paths`（`retained_outside_agents_tmp` に入ったものを含む）と、`concerns`・`incomplete` に書かれたそれらのパスは `prompt` に写さず、必要なことをパスなしで書く。表の `retry` の行に従って文脈を足すときも同じである。

   **`accept` の拒否:** 終了コード 1（`status: refused`）のときは `reason` で分ける。RED の確認で拒否したとき、`reason` は `red check refused: ` の後ろに理由が `; ` 区切りで並ぶ。`red.json` と出力の `red` の `reasons` で全件を読む。ツリーの不一致・試行の変化で拒否したときは、この接頭辞は付かない。

   | `reason` | 原因 | 次の操作 |
   | --- | --- | --- |
   | `the task was already accepted` | 取り込み済み（出力を失った後のやり直しなど） | `<RUN_DIR>/accept.json`（`cleanup` の後は TASK_RECORD の `accept`）の `commit`・`worktree` を読み、作業 worktree の HEAD からその commit を辿れることを確かめて次へ進む（先端の外部の commit は次の照合で隔離する）。重ねて取り込まない |
   | `not importable (<verdict>): …` | `run` の後に試行の worktree か作業 worktree が変わり、判定が変わった | その verdict の行に従う |
   | `isolation failed`（`isolation` に失敗の結果） | 隔離の失敗 | `SKILL.md` の 4 章「採用した SHA との照合と隔離」の失敗の表で直し、同じ `RUN_DIR` で `accept` をやり直す |
   | `plan.json could not be read`・`plan.json is not an object`・`branch does not match plan.json` | 記録の食い違い | Spec の「作業場所」・Plan・`base.json` を根拠に `plan.json` を作り直す。依頼の `branch` の誤りなら、正しい依頼で新しく依頼する |
   | `the staged paths differ …`・`the helper commit differs …`・`the feature worktree HEAD is not the imported commit …`・`git … failed` | 取り込みの間に試行の worktree・作業 worktree が変わったか、git が失敗した | 両方の HEAD を確かめる。試行の HEAD が `run` の判定時、作業 worktree の HEAD が依頼の `revision` のままなら、`isolate --implement-session` で観測し直して `accept` を 1 回やり直す。試行に helper の commit が残った（元の結果の `commit` が `null` で試行の HEAD が `revision` から進んだ）なら、帰属の食い違いになるので `accept` を重ねない。`cleanup` でその commit を ref に保全して新しく依頼する。依頼文にその commit を示し、取り込み直して完全な SHA を返すよう求める。取り込みは新しい試行の範囲の検査を通す。作業 worktree の HEAD が動き続けるなら書き手を確かめ、他者なら最終停止 3 |
   | `not importable (reconstructed): …` | 組み立て直した試行の HEAD や帰属を確認できない | 新しい依頼にする |
   | `red not confirmed: …` | 足したケースが実装の前でも通るか、本体まで届かない（収集・setup のエラー）。または指定の誤り | `red.json` の `cases` で確かめる。RED にならない既存のケースを `cases` に入れた、補助を `support` に入れ忘れて setup で失敗したなど指定の誤りなら、`accept --red` で直して同じ `RUN_DIR` でやり直す（担当は起動し直さない）。テストの誤りなら、同じ担当に新しい依頼で、テストが実装の前に本体で失敗するよう直させる（`prompt` に理由を書き、まだ無い名前・新しいモジュールの import はケースの本体で参照するよう求める。(d)） |
   | `undeclared new test cases: …`・`red check: test files not covered: …`・`red check: … is not added or modified by the task`・`test files changed without a red check: …`・`red check: cases are not specified`・`red check: manual evidence does not exist: …` | 指定の不足か誤り | 差分を見て `accept --red` の指定を直し、同じ `RUN_DIR` で `accept` をやり直す（担当は起動し直さない） |
   | `green not confirmed: …` | 候補で足したケースが通らない | 同じ担当に修正を依頼する（新しい `RUN_DIR`） |
   | `red check could not run: …`・`red check could not clean up: …` | pytest が起動しなかった・報告が無い・期限切れ、または一時 worktree を外せなかった | `red.json` の `phases` のログで切り分ける。`argv` の誤りなら `accept --red` で直してやり直す。環境の一時的な失敗なら 1 回やり直す。一時 worktree が残ったら `git worktree list --porcelain` で確かめ、AGENTS.md の「一時ファイル・ディレクトリの削除」に従って外す |
   | `red check: the commit tree differs from the verified tree`・`the attempt changed during the red check` | 確認の間に試行が変わったか、commit の hook が内容を変えた | 試行の HEAD と状態を確かめる。hook が原因なら新しい依頼にする。書き手が他者なら最終停止 3 |

   **`accept`・`cleanup` の終了コード 2:** `accept` が `red: invalid red: …` で終了コード 2 になったときは、`--red` のファイルの誤りで、何も記録していない（取り込みも RED の確認もしていない）。依頼の `red` を写して完全な指定（`pytest` を使う場合は `argv`・`tests` も含む）に直し、同じ `RUN_DIR` でやり直す。下の空き容量・権限の扱いとは別である。

   `accept` は merge の直前に、取り込む commit・取り込み先・更新する ref を `RUN_DIR/import-intent.json` に保存する。`accept` が終了コード 2（`status: error`。`accept.json` の保存の失敗など）で終わったら、空き容量・権限などの原因を直し、`cleanup`・`isolate` などほかの操作の前に、同じ `RUN_DIR` で `accept` をやり直す。取り込み済みなら、`accept` はこの記録と実際の取り込み先を照合して accepted を記録し、出力に `recovered: true` を付ける。以降は `importable` の行のとおり続ける。`cleanup` が `the task was imported but accept.json does not record it` で終了コード 2 になったら、同じ `RUN_DIR` で `accept` をやり直してから `cleanup` する。`accept`・`cleanup` が `cannot confirm whether the previous accept imported the task` で終了コード 2 になったら、理由に書かれた取り込み先・branch・試行の worktree を確かめる。この run の範囲で読める状態に戻せればやり直し、戻せなければ記録と資源を保全して最終停止 3 とする。どちらの拒否でも、`cleanup` は試行・ref・`RUN_DIR` に触れていない。

   **失敗からの復旧:**

   `.agents/recoverable-failures.md` の (d) として、失敗を記録し、状態と原因を確かめてから手段を選ぶ。是正後は取り込みの検査・レビュー・検証に戻る。表の右端の番号は同文書の「最終停止の条件」を指す。

   1. **記録:** 失敗のたびに `"$PARENT/.agents/scripts/issue_budget.py" mark --ledger "$LEDGER" --event failure --failure-class reliability --signature d:task-<n>:<要点>` で残す。要点は自由記述でなく、次の有限の分類にする。
      - runner の `state`: `timed_out`・`launch_failed`・`response_failed`・`unsupported`・`interrupted`・`awaiting_authentication`・`awaiting_approval`
      - result の `status`: `BLOCKED`・`NEEDS_CONTEXT`
      - `rejected` の検査: `outside_allowed_files`・`merge_commit`・`not_descendant`・`leftovers`・`report_mismatch`・`no_worktree`・`unreadable_worktree`・`outside_changes`・`attribution`
      - ほかに `stop_unconfirmed`・`sensitive_paths`

   2. **原因ごとの手段:**

      | 観測 | 原因の切り分け | 手段 | 実際に止まる条件 |
      | --- | --- | --- | --- |
      | `retry`（`NEEDS_CONTEXT`） | `result.incomplete` の不足を Spec・Plan・コード・Issue で答えられるか | 調べた答えを依頼文に足して再依頼する（B）。部分の commit は `cleanup` の `preserved_commits` の ref を示して続きに使わせてよい。答えを足しても同じ `signature` が進捗なしで出たら、Task の大きさや前提の欠けを見直し、分割・範囲の縮小を行う。固定でなく `recovery.takeover` が真なら引き取りも評価する | 答えが利用者に留保された判断なら 2 |
      | `retry`（`BLOCKED`） | `result.concerns` で Task の大きさ・期限、環境・道具、Plan・Spec の矛盾、担当ファイルの不足、前の Task の未完了を切り分ける | 大きければ分割・範囲の縮小。環境は委任内で直すか制約を伝える（`.git` に書けないなら commit しない、など）。矛盾は Plan を直す（作るものが変わるなら Spec の決定記録に理由を書く）。担当ファイルが不足していれば、Issue の範囲内で `allowed_files` を足して Plan に記録し、範囲外なら分け方を変える。前の Task が未完了なら順序を直す。担当側の道具・権限が欠け、同じ担当では直らないと分かったら、固定でなく `recovery.takeover` が真なら引き取る | 必要な変更が Issue の範囲を超えるか禁止に当たるなら 4。利用者に留保された判断なら 2 |
      | `failed`（`timed_out`） | 役割の `deadline_seconds` の中で終わらない量か | 分割・範囲の縮小。期限は延ばさない。残した commit は ref を示して続きに使わせてよい | 分割しても進まないなら 1 |
      | `failed`（`launch_failed`・`response_failed`・`fallback` が尽きた。結果の形式の失敗は `failed` の行のとおり） | 出力の `attempts[]`（TASK_RECORD では `summary.attempts[]`）の `state`・`collection_diagnostic`・`preparation_diagnostic` と runner の診断 | 呼び出しや環境の原因を直し、同じ担当に 1 回再依頼する。続くなら、固定でなく `recovery.takeover` が真なら引き取る | 固定した担当で続けば 4 |
      | `failed`（`unsupported`） | 設定の定義元とランタイムの対応 | 再依頼しても同じ非対応になるので再依頼しない。固定でなく `recovery.takeover` が真なら引き取る | 固定した担当なら 4 |
      | `rejected`（`changes outside allowed_files`） | `reasons` の各パスを試行の worktree の `git log --name-status --no-renames <revision>..HEAD -- <path>` と `git diff <revision> HEAD -- <path>` で照合する。途中の commit で変えて戻した、rename の片方が範囲外、ディレクトリ指定の末尾の `/` が無い、非 UTF-8 の名前の扱いなどを切り分ける。誤検出でなければ Task に要る変更かを確かめる | 依頼の指定が誤りなら直す。helper の誤検出なら根拠を記録し、`implement_task.py` の修正が今回の作業範囲に含まれるなら直す。範囲外なら `.agents/recoverable-failures.md` の「原因ごとの復旧の扱い」の 7 として扱い、検査を外さない。必要な変更の漏れで Issue の範囲内なら、Plan の担当ファイルと依頼の `allowed_files` を直して再依頼する。不要な変更なら外すよう原因を伝えて再依頼する。残した commit の ref は示してよいが、取り込みは新しい試行の範囲の検査を通す | 要る変更が Issue の範囲外なら 4 |
      | `rejected`（merge commit・`does not descend`・`uncommitted changes remain`・`changed_files does not match`・`commit equals revision`） | 試行の worktree の中の不備 | `reasons` の全件と残した commit の ref を伝えて再依頼する。直線の履歴にする、残った変更を commit する、報告を直すなど、不備に合った是正を求める | 是正しても進まないなら 1 |
      | `rejected`（`no worktree`・`cannot be read with git`） | 試行の作業領域の欠け | `cleanup` が登録の HEAD を ref に残したら（`preserved_commits`・`retained` の理由）それを示して再依頼する。残せなければ作業のやり直しを依頼する | 進まないなら 1 |

   3. **再依頼を妨げる条件:** `recovery.denied_by.retry` の理由をすべて確かめる。1 つでも最終停止の条件が残れば再依頼しない。

      | 理由 | 確かめること | 続けられるとき | 実際に止まる条件 |
      | --- | --- | --- | --- |
      | `stop_unconfirmed` | 担当がまだ書き込みうるか | implement には停止を確かめ直す操作が無い。起動後の試行の receipt は redact されていない（`sensitive_paths`）。再依頼・引き取り・`cleanup` をせず、`RUN_DIR`・`task.json`・試行の領域のパスを残して報告する | 担当を起動した後の試行（`sensitive_paths` が付く）は 3。起動前の worktree の準備で止まった試行（`preparation_diagnostic` があり、`sensitive_paths` が無い）は、停止を確認できれば作り直せるが、その操作が今は無いので 5。停止の再確認と、停止後の receipt の redact は後続に持ち越す |
      | `sensitive_paths`（どの verdict でも。`importable`・`no_changes` は上の行のとおり） | `attempts[]`（TASK_RECORD では `summary.attempts[]`）で試行とファイルを確かめる | receipt・export・標準出力を読まず、写さず、消さない。解消には runner と同じ secrets で redact し直すか、後の担当が読めない場所への隔離が要る。runner は隔離を提供せず、implement は adapter が試行ごとに足す secrets を組み立て直せない。今は再依頼も引き取りもしない。停止を確認済みなら `cleanup` で該当の試行を ref を作らずに残す（commit は残した worktree の HEAD にある）。ほかの試行の commit は ref に残し、領域のパスと ref に残した commit を分けて報告する | 漏えいの疑いを解消できないので 3。redact・隔離は後続に持ち越す |
      | `awaiting_authentication`・`awaiting_approval` | 人の操作が済んだか（利用者が済ませたと伝えた、launcher の preflight が通る） | 済んだと確かめたら同じ担当に 1 回再依頼する | 人の操作がまだ要るなら 2 |
      | `outside_changes` | 各パスの所有者と、この試行が作ったものでないこと | この試行の成果は採用しない。所有者が試行の外で、登録が落ち着いて起動前の監査が通る状態なら再依頼する。新しい `run` が監査をやり直す | この試行が作った、または所有者を確かめられないなら 3 |
      | `unsupported` | 上の原因の表 | 固定でなく `recovery.takeover` が真なら引き取る | 固定した担当なら 4 |
      | `interrupted` | 中断の主体 | 司令塔のツールの期限やホストの停止が原因と確かめたら、`stop_confirmed` と成果を確かめて (d) として再依頼する。helper は主体を判定できず `retry` を偽にするので、この確認を根拠にする。`recovery.takeover` は偽なので引き取らない | 利用者が中断・中止したなら再開しない（4） |
      | `verdict` | — | `importable`・`no_changes` の行に従う | — |

      `denied_by` では `pinned` は `recovery.denied_by.takeover` にだけ出る。引き取り以外の方法変更を評価する。

      **新しい依頼の前の照合:** どの理由の再依頼でも、分割した Task の依頼でも、Task を問わず実装セッションの前の依頼がすべて止まったことを確かめる。pending（`<名前>.pending.json`）が無く、`task.json` のある `RUN_DIR` に `stop_confirmed` が偽の試行が無く、TASK_RECORD の `cleanup.retained` に `stop not confirmed` で始まる理由が無いことを確認する。読めない `task.json`・TASK_RECORD も停止未確認として扱う。`self-<k>` の作業領域（`start.json`）は対象にしない。`run`・`resubmit` も起動前に照合し、該当すれば終了コード 2（`launched: false`、対象のパスは `unfinished`）で拒否する。残った pending は、`RUN_DIR` が無ければ 5 の「pending だけが残ったとき」で扱い、あれば 5 の「`run` が戻らなかったとき」の手順で扱う。停止未確認の結果は `stop_unconfirmed` の行で扱う。対処した後にもう一度照合し、すべて解消したと確かめるまで新しい依頼を出さない。

   4. **上限と進捗:** 同じ手段・同じ入力での再依頼は、同じ `signature` につき 1 回まで。上限に達しても、文脈の追加、分割・範囲の縮小、担当ファイル・Plan の訂正、作業領域の作り直し、引き取りを評価する。分割した Task の名前は元の Task の見出しで始め、分け方を台帳と Plan の「実行予算」の後ろに書く。

      再依頼は新しい `RUN_DIR` を使い、前の依頼を 5 で片付けてから、台帳に `recovery` の行を書いて出す。是正ごとに原因・変えた入力・再検証の結果（解消した理由、残る理由、完了した Task）をその行に記録する。同じ `signature` が進捗なしで出たら、その是正は使い切ったとする。新しい証拠から入力・手順を具体的に変えた是正を組み立てられる間は続け、組み立てられなくなったら最終停止 1。予算と同じ失敗の数は、新しい依頼・分割した Task・引き取りでもリセットしない。

   5. **引き取り:** `.agents/recoverable-failures.md` の「引き取りと担当の切り替え」の条件をすべて満たし、`recovery.takeover` が真のときだけ行う。偽なら `recovery.denied_by.takeover` を読み、停止・記録の不整合など解消できる理由だけを解消し、新しい依頼の結果で判定し直す。`--implement` で固定した担当は引き取らない。前の依頼を「新しい依頼の前の照合」と同様に照合し、後述の「依頼ごとの記録と後片付け」で TASK_RECORD を残してから、台帳に `taken over by self` の行を書く。

   6. **引き取った後:** この run の残りの Task は `self` で実装する（runner の担当に戻さない）。実行方式は `SKILL.md` の 4 章の 6 の `self` の行で選び直し、担当ファイルがある Task ごとに次の順で行う。

      1. `self-start` で採用した SHA から専用の worktree を作る（終了コード 0、`status: started`）。出力の `run_dir`・`worktree`・`revision`・`branch` を控える。外部の書き手の commit を混ぜないため、共有の作業 worktree では実装しない。

         ```bash
         uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/implement_task.py" self-start \
           --implement-session "$IMPLEMENT_SESSION"
         ```

      2. 専用の worktree で実装し、commit する（TDD は選んだ実装スキルのとおり）。調べて変更が要らないと分かったら commit しない。
      3. 関連テストと静的チェックを実行し、Task のレビュー（SDD の reviewer）を行う。司令塔の自己承認で代えない。指摘を直して commit する。
      4. `record-self` に手順 1 の `run_dir` と `revision` を使う依頼を渡す。`repository` は今の `plan.json` の作業 worktree の実パス、`branch` は `plan.json` の値、`task`・`allowed_files` は Plan のとおり。`commit_message` には Plan のメッセージを、`prompt` には Task の要約を書く。helper はこの 2 項目を形の検査にだけ使う。`--request` と `--checks` はそれぞれ JSON ファイルのパス。`--checks` は `{"commands": [{"argv": ["<program>", "<argument>"]}]}` の形で、関連テストと静的チェックを 1 件以上列挙する。各 `argv` は空でない文字列を 1 要素以上持ち、改行・非 ASCII も使える。

         ```bash
         uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/implement_task.py" record-self \
           --run-dir "<self-start の出力の run_dir>" --request "$REQUEST_JSON" --checks "$CHECKS_JSON" [--timeout-seconds <秒>]
         ```

         helper は専用の worktree ですべての検証を順に実行し、`check-<i>.log` に出力を保存する。期限はコマンドごとに既定 3600 秒。すべて通り、履歴・担当ファイル・検証前後の状態の検査も通ったときだけ取り込んで TASK_RECORD を書く（変更なしなら `no_changes` を記録）。終了コード 0 の `status: recorded` で `task_record` を読み、出力の `worktree` を以降の作業 worktree にする。`retained` があれば報告する。

         終了コード 1（`status: refused`）なら、残った専用の worktree と検証ログを使い、`rejection.errors` の原因を直して手順 3 からやり直す。隔離の失敗は `isolation` を`SKILL.md` の 4 章「採用した SHA との照合と隔離」の失敗の表で扱う。隔離の後は依頼の `repository` を出力の `worktree`（今の `plan.json` の作業 worktree）に作り直す。

         取り込み（`merge --ff-only`）が失敗したら、branch の先端から `import.json` の `commit` を辿れるか確かめる。辿れれば取り込み済みなので、同じ `--run-dir` でやり直して記録する。先端にある外部の commit は次の照合で隔離する。辿れなければ、原因（ignore されたファイルの重なりなど）を直し、同じ `--run-dir` で検証からやり直す。外部の先端は取り込み時の隔離で残す。変更なしの Task では merge しないので、branch の先端によらず同じ `--run-dir` でやり直して記録する。`record-self` が中断・失敗したときは、取り込み済みの commit を隔離で外さないよう、ほかの操作（`isolate --implement-session` を含む）の前に同じ `--run-dir` でやり直す。隔離の失敗や入力の誤りが確認できた場合は、該当する手順で先に原因を直す。

         **`self-start`・`record-self` の終了コード 2（`status: error`）:**

         | `reason` | 次の操作 |
         | --- | --- |
         | `the self task was already recorded` | `self-<k>.record.json` の `accept`（変更なしなら `summary.verdict` が `no_changes`）を読む。作業 worktree の HEAD から `accept.commit`（変更なしなら `revision`）を辿れれば（HEAD がその commit と同じか、その上に外部の commit がある）、完了の行から続ける。先端の外部の commit は次の照合（`isolate --implement-session`）で隔離する |
         | `plan.json` を読めない・`base` が無い・連鎖の記録が食い違う | `SKILL.md` の 4 章「採用した SHA との照合と隔離」の失敗の表の `--implement-session` の行で直し、`self-start` または同じ `--run-dir` の `record-self` をやり直す |
         | `request.revision must match start.json and the adopted revision`・`request.branch must match start.json and plan.json`・`request.repository must match plan.json` | `import.json` があれば取り込み済みで未記録の commit がありうるので、`isolate` を実行しない。依頼の `repository` を今の `plan.json` の `worktree` に作り直し、同じ `--run-dir` でやり直す。`import.json` が無ければ `isolate --implement-session` で観測し直し、`adopted`・`worktree` で依頼を作り直す。採用した SHA が `start.json` の `revision` から進んでいれば、新しい `self-start` からやり直す。前の commit は専用の worktree に残す |
         | `--run-dir` が `self-<k>` でない、`start.json` を読めない、または `the dedicated worktree is missing before import` | 新しい `self-start` からやり直す |
         | `invalid checks: …`・`invalid request: …` | JSON の形を直して実行し直す（(a)） |
         | `timeout-seconds must be finite and positive` | `--timeout-seconds` を有限の正の値に直すか、省略してやり直す（(a)） |
         | `import.json does not match the self task's revision and branch` | 依頼と `start.json`・`plan.json` がこの Task のものかを照合する。入力の誤りなら直し、同じ `--run-dir` でやり直す。`import.json` を書き換えたり `isolate` を先に実行したりしない。取り込みの帰属を確かめられなければ最終停止 3 |
         | `the dedicated worktree is missing but still registered` | AGENTS.md の「一時ファイル・ディレクトリの削除」に従い、専用の worktree の所有と移動の有無を照合する。移動していれば登録を修復する。消えていれば登録の HEAD が `import.json` の `commit` と一致し branch から辿れることを確かめてから、その登録だけを外す。処置後は同じ `--run-dir` でやり直す。照合できなければ最終停止 3 |
         | `the dedicated and feature worktrees must share the same git common directory`・`the feature worktrees in start.json and plan.json are from different repositories`・`start.json does not name this run's dedicated worktree` | `--run-dir` と `plan.json` がこの Task の記録を指すか確かめる。指定の誤りなら直してやり直す。記録や worktree の帰属を確かめられなければ、`start.json` は書き換えず最終停止 3 |
         | `the adopted revision is not a commit in the feature worktree's repository` | 作業 worktree が対象リポジトリか、連鎖の先端がそのリポジトリの commit かを確かめる。`SKILL.md` の 4 章「採用した SHA との照合と隔離」の失敗の表で直して `self-start` をやり直す。対象や SHA を確かめられなければ最終停止 3 |
         | `could not save the self task import intent: …`・`could not save the self task record: …`（`imported`・`worktree` が出る） | 空き容量・権限などの原因を直す。依頼の `repository` を出力の `worktree` に作り直し、同じ `--run-dir` でやり直す。`imported` が真なら branch に取り込み済みの commit があり、helper が `import.json` と照合して続ける。`isolate --implement-session` などほかの操作を先に実行しない |

      5. `record-self` の記録の後にだけ、台帳に完了の行を書く。変更ありは `Task <n>: complete (commits <base7>..<head7>, review clean, self: <TASK_RECORD の絶対パス>)`、変更なしは `Task <n>: complete (no changes, review clean, self: <TASK_RECORD の絶対パス>)`。

      担当ファイルが無い Task（司令塔が行う確認など）は、確認の後に完了の行を書く。`record-self` は使わない。

      記録した commit は連鎖に入る。次の `self-start` も `SKILL.md` の 5 章の `--implement-session` の照合も、司令塔の最後の記録済みの commit を採用する。`SKILL.md` の 5 章で `--repository` の形を使う場合も同じ SHA を渡す。作業 worktree で直接 commit しない。記録していない commit は `--implement-session` の形では外部の commit として外れる。

      **後片付けの時点:** `stop_unconfirmed` で止まるときは `cleanup` を実行しない。ほかの経路で止まるときは 5 のとおり停止の報告の前に片付ける。

      **「停止時の報告」の一覧との関係:** 隔離の失敗、`recovery.retry` が偽の `retry`・`rejected`・`failed`、(d) の方法変更の後も同じ失敗が出た Task が一覧にあっても、上の表と手順で続けられるときは続ける。最終停止に当たるときだけ `SKILL.md` の「停止時の報告」に従う。

   7. **最終停止の記録:** 元の問題、調べた根拠、試した手段と結果、試せなかった手段と理由、残る制約の番号（1〜5）と具体的な条件、保全した成果・資源、再開に要る条件を、停止の報告と台帳に残す（`.agents/recoverable-failures.md` の「最終停止の条件」）。

main worktree の変化と feature worktree の外部の変更は、拒否・再試行・中断の理由にしない（feature worktree のずれは `accept` の隔離で扱う。`SKILL.md` の 4 章「採用した SHA との照合と隔離」）。`accept` の出力の `isolation` が null でないときは、残した worktree（`previous_worktree`）・未 commit の変更のパス（`dirty_paths`）・外部の commit（`external_commits`）・重なったパス（`overlapping_paths`。重なった ignore されたパスを含む）・保全した ref（`refs`）を最終報告（止まるときは停止の報告）と PR 本文に書く。司令塔は外部の変更を見て、Issue の作業に当たるものがあれば新しい Task として依頼する（`prompt` に ref・パスを書く）。`dirty_paths` などの表示用の名前を、実際のパスとして `prompt` に写さない。UTF-8 として読めないバイトと、文字どおり `\xff` などを含む名前は同じ表示になり得るため、残した worktree か保全した ref で元のパスを確かめてから、その確認方法と一緒に書く。当たらなければ残して報告する。片付け（ロックの解除・worktree の削除・ref の削除）は利用者が決める。司令塔はロックを解除せず、ref を消さない。

4. **確認とレビュー:** 取り込んだ後、`accept` の出力の `worktree`（以降の作業 worktree）で関連テストと静的チェックを実行し、SDD の Task のレビューを行う。Task のレビューでは、`accept` の出力の `red`（`state`・`source`・`coverage`・`cases`・`manual`・`exempt`）も確かめる。`state` は `confirmed`（指定した確認を通過）・`refused`（拒否）・`not_required`（確認不要）、`source` は `request`（依頼）・`accept`（`--red`）・`withdrawn`（`--no-red`）・`none`（指定なし）を示す。pytest の対象は `cases[].confirmed` と `undeclared` も確認する。`exempt`・`manual` の理由が受け入れ基準に合うか、名前を変えずに中身を置き換えたケースが `cases` に入っているか（helper はこれを検出しない）を差分と照合する。関連テスト・静的チェックが失敗したら、`.agents/recoverable-failures.md` の (e) に従い原因を確かめ、この run の変更が原因なら同じ担当への修正の依頼（新しい `RUN_DIR`。再試行・上限・方法変更は (e) と 3 の「失敗からの復旧」に従う）にする。Task のレビューが済んだら、台帳に完了の行を書く（「実装の作業領域」（[implement-workspace.md](implement-workspace.md)）の「台帳の書き方」）。指摘の修正も同じ担当に新しい依頼として出す（新しい `RUN_DIR`。`revision` は取り込んだ後の採用した SHA。次の依頼の前の `isolate --implement-session` の出力の `adopted`）
5. **依頼ごとの記録と後片付け:** 依頼し直し（`retry`・`rejected`・`failed`）も指摘の修正も、それぞれ 1 つの依頼として数える。1 つの依頼の `verdict` を処理し終えるたびに、その依頼の `RUN_DIR` について次の順に行う。依頼し直すときも、前の依頼の `RUN_DIR` を片付けてから新しい依頼を出す（Task の最後にまとめると、止まる経路で前の依頼の runner の worktree の登録が残る）
   1. `stop_unconfirmed` で止まるときは `cleanup` しない。それ以外では `implement_task.py cleanup --run-dir "$RUN_DIR"` を実行する。時点は、`importable` は `accept` の後（取り込めなかった場合も）（`accept` が終了コード 2 で終わったときは、上の「`accept`・`cleanup` の終了コード 2」のやり直しを先に行う）、`no_changes`・再依頼や引き取りに進む `retry`・`rejected`・`failed` は verdict の処理の直後（次の依頼や引き取りの書き込みの前）。`sensitive_paths` で `accept` せずに止まる場合を含め、最終停止に当たるときは停止の報告の前に行う
   2. `run` は runner を起動する前に、`RUN_DIR` の兄弟に pending（`<RUN_DIR 名>.pending.json`）を書き、`task.json` を書いた後に消す。pending には `schema_version` と依頼の識別情報（Task 名（`task`）・`repository`・`revision`・`branch`・`owner`）だけを入れ、`prompt` は入れない。

      `cleanup` は `task.json` と、存在すれば `accept.json` を読み、必要な形を検証する。`accept.json` が accepted でなく `import-intent.json` があるときは、試行に触れる前に実際の取り込み先と照合し、取り込み済みか照合できなければ何も変えずに終了コード 2 で止まる。`task.json` が無いか読めないときは拒否する。停止を確認した試行の worktree を外す前に、試行の HEAD がどの ref からも辿れなければ、`refs/agent-attempts/<run_id>/<request_id>/attempt-<n>` を作って残し、`TASK_RECORD` の `cleanup.preserved_commits`（`path`・`commit`・`ref`）と stdout に記録する。ref を残せなければ worktree を外さず `retained` に理由を残す。

      worktree の本体が消えて Git の登録だけ残る試行（`RUN_DIR` の中を手で消したときなど）は、登録の HEAD が依頼の `revision` と違えば（担当が commit した）、その HEAD を同じ規則で ref に残す。保存した場合は `preserved_commits` に記録し、`retained` の理由に保存先の ref を書く。HEAD が `revision` と同じ試行には ref を作らず、その HEAD がどの ref からも辿れないか、辿れるかを確認できないときは `retained` の理由が HEAD の確認を促す。どの場合も本体の無い登録は外さない。

      `cleanup` は `preserve` が作った `observed` の ref も、Git から読み取れれば `preserved_commits` に記録する。追加したときは `TASK_RECORD` の `summary` と stdout に `sensitive_paths_checked: false` を入れる。

      外せる試行の worktree は force せずに登録を外す。Task 名・`run_dir`・`revision`・`summarize` の結果・accept の結果・`removed_worktrees`/`retained`/`preserved_commits` を `TASK_RECORD`（`RUN_DIR` の兄弟の `<RUN_DIR 名>.record.json`）へ一意な一時ファイル経由で保存する。保存に成功してから、残っている pending があれば消し、`retained` が空なら `RUN_DIR` を消す。保存に失敗したら `RUN_DIR` を消さず、非 0 で終わる

      `cleanup` は、`run` の時点の判定として `task.json` に保存された `retained_outside_agents_tmp` を、判定し直さず `TASK_RECORD` の `summary` に写す。

      `summarize` の結果の `attempts[]` には、試行ごとに `state`・`exit_code`・`stop_confirmed` に加えて `reported_state`、`collection_diagnostic`（`reason`・`terminal`）と `preparation_diagnostic`（`stage`・`reason`）が入る。どちらの診断も有限の分類だけで、生ログ・モデル本文・stderr は含まない。`run` の stdout にも同じ項目が出る。診断は原因の切り分けに使うが、`verdict` や取り込みの採否を上書きしない。再依頼は「失敗からの復旧」の表で判断する。

      - `collection_diagnostic: null` は診断が無いことを表す。診断を付けない runtime（agy 以外）、収集が中断した試行、停止未確認や Devin の export を redact できないなどで収集を実行しなかった試行（このとき `reported_state` も null）、項目の無い旧記録のどれか。
      - 診断があって `reason: null` は、collector の検査がどれも拒否しなかったことを表す。このとき意味を持つのは `terminal` だけで、これは生出力の result が宣言した status の分類（未検証の宣言）であり、成功の根拠にしない。`reason: null` でも `state` と `reported_state` が食い違うことがあり、収集時の状態（`runner.py` の `_collect` で `payload_check` の拒否、および別 adapter が `reason: null` の診断を付けた場合の receipt 識別子不一致・payload の形や空は `invalid_result`。現行 agy では receipt ファイルがあると `reason: "receipt_present"` になるため `reason: null` の `invalid_result` は `payload_check` 拒否に限る。また agy で stderr に認証・承認待ちの診断がある場合は `awaiting_authentication`・`awaiting_approval`）を後段の runner が優先順で上書きしうる。runner の最終判定は、(1) 期限切れは `timed_out`・起動失敗は `launch_failed`、(2) 中断は `interrupted`（いずれも `response_failed` にならず収集時の状態に優先）、(3) 収集時 `success` での receipt の redact 失敗（`sensitive_paths`）は `response_failed`、(4) 非 0 の `exit_code`、または終了 0 でも起こりうるプロセス監視の失敗（上記以外の `process.state`）は、収集時の状態が `awaiting_authentication`・`awaiting_approval`・`interrupted` でなければ `response_failed` に置き換える（`invalid_result` 等も上書き）。なお、停止未確認では収集を実行しないため診断自体が `null` になる。
      - `preparation_diagnostic` は、CLI を起動する前の準備（試行ディレクトリの作成と `git worktree add`）で失敗した試行に runner が付ける分類で、`stage` が失敗した段階（`attempt_directory`・`worktree`）、`reason` がその理由を表す。`null` は、準備が通った後の失敗（CLI の失敗など）、準備を始める前に終わった試行（`unsupported` や、開始前の `interrupted`・`timed_out`）、形の正しくない診断を落とした場合、項目の無い旧記録のどれかである。
   3. 終了コード 1 は、残したもの（`retained`。停止を確認できない試行、`sensitive_paths` のある試行など）があることを示す。それだけでは止まらない。`retained` は `TASK_RECORD` にも残る。完全パスを最終報告（止まるときは停止の報告）に含める。force・`rm -rf` で消さない。本体の無い登録を外すときは、AGENTS.md の「一時ファイル・ディレクトリの削除」の手順に従う。登録を外す前に、`retained` の理由と `preserved_commits` に保存先が記録されていれば、`git -C <repository> rev-parse --verify <ref>` で ref が試行の commit を指していることを確かめる。理由が HEAD の確認を促すときは、登録の HEAD（`git -C <repository> worktree list --porcelain`）を確かめ、必要なら ref に残してから外す
   4. `preserved_commits` があれば、SHA と ref を最終報告（止まるときは停止の報告）に書く。取り出しは `git -C <repository> log <ref>`（`cherry-pick` など）。採るか消すかは利用者が決め、不要なら利用者が `git -C <repository> update-ref -d <ref>` で消す。司令塔は ref を消さず、自動で取り込まない。終了コードの意味（1 は `retained` があるとき）は変わらない
   5. stdout の `task_record` の絶対パスを読み、最終報告（止まるときは停止の報告）に書く。`TASK_RECORD` が残る `IMPLEMENT_SESSION` は `rmdir` で消さず、記録のある `IMPLEMENT_SESSION` の完全パスを報告する。空になったセッションだけ `rmdir` で消してよい

   **`run` が戻らなかったとき・終了コード 2 のとき:** 司令塔のセッションやホストが止まって `run` が戻らなかったときは、下の `launched` が真の場合と同じように扱う。`RUN_DIR` があり、`task.json` が読めるなら通常の手順に戻る。出力を失ったときは `task.json` の `recovery` を読む。`cleanup` の後は TASK_RECORD の `summary.recovery` を読む。`RUN_DIR` はあるが読める `task.json` が無ければ、`preserve` で保全して最終停止 3 とする。`RUN_DIR` が無く pending だけなら、例外として下の「pending だけが残ったとき」に従う。

   `run`・`resubmit` が終了コード 2（`status: error`）で終わったときは `launched` で分ける。真（キーが無い旧版も真とする）なら、担当を起動した可能性がある。読める `task.json` があるときは通常の手順に戻る。無ければ、`RUN_DIR` があるときは下の `preserve` の手順で保全し、pending だけなら退避せずそのまま残す。`RUN_DIR` も pending も無く、その `RUN_DIR` の下に worktree の登録も無い（`git worktree list --porcelain`）ときだけ、作業領域が作られず担当は起動していないと判断し、原因を確かめて 1 回実行し直す。それ以外は試行の停止を確かめられないので、再依頼・引き取り・別名での実行をせず、最終停止 3 として保全したものを報告する。

   `launched` が偽なら起動前の拒否で、何も起動していない。`unfinished` が出たときは、「失敗からの復旧」の「新しい依頼の前の照合」に従う。それ以外は `reason` で分ける。`check` は起動しないので `launched` は出ない。`SKILL.md` の 2 章の実装担当の設定検査でも `config: …` の行を適用し、値の写し違いを直せるときは止まらず同じ指定で検査をやり直す。

   | `reason` | 原因 | 次の操作 |
   | --- | --- | --- |
   | `config: …`（`check` も同じ） | 渡した `--implement`・`--template` | `resolve_issue.py` の `implement` と雛形のパスを渡した値と比べる。司令塔の写し違いなら利用者の値に直して実行し直す（(a)）。同じなら利用者の指定そのものの拒否なので、意味を読み替えず最終停止 4。`--implement` なしで雛形が拒否されたら設定の定義元を調べ、直すことが Issue の範囲外なら 4 |
   | `invalid request: …` | 依頼の JSON の誤り | 直して実行し直す（(a)） |
   | `branch must be the current branch …`・`revision must be the current HEAD …`・`the feature worktree has uncommitted changes`・`repository must be the root of a linked feature worktree`・`repository is not a readable git checkout` | 作業 worktree のずれか、依頼の値の誤り | `isolate --implement-session` をやり直し、出力の `worktree`・`adopted` で依頼の JSON を作り直す。新しい `RUN_DIR` で実行する |
   | `output directory must be new` | 同名のディレクトリがある | 中を確かめる。`task.json` があれば、その `RUN_DIR` を通常の手順（`accept`・`cleanup`）で扱ってから新しい名前で実行する。pending があれば下の pending の行に従う。どちらも無ければ触らずに新しい名前で実行する |
   | `the output directory name is already used by a task record` | 片付けた依頼の名前 | TASK_RECORD の `cleanup.retained` に `stop not confirmed` で始まる理由が無いことを確かめ、新しい名前で実行する。あれば再依頼せず最終停止 3 |
   | `the output directory name is already used by a pending request` | 同じ名前の依頼が未完了 | 名前を替える前に「`run` が戻らなかったとき」として扱う。`RUN_DIR` があれば読める `task.json` で通常の手順に戻るか、`preserve` で保全して最終停止 3。`RUN_DIR` が無ければ、下の「pending だけが残ったとき」に従う。`owner` の PID が同じ `starttime` で生きていれば待つ。生きておらず登録も無いと確かめたら、その pending だけを `<名前>.pending.json.stale-<unix 秒>` に退避して新しい名前で実行する。確かめられなければ最終停止 3 |
   | `checkout_audit: …` | 登録の監査の失敗 | `checkout_audit` の各パスの所有を確かめる。この run の前の依頼で停止を確認済みなら `cleanup`・`preserve` の手順で片付けてから実行し直す。ほかのセッションの登録なら間をおいて 1 回実行し直す。解消しなければ最終停止 3 |
   | `runner: …`・`OSError` など | 起動前の一時的な失敗か | 原因を確かめ、一時的なら 1 回実行し直す |

   **`preserve` の手順:** `with_keys.py` は要らない。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/implement_task.py" preserve --run-dir "$RUN_DIR"
   ```

   - `preserve` は、登録された試行の HEAD が依頼の `revision` と違い、どの ref からも辿れなければ `refs/agent-attempts/<run_id>/<request_id>/observed/attempt-<n>/<SHA>` に残す。結果の無い依頼として `TASK_RECORD` を保存する（`summary.verdict` は `incomplete`、stdout の `incomplete` は真）。runner の停止は確かめず、worktree の登録・`RUN_DIR`・pending は残す。`retained` に停止未確認の理由が残り、終了コードは 1。担当がまだ動いていても実行してよく、担当が commit を進めた後にやり直してもよい。
   - 読める `task.json` があるため `preserve` が `task.json exists; use cleanup` で拒否したとき（終了コード 2）は、依頼の結果が書かれているので通常の手順に従う。取り込む場合は先に `accept` を行い、`stop_unconfirmed` で止まるときは `cleanup` しない。
   - 司令塔は残った登録を外さず、`retained`（完全パスと理由）・`preserved_commits`（SHA と ref）・`TASK_RECORD` の完全パスを最終報告（止まるときは停止の報告）に書く。`observed` の ref は `sensitive_paths` の検査を経ていない（stdout の `sensitive_paths_checked` が偽）。`cleanup` に引き継いだ ref も含め、push せず、取り込む・公開する前に人が中身を確かめることも報告に書く。
   - 人が片付けるときは、runner と担当が止まっていることを確かめ、`preserve` をもう一度実行する。登録された各試行の worktree の HEAD（`git -C <worktree> rev-parse HEAD`）がどれかの ref から辿れることを `git -C <repository> for-each-ref --contains <HEAD>` で確かめる。必要な未 commit の変更は差分を保存し、`git -C <repository> worktree remove <path>` で force せずに登録を外す。本体の無い登録は上の 3 の手順で扱う。登録が残っていないことを確かめてから `RUN_DIR` と pending を消す。
   - `preserve` が扱うのは、この変更の後の `run` が作った pending があり、`runner.json` の `owner` が pending と一致する `RUN_DIR` だけである。読める `task.json` がある場合以外に拒否されたら（pending が無い古い `RUN_DIR` など）、`RUN_DIR` の完全パスと理由を報告する。人が片付けるときは、runner と担当が止まっていることを確かめ、登録された試行の HEAD がどの ref からも辿れなければ（`git -C <repository> for-each-ref --contains <HEAD>` が正常終了して出力が空）、`git -C <repository> update-ref refs/agent-attempts/manual/<RUN_DIR 名>/<request_id>/attempt-<n> <HEAD> ""` で残す。HEAD が ref に残っていることを確認できなければ登録を外さない。確認できたら、必要な未 commit の変更を差分として保存してから、force せずに登録を外す。

   **pending だけが残ったとき:** `RUN_DIR` が無ければ `preserve` の対象外である。前の依頼の終了コード 2 の出力が `launched` 真（キーが無い旧版を含む）なら、上のとおり最終停止 3 とし、pending は退避しない。それ以外は、pending の `owner` の PID が同じ `starttime` で生きているかを `/proc/<pid>/stat` で確かめる。生きていれば、その `run` が終わるまで待ち、結果と残った記録を確かめ直す。生きていないことと、その `RUN_DIR` の下に worktree の登録が無いこと（`git worktree list --porcelain`）の両方を確かめたら、司令塔がその pending だけを `<名前>.pending.json.stale-<unix 秒>` に名前を変えて退避する。削除や上書きはしない。起動前に照合する pending は `*.pending.json` だけである。退避後に実装セッションを照合し直し、ほかに停止未確認の依頼が無ければ新しい名前で実行する。PID 名前空間が違うなどで確かめられない、登録が残る、または退避できないときは、新しい依頼も引き取りもせず最終停止 3 とし、残ったパスと理由を報告する。

   `cleanup` が TASK_RECORD の保存に失敗したら、`RUN_DIR` と `task.json`・`accept.json` を残す（`rm -rf` しない）。実装セッションの空き容量・権限などの原因を確かめ、この run の範囲で直せたら、同じ `RUN_DIR` で `cleanup` を 1 回やり直す。`task.json` が残るのでやり直せる。前に外した登録は `removed_worktrees` に載らないことがあるが、ref に残した commit は記録される。直せないか、やり直しても失敗したら、連鎖と再開の照合に必要な記録を確保できないので最終停止 3 とし、完全パスを報告する。

引き取り・切り替えは `.agents/recoverable-failures.md` の「引き取りと担当の切り替え」の条件に当たるときだけ行う（`--implement` で固定した担当は引き取らず、割り当てに無い別の agent へ切り替えない）。止まった Task の後の Task・最後の全体レビュー・PR には進まない。すべての Task を取り込めたとき（引き取りの後に残りを `self` で終えたときを含む）の最後の全体レビューと PR は、`self` のときと同じ。
