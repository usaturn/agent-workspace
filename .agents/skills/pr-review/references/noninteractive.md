# 非対話レビューの入口と結果

## 入力

対話・非対話とも `scripts/review_run.py prepare` → 固定された全体差分のレビュー → `complete` の順を使う。loop用の文字列で手順を切り替えない。ランナーの Request / Receipt / Result は [agent-runner](../../../../tools/agent_runner/interfaces.rst) のまま。この文書の結果は Receipt.payload に入るJSON objectであり、Receiptやresult.jsonをworkerが自作するものではない。

| 引数 | 意味 |
|---|---|
| `--pr` | 必須。番号・`#番号`は親origin、URLはそのrepo。非対話で欠けたらfailed。別repoの同じ番号を探さない |
| `--runtime` | 必須。claude-code / devin / pi / codex / cursor / agy |
| `--model-name` | 現runtimeが提示した正確なモデルだけ。Codexは省略。Piは省略すれば実PI_MODELを使うがPI_PROVIDERも必須。agyは通常省略（helperが同じattemptのinitから観測）。明示時は観測値との一致が必要。指定値の不一致は拒否 |
| `--request` | runnerが渡した実Request JSON。run_id/request_id/agent_id/roleを使用し、work_dir=cwd、result_shape=jsonを照合。agyでは必須（model/sessionの観測元は同じattemptのstdout）。非runnerなら省略し未観測をunknownにする |
| `--review-commit` | 任意の40桁SHA。省略はresolve時のPR head。明示指定はPR全体の対象commitであり、commit単体diffの指定ではない |
| `--source-root` | 対象commitを持つmain checkout（linked worktreeではない）。origin設定がPR base repoと一致すること。linked worktreeの未push commitはGitオブジェクトを共有するmain checkoutから読む。linked worktreeからは`git worktree list`の先頭等の既存main確認手順でmain checkoutを特定して渡す。省略は登録checkoutか一時clone |
| `--records-comments` | 任意。PRコメントの全ページJSON（`gh api --paginate --slurp`の結果）。ローカル判断の記録も渡せる。共有parserで対象PRを照合・集約。省略なら同じPRのコメントを全ページ取得する |
| `--tool-commit` | PR 修正ループの新しい run が固定した完全な SHA。実際の `--request` と、helper 自身の checkout かつ起動 cwd であることを確かめ、state に固定値を保存する。complete と state のある fail は保存値を再検査し、呼び出し側の上書きを受け付けない。state を作る前の fail にも同じ値を渡す |
| `--temp-root` | 任意のセッション親領域。セッション自体はhelperが一意に作り再利用しない |

非対話の自然言語出力は最終JSON1回だけ。挨拶、作業前の宣言、途中説明、JSON後の解説を出さず、ツール呼び出しだけでレビューを進める。Devin headlessのstdoutは途中assistant textも連結する。抑止漏れへの防御としてDevinだけは最終JSONを1つの `json` コードフェンスに載せる（既存adapterが対応済み）。途中にJSONフェンスを出さず、JSONの外に説明を付けない。回収されるobjectの内容は同じ。phaseはdraftのcoverageへ記録する。

runnerのrequestはそのattemptに渡されたものだけを読む。callerがpathを示せばそれを使う。既存runnerでは起動cwdの親の `request.json` がそれに当たる。別attemptのrequestを探索しない。completeも起動時と同じcwdで呼ぶ。レビュー用WTは別の隔離領域であり、そこへcdしたままrequest検査を実行しない。

runnerの役割が `writes=false`（`inspect` など）のとき、その指示はレビュー対象（review用WTの追跡ファイルを含む）・どのcheckoutの追跡ファイル・他担当の成果を変更しないという意味である。helperが管理する実行記録・セッション（WT・backup・draft・state）・正式保存・保存ロック・Gitのworktree登録とref・uvの環境への書き込みはこれに当たらず、callerがrunnerの作業範囲の指示に「Caller-authorized exceptions」として列挙する。列挙は `scripts/review_run.py` の `helper_write_exceptions` にだけ定義し、loop（inspect）とreview-fix-planningの `run_roles.py`（外部に割り当てたself-review）はそれを使って自動で列挙する。追加スクラッチは親の `tmp/agents/pr-review-scratch-<PR>.*` に置く。`--source-root` のcheckoutが親と別のrepositoryなら、helperはreview用WT・ref・objectをそのcheckoutのGit共有ディレクトリに書き、親のGitディレクトリには保存ロックだけを書く。

helperの実行にはpydanticを持つ既存の `tools/devenv` projectを使用する。通常は `TOPLEVEL` を**読んだskillのsource checkoutのroot**にし、`HELPER_ROOT="$TOPLEVEL"`・`UV_PROJECT="$TOPLEVEL/tools/devenv"`・`RUN_HELPER="$HELPER_ROOT/.agents/skills/pr-review/scripts/review_run.py"` とする。PR 修正ループの新しい run の inspect では、依頼文に `tool_commit` があるときだけ、起動した cwd（runner の attempt worktree）を `HELPER_ROOT` にして skill・参照文書・helper の基準とし、`TOPLEVEL` には依頼文の親 checkout を `UV_PROJECT` の Python 環境としてだけ使う。`tool_commit` が無い旧 run は `HELPER_ROOT="$TOPLEVEL"` のまま、依頼文の `tool_root` の版を使う。レビュー対象repoや、指定の無い checkout からhelperやskillの置き場所を推測しない。例えばcallerがfeature版skillを指定したときは、そのfeature版のhelperを使う。uvのPythonは3.14以上、lockを変更しない。

## prepare

読み込んだskillのsource root・PR・runtime・正確なmodelを具体値へ設定して呼ぶ。非対話の例（不要な任意引数は行ごと省く。空の文字列を渡さない）:

```bash
TOOL_ROOT="$TOPLEVEL"
if [ -n "${TOOL_COMMIT:-}" ]; then
  # PR 修正ループの新しい run の inspect。起動した cwd（runner の attempt worktree）を skill・参照文書・helper の基準にする
  HELPER_ROOT="$PWD"
else
  # 旧 run・単独レビュー。skill を読んだ source checkout を基準にする
  HELPER_ROOT="$TOOL_ROOT"
fi
UV_PROJECT="$TOOL_ROOT/tools/devenv"  # 固定 run でも Python 環境だけは親の tools/devenv を使う
RUN_HELPER="$HELPER_ROOT/.agents/skills/pr-review/scripts/review_run.py"
prepare_args=(
  prepare \
  --pr "$PR_ARG" --runtime "$RUNTIME" --model-name "$MODEL_NAME" \
  --request "$REQUEST" \
  --review-commit "$REVIEW_COMMIT" --source-root "$SOURCE_ROOT" \
  --records-comments "$COMMENTS_JSON"
)
if [ -n "${TOOL_COMMIT:-}" ]; then
  prepare_args+=(--tool-commit "$TOOL_COMMIT")
fi
uv run --project "$UV_PROJECT" --locked python "$RUN_HELPER" "${prepare_args[@]}"
```

固定した run では、prepare も complete も `HELPER_ROOT="$PWD"`（起動した cwd）の helper を、`TOOL_ROOT` の `tools/devenv` で実行する。依頼文の末尾の `json` コードフェンスに `tool_root`・`skill`・`helper` と 40 桁の `tool_commit` がある場合、prepare の `--tool-commit` の欠落・不一致は実行記録を作る前に `invocation` で拒否される。`next_operations` が示す SHA を渡して呼び直す。旧 run と単独レビューは `HELPER_ROOT="$TOOL_ROOT"` のまま、helper の HEAD を固定値として補わない。

Codexはmodel-nameを省き、Piも現在envから読むときは省く。agyはmodel-nameを省き、requestを必須で渡す。helperはrequestが属する同じattemptのstdout先頭init（`init.model`とtop-level `conversation_id`）からmodel/sessionを観測する。明示したmodel-nameは観測値と一致しなければならず、initを観測できなければprepareはfailedになる。通常headならreview-commitを省く。非runnerならrequestを省く（agyを除く）。source-rootやrecords-commentsも省略できる。既存の `pr_review_workspace.py create --target` / legacy呼び方は他callerの互換のため残すが、このskillの別手順にはしない。

成功はexit0・`status: prepared`。返されたstate_file / worktree / draft / findings_draft / previous_review / destination / reviewer / reviewed_head / short_head / pr_head / base / records / diff_commandをそのまま使う。モデル名・パス・対象を作り直さない。`short_head` は `reviewed_head` の先頭 12 文字である。prepareはresolve、origin/commit object照合、PR head fetch、API head照合、fresh detached worktree、destination snapshot、merge-base、v2候補scaffoldを作る。merge-base用のbase fetchは、そのfresh worktreeの専用refに固定し、共有の追跡ref・tag・FETCH_HEADを更新しない。専用refは既存helperのworktree cleanupで一緒に消える。

- 本体・参照の変数はprepareの値に対応する。WT=worktree、BASE=base、REVIEWED_HEAD=reviewed_head、SHORT_HEAD=short_head、PR_HEAD=pr_head、PREVIOUS_REVIEW=previous_review（nullなら空）。呼び出しを跨いでシェル変数が残るとは仮定しない。
- `diff_command` は `git -C <WT> diff --find-renames <base>..<reviewed_head>`。全体を読み、変更ファイルは全文を読む。指定commitにliveのgh pr diffを混ぜない。
- 保存名の stem は単独実行（`--request` なし）が `<model>`（指定 commit は `<model>-commit-<fullSHA>`）、runner 経由（`--request` あり）が `<model>--<agent_id>`（指定 commit は `<model>--<agent_id>--commit-<fullSHA>`）。同じ commit を PR head として読む場合と明示 commit として読む場合も別保存になる。区切り `--` は予約しており、新しく作るセッションではモデル名・`agent_id` に含められない。
- そのsave先のsnapshotが無ければ `Initial`、有れば `Update`（変更後に runner 経由で初めてレビューする担当は、既存の `<model>.md` を前回履歴として読まず `Initial` から始める）。指定commitでもhistoryのModeはこの2値のみとし、列とheadの12桁は維持する。指定commitは保存名、候補JSONの `reviewed_head`、Review timing の `pr_head` / `review_kind`、Review coverage で区別し、判断の記録が受け付けないModeを追加しない。
- `records.decisions` のsources/state/history、最後のroundsのreviewed_head/outcome/commitを読み、本体の判断済み指摘と前回修正の重点確認へ使う。記録の取得失敗は「記録なし」と推測せずfailed。無い記録は空の状態として正常。
- scaffoldのschema/kind/source/pr/reviewed_head/base/reviewer/skillは固定。変更できるのはcoverage/findings/unverified_candidates。coverage.readを実際の精読範囲で埋める。空scaffoldを指摘0として完了させない。固定項目を書き換えて complete が拒否されたときは、`rejection.errors` の該当項目の `expected` に prepare 時の値が返る。
- 本文は出力templateに従い、同じ指摘・ID・位置を書く。draftが無い・JSONが無い・不整合なら保存成功にならない。

## 実行記録

helperは、resolveの後の実行ごとに、親の `reviews/<owner>/<repo>/#<PR>-<branch>/runs/<開始時刻>-<model>-<接尾辞>.json` へ実行記録（`kind: review_run`）を書く。形式・状態の移り方・書き込みの失敗の扱いは [review-findings](../../../review-findings.md) 4.1節に定義する。モデルは記録を書かず、手で直さない。

- prepareはresolve直後に `started` で作り、完了時に入力の指紋（request・前回レビュー・判断の記録・差分の規模）を書き足す。作れなければprepareをfailedにする。resolve前の失敗は記録しない
- complete は `success` か `failed`（`complete`・`save`）を記録する。成果 2 件の保存後に cleanup だけが失敗しても記録は `success`。`failed_at: cleanup` は旧 helper の記録だけに残る。`failed`（`complete`・`save`）からは、draft や呼び方の不備を直して complete を呼び直すか、`fail --state` で `failed`（`review`）を記録して断念できる。呼び直しでは記録を `success` か `failed`（`complete`・`save`）に更新する。呼び直しの上限と打ち切りは下の「拒否と呼び直し」に従う。強制終了・タイムアウトでは `started` のまま残る
- prepare・complete・failの返却JSONは `run_record`（記録の完全パス、無ければnull）を持つ。作成後の更新に失敗したときだけ `run_record_error` を足し、レビューのstatusは変えない

## complete

```bash
uv run --project "$UV_PROJECT" --locked python "$RUN_HELPER" complete --state "$STATE_FILE"
```

保存前の complete は request のハッシュと binding、読んだ主要 skill のハッシュを照合し、候補の固定項目・coverage・形式と本文との整合を検査する。draft の事前検査で問題があれば本文と候補 JSON を書き換えずに拒否する。問題がなければ同じ v2 reviewer/provenance/timing を候補と本文の自動生成 `Review timing` に記録し、`save --findings` を呼ぶ。保存ロックの中でも worktree の commit、現在の PR head、保存先の指紋、候補の形式と本文との整合を検査してから両ファイルを保存する。候補コピー後に本文保存が失敗すれば既存のロールバックを使う。保存後にだけ helper が cleanup を呼ぶ。

本文のReview timingを二重に手書きしない。全体予算・調査期限・phase内訳・委譲状態/省略理由・超過理由はReview coverageへ書き、自動生成の実測と区別する。timingはprepare開始からdraft確定までの実測UTC/経過秒数、waiting_secondsは未計測ならnull。save_seconds / cleanup_seconds / total_secondsは最終payloadの別計測であり、本文を保存後に追記しない。

### 拒否と呼び直し

`rejection.errors` の `check`（`<分類>.<検査>`）・`location`・`message` と、あれば `expected`・`actual` を読み、修正できるエラーはすべて直してから呼び直す。候補 draft の `target.reference` は helper の checkout にある `.agents/review-findings.md` の絶対パスで、候補の形式を確認するために読む。対象 commit と編集可能な項目は `target.revision` と `target.editable`、残ったファイルは `preserved` を確認する。`scope: operation` は記録やセッションを作る前の拒否、`recovery_required` は state を渡したか、記録やセッションが残る拒否を示す。呼び直せるかは `scope` ではなく、`next_operations` の `operation`・`when`・`effect` で判断する。`history` は同じ state の complete の拒否履歴である。

| 分類（`check` の接頭辞） | 例 | 次の操作 |
| --- | --- | --- |
| `draft` | 固定項目の変更、`coverage.read` が空、`result_kind.value` や `failure_scenario` の形式の誤り、本文との不一致 | draft を直して同じ state で complete を呼び直す。直せない、または打ち切りなら `fail --state` |
| `invocation` | 起動 cwd・helper の場所・引数（`--model-name` や `--tool-commit` など）の誤り | 呼び方を直して同じ操作を呼び直す。complete を続けられなければ `fail --state`、prepare を続けられなければ `fail` |
| `transient` | 保存前の GitHub API による PR head の取得失敗 | 同じ state で最初の `transient` なら間をおいて complete を 1 回だけ呼び直す。間に別の分類の拒否があっても、同じ state で 2 回目の `transient` なら `fail --state` |
| `target` | PR head・保存先の状態・worktree の commit・request・skill・固定した checkout・Codex のモデルが変わった | 保存も呼び直しもしない。`fail` を重ねず、この payload を最終応答として返す。必要なら呼び出し側が現在の対象で新しい依頼を出す |
| `unusable` | 終端の失敗記録、保存済み成果のハッシュ不一致、使えない state、固定パスの不一致 | 保存も呼び直しもしない。`fail` を重ねず、この payload を最終応答として返す |

- 同じ state の complete では `draft` と `invocation` の拒否を合わせて 3 回までとする。3 回目の拒否で呼び直しを打ち切り、`fail --state --reason-code complete_rejected` に `--reason` を添えて断念する。
- 連続する 2 回の拒否がどちらも `draft` で、本文と候補 JSON をどちらも直さず、同じ診断（`check`・`location`・`message`）が返った場合は、上限前でも同様に打ち切る。検査名や場所が同じでも draft を変更していればこの条件には当たらない。
- `transient` は同じ state で 1 回だけ呼び直す。prepare の `invocation` は呼び方を直して 2 回まで呼び直せる。prepare の回数はレビュアーが数える。いずれも runner の期限を超えない。
- 呼び直しの上限は手順上の規則で、helper がそれ以降の検査を禁止するわけではない。上限後に complete を試さず、案内された断念の操作を使う。履歴を state に書けなかったときも、出力を確認して上限を超えない。

実行記録が `success` の場合、同じ state を読み込める間は complete を再度呼んでも成果 2 件のハッシュを記録と照合し、保存を重ねずに後片付けだけをやり直す。照合が通れば保存済み成果を `status: success` で返し、実行記録は書き換えない。`fail --state` で断念した後や、`prepare`・旧 helper の `cleanup` で終端になった失敗記録がある場合は、新たに保存せず `unusable` で拒否する。

### 最終応答の payload

最終応答は、最後に呼んだ complete（または fail）の標準出力の JSON object をそのまま使う。prepare が `target`・`unusable` で拒否されたときは、`next_operations` に従って `fail` を呼ばず、prepare の拒否の JSON object をそのまま使う。いずれもキーを足したり削ったりせず、値も書き換えない。以下の表は欄の説明であり、payload を組み立てる手順ではない。

| キー | 内容 |
|---|---|
| `schema_version` | 1 |
| `status` | 成果 2 件を保存できたら `success`（保存後の cleanup だけが失敗した場合も含む）。検査拒否・保存失敗・`fail` は `failed` |
| `run_id` / `request_id` / `agent_id` / `role` | 実 Request の値。非ランナーで取得できなければ `unknown` |
| `repository` / `pr_number` | PR の base 側リポジトリと番号 |
| `pr_head` / `reviewed_head` | resolve 時の PR head と実レビュー対象の完全な SHA。指定 commit なら異なることがある |
| `review_file` / `findings_file` | 保存された成果 2 件の完全パス。helper が決め、組として検査済み |
| `active_findings` | active 指摘の件数。`success` かつ 0 で初めて「検査済み成果の指摘 0」と扱う |
| `review_tools` | 固定した run で必須。固定した helper の `commit` と `worktree`。固定情報を取得できた失敗の payload にも含まれる。固定情報が確定する前の拒否などで欄がなくても補わない |
| `cleanup` | 後片付けの結果。`success`、失敗なら `failed`、未実施なら `not_attempted`。`cleanup: failed` でも保存の成功は変わらない |
| `cleanup_details` | helper の後片付け結果。`pr_ref_status: repinned` なら後続セッションの ref を残した理由と完全名を示し、`deleted`・`missing` と区別する。失敗時は `{"error": <理由>}` |
| `retained_paths` | 保存前の失敗や保存後の cleanup の失敗で返る残存確認先（worktree・draft・セッション・ref）。途中で消えたパスを含み得る。残存確認先がないときは null。削除済み worktree を成果参照にしない |
| `state_file` | 拒否や cleanup の失敗時に返る state のパス（分かる場合） |
| `reason` | `success` は null。保存後の cleanup の失敗理由は `cleanup_details.error` に入る。`failed` は具体的な理由 |
| `reason_code` | `fail --reason-code` で指定した分類、または固定したレビュー用ツールの版や使用場所の不一致を示す `review_tool_changed`（該当時のみ） |
| `rejection` | helper が操作を拒否したときの診断と次の操作。上の「拒否と呼び直し」を参照 |
| `reviewer` / `timing` | 保存成果と同じ実行情報・時刻 |
| `save_seconds` / `cleanup_seconds` / `total_seconds` | 実測。保存済み成果の cleanup をやり直した場合、`cleanup_seconds` は今回の実測、`save_seconds` と `total_seconds` は実行記録の値。未実施を実測 0 にしない |
| `run_record` | 実行記録の完全パス。更新に失敗したときは `run_record_error` に理由 |
| `complete_history_error` | complete の拒否履歴を state に書けなかったときの理由 |

失敗の payload は `status: failed`・非ゼロ終了・`reason` を返す。成果がなければ `active_findings` と成果のパスは null。保存後に cleanup だけが失敗した場合は、成果 2 件と件数、`cleanup: failed`、`cleanup_details.error`、`retained_paths`、`state_file` を含む `status: success` の payload をそのまま返す。`fail` は呼ばず、保存や削除を手で代行しない。

worktree が残っていれば定期の掃除（`cleanup --strict-reap`）が保存済みセッションを扱う。worktree を削除した後で cleanup が止まると、complete は state を読み込めず拒否され、定期の掃除でも扱えない。この場合は返された `retained_paths` と `cleanup_details.error` をもとに、人が `repo-cleanup-after-merge` の手順で確かめて片付ける。

### `fail` でレビューを終える

prepare を続けられないとき（`target`・`unusable` の拒否は除く）、レビュー途中で止めるとき、complete の案内に従ってセッションを断念するときは、`fail` で最終応答の JSON を得る:

```bash
uv run --project "$UV_PROJECT" --locked python "$RUN_HELPER" fail \
  --request "$REQUEST" --reason-code "$REASON_CODE" --reason "$REASON"
```

state がある場合は `--state "$STATE_FILE"` を追加する。非ランナーなら `--request` を省く。固定した run で state がない場合は依頼の `--tool-commit` も渡す。`--reason` には観測した不足や停止の根拠を具体的に書く。改行や日本語もそのまま渡せる。`--reason-code` は省略でき、指定するなら次から選ぶ。

| 値 | 使う場面 |
| --- | --- |
| `prepare_rejected` | prepare の拒否を直せなかった |
| `complete_rejected` | complete の拒否を直せない、呼び直しの上限に達した、または無進捗で打ち切った |
| `target_changed` | 対象の変化をレビュアーが検出して `fail` で止める（helper が `target` で拒否したときはその出力を返す） |
| `budget_exhausted` | 期限または予算を使い切った |
| `worker_unstopped` | 補助 worker の停止を確かめられない |
| `missing_input` | PR・request・モデル情報などがない、または読めない |
| `other` | 上記以外の停止理由 |

`fail` 自体が拒否されなければ、payload の `reason` は渡した理由、`reason_code` は指定した分類になる。`fail` の呼び方が拒否されたら `next_operations` に従う。固定した版の照合で `review_tool_changed` になる場合はその診断を優先する。state があり実行記録を更新できるときは `failed`（`review`）になり、記録の `reason` に `<reason_code>: <reason>` が入る（分類を省略したときは理由だけ）。`fail --state` で断念した後は complete を呼ばない。やり直すなら呼び出し側が新しい依頼を出す。失敗後に通常 head や別のモデルへ切り替えて保存しない。

## callerが結果を回収するとき

1. runnerの外側state、exit_code、stop_confirmedを確認する。missing_result/invalid_result/timed_out/停止未確認を空レビューにしない。
2. payload.statusも確認する。外側がsuccessでもpayload.failedならレビュー成功ではない。prepared object はレビュー完了ではない。通常 runner の雛形 after_run は attach-runner を呼ぶ。
3. payloadのrun/request/agent/roleを実Request/実担当Resultへ照合し、repo/PR/対象commitも依頼と一致することを確かめる。要求した担当とfallback後の実担当を混同しない。
4. successだけ成果2件とschema/pairを回収する。active件数だけでは完了の根拠にならない。保存済み成果を後から直接書き換えない。
5. provider/effort/session/CLIの未観測を設定で補わない。runnerが事後に観測したIdentityは外側結果として別に保持し、workerが観測できなかった欄を実測済みと扱わない。主要skillのpath/hashとprovenance.skillsは同じ値。runnerの観測値は、下の `attach-runner` が実行記録の `runner` 欄にだけ書く。
6. agyは受け入れの前に必須の照合がある（loopの `verify_reviewer`、外部self-reviewは `run_roles.py` のcaller返却前）。照合に使うruntimeは実担当（actual_agent）のrunner設定で決め、payloadのruntime自己申告は検査の選択に使わない。上の照合に加え、成功した同じattemptの先頭initの観測（model/session）が、保存reviewerのmodel/provenance.session_idとrunnerの事後Identityに一致することを要求する。fallback後は最後の成功attemptと実担当の設定runtimeを使う。観測の欠落・unknown・不一致・停止未確認は受け入れを失敗にして工程を止め、全件収集へ渡さない。保存済みMarkdown/findingsは書き換え・自動削除しない。
7. 保存済みagy成果の再利用は、同じPR/head/reviewer/成果を指す実行記録の `runner` 欄に、停止確認済みの成功観測（success・exit0・stop confirmed）がありmodel/sessionが一致することを要求する。completeのstatus=successだけでは不足。未照合の成果は再利用の前に工程を止める（再利用しない `--fresh-review` の全件収集でも同じ）。他runtimeの既存の受け入れ・再利用は変えない。

## ランナーの観測値の結び付け（attach-runner）

```bash
uv run --project "$UV_PROJECT" --locked python "$RUN_HELPER" attach-runner --result "$RESULT_JSON"
```

runnerの `result.json` の各試行を、run_id/request_id/agent_id/roleが `reviewer.provenance` と一致する実行記録と突き合わせ、Identity（null は unknown）と試行のstate/exit_code/elapsed_seconds/stop_confirmedを `runner` 欄に書く。provenanceのunknownは書き換えない。

- 書き先は親のmain worktreeの `reviews/<owner>/<repo>/#<PR>-<branch>/runs/*.json` のうち、形式を満たし置き場所とPRが合う記録だけ。workerが返したパスは使わない。対象外のファイルは `skipped` に数えるだけ
- 同じ値なら書かず `unchanged`。違う値が既にあれば、どのファイルにも書かずstatus=failed（終了コード1）
- 一致する記録の無い試行（PRが決まる前の失敗など）は `unmatched` にIDとstateを並べるだけ
- 雛形の workflow `review` は、runnerの後処理（`after_run`）でこのコマンドを呼ぶ。`after_run` を空にした設定（`--template`）で起動した直接 caller は、runの後に attach-runner を呼ぶ
- prepare に独自の `--temp-root` を渡した caller は、attach-runner にも同じ `--temp-root` を渡す。省略時は通常の一時ディレクトリを使う
- attach 後、同じセッション・repo・PR・commit・reviewer/provenance に結び付いた検証済み記録で、runner が停止確認済みの失敗なら、共通 helper で未着手セッションの退役を試みる。記録が `started` のままでも、exit 0 の awaiting_authentication を含む停止済み失敗は対象になる。runner の success は応答を回収できたことだけを示すため、`fail` や draft の無い `complete` で記録が `failed` なら、外側が success でも停止確認の後に同じ判定へ進む。成功したレビュー・記録が `started` のままの runner success・未観測・停止未確認は自動退役しない
- draft も `previous-review.md` も無く、候補が無いか prepare 時の scaffold と意味的に完全一致し、未知ファイル・Git の変更も無い場合だけ削除する。空 findings だけで判断せず、coverage・unverified candidates・timing・固定項目・未知フィールドの編集も残す。結果には削除・保留の対象と理由を返す。worker の返却パスは削除根拠にしない
- 定期掃除も同じ `reap-check --allow-failed` / `cleanup --strict-reap --allow-failed` を使い、年齢・使用中・dry-run の条件を維持する。after_run・定期掃除は operator 確認理由を生成しない。手動で停止を確認した人の理由付き再判定は `repo-cleanup-after-merge` の手順 5 に従い、helper の拒否後に WT だけを先に消さない

停止の判断は「拒否と呼び直し」の分類ごとの次の操作に従う。人にしかできない認証・承認が要る、補助 worker の停止を確かめられないなど、[最終停止の条件](../../../recoverable-failures.md#最終停止の条件)に当たるときは、その根拠を `fail --reason` に書いて終える。補助 worker の停止を確かめられないときは complete や cleanup を呼ばない。
