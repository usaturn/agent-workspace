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

固定した run では、prepare も complete も `HELPER_ROOT="$PWD"`（起動した cwd）の helper を、`TOOL_ROOT` の `tools/devenv` で実行する。旧 run と単独レビューは `HELPER_ROOT="$TOOL_ROOT"` のまま。

Codexはmodel-nameを省き、Piも現在envから読むときは省く。agyはmodel-nameを省き、requestを必須で渡す。helperはrequestが属する同じattemptのstdout先頭init（`init.model`とtop-level `conversation_id`）からmodel/sessionを観測する。明示したmodel-nameは観測値と一致しなければならず、initを観測できなければprepareはfailedになる。通常headならreview-commitを省く。非runnerならrequestを省く（agyを除く）。source-rootやrecords-commentsも省略できる。既存の `pr_review_workspace.py create --target` / legacy呼び方は他callerの互換のため残すが、このskillの別手順にはしない。

成功はexit0・`status: prepared`。返されたstate_file / worktree / draft / findings_draft / previous_review / destination / reviewer / reviewed_head / short_head / pr_head / base / records / diff_commandをそのまま使う。モデル名・パス・対象を作り直さない。`short_head` は `reviewed_head` の先頭 12 文字である。prepareはresolve、origin/commit object照合、PR head fetch、API head照合、fresh detached worktree、destination snapshot、merge-base、v2候補scaffoldを作る。merge-base用のbase fetchは、そのfresh worktreeの専用refに固定し、共有の追跡ref・tag・FETCH_HEADを更新しない。専用refは既存helperのworktree cleanupで一緒に消える。

- 本体・参照の変数はprepareの値に対応する。WT=worktree、BASE=base、REVIEWED_HEAD=reviewed_head、SHORT_HEAD=short_head、PR_HEAD=pr_head、PREVIOUS_REVIEW=previous_review（nullなら空）。呼び出しを跨いでシェル変数が残るとは仮定しない。
- `diff_command` は `git -C <WT> diff --find-renames <base>..<reviewed_head>`。全体を読み、変更ファイルは全文を読む。指定commitにliveのgh pr diffを混ぜない。
- 保存名の stem は単独実行（`--request` なし）が `<model>`（指定 commit は `<model>-commit-<fullSHA>`）、runner 経由（`--request` あり）が `<model>--<agent_id>`（指定 commit は `<model>--<agent_id>--commit-<fullSHA>`）。同じ commit を PR head として読む場合と明示 commit として読む場合も別保存になる。区切り `--` は予約しており、新しく作るセッションではモデル名・`agent_id` に含められない。
- そのsave先のsnapshotが無ければ `Initial`、有れば `Update`（変更後に runner 経由で初めてレビューする担当は、既存の `<model>.md` を前回履歴として読まず `Initial` から始める）。指定commitでもhistoryのModeはこの2値のみとし、列とheadの12桁は維持する。指定commitは保存名、候補JSONの `reviewed_head`、Review timing の `pr_head` / `review_kind`、Review coverage で区別し、判断の記録が受け付けないModeを追加しない。
- `records.decisions` のsources/state/history、最後のroundsのreviewed_head/outcome/commitを読み、本体の判断済み指摘と前回修正の重点確認へ使う。記録の取得失敗は「記録なし」と推測せずfailed。無い記録は空の状態として正常。
- scaffoldのschema/kind/source/pr/reviewed_head/base/reviewer/skillは固定。変更できるのはcoverage/findings/unverified_candidates。coverage.readを実際の精読範囲で埋める。空scaffoldを指摘0として完了させない。
- 本文は出力templateに従い、同じ指摘・ID・位置を書く。draftが無い・JSONが無い・不整合なら保存成功にならない。

## 実行記録

helperは、resolveの後の実行ごとに、親の `reviews/<owner>/<repo>/#<PR>-<branch>/runs/<開始時刻>-<model>-<接尾辞>.json` へ実行記録（`kind: review_run`）を書く。形式・状態の移り方・書き込みの失敗の扱いは [review-findings](../../../review-findings.md) 4.1節に定義する。モデルは記録を書かず、手で直さない。

- prepareはresolve直後に `started` で作り、完了時に入力の指紋（request・前回レビュー・判断の記録・差分の規模）を書き足す。作れなければprepareをfailedにする。resolve前の失敗は記録しない
- completeは `success` か `failed`（`complete`・`save`・`cleanup`）、`fail --state` は `failed`（`review`）にする。拒否（`failed`（`complete`・`save`））の後にdraftを直してcompleteを呼び直すと、記録は呼び直しの結果（`success` か新しい失敗）に書き換わる。強制終了・タイムアウトでは `started` のまま残る
- prepare・complete・failの返却JSONは `run_record`（記録の完全パス、無ければnull）を持つ。作成後の更新に失敗したときだけ `run_record_error` を足し、レビューのstatusは変えない

## complete

```bash
uv run --project "$UV_PROJECT" --locked python "$RUN_HELPER" complete --state "$STATE_FILE"
```

completeはrequestのbytes/hashとbinding、読んだ主要skillのhash、候補の固定項目とcoverageを検査する。同じv2 reviewer/provenance/timingを候補と本文の自動生成 `Review timing` に記録してから、既存helperのsave --findingsを呼ぶ。lock内でworktree commit、現在のPR head、destination fingerprint、候補schema/pairを検査し、両ファイルを保存する。候補コピー後に本文保存が失敗すれば既存のrollbackを使う。成功後だけhelperのcleanupを呼ぶ。

本文のReview timingを二重に手書きしない。全体予算・調査期限・phase内訳・委譲状態/省略理由・超過理由はReview coverageへ書き、自動生成の実測と区別する。timingはprepare開始からdraft確定までの実測UTC/経過秒数、waiting_secondsは未計測ならnull。save_seconds / cleanup_seconds / total_secondsは最終payloadの別計測であり、本文を保存後に追記しない。

成功payloadの必須項目:

| キー | 内容 |
|---|---|
| schema_version | 1 |
| status | success。fail/検査拒否/cleanup失敗はfailed |
| run_id/request_id/agent_id/role | 実Requestの値。非runnerで取得不能ならunknown |
| repository/pr_number | PR base側repoと番号 |
| pr_head/reviewed_head | resolve時のPR headと実レビュー対象のfullSHA。指定commitなら違うことがある |
| review_file/findings_file | 保存された成果2件の完全パス。helperが決定しpair検査済み |
| active_findings | active件数。successかつ0で初めて「検査済み成果の指摘0」と扱う |
| cleanup | success。削除拒否はfailed、未実施はnot_attempted |
| cleanup_details | helperの削除結果。pr_ref_status=repinnedなら後続セッションのrefを残した理由と完全名を報告。deleted/missingも区別する |
| retained_paths | failed時の残存確認先worktree/draft/session/pr_ref。途中cleanup済みを含み得る。成功ならnull。削除済みWTを成果参照にしない |
| reason | successはnull、failedは具体的理由 |
| reviewer/timing | 保存成果と同じ実行情報・時刻 |
| save_seconds/cleanup_seconds/total_seconds | 実測。未実施を実測0にしない |
| run_record | 実行記録の完全パス。更新に失敗したときだけ run_record_error に理由 |

失敗payloadはstatus=failed・非ゼロ終了・reasonを返す。成果が無いときのactive_findingsとartifact pathはnull。保存済みでcleanupだけ失敗したときは保存した成果と件数、cleanup=failed、残るstate_fileを返す。完全パスのstate/draft/WT/refを添えて停止し、保存や削除を手で代行しない。補助worker停止未確認ならcomplete自体を呼ばない。

prepare前やレビュー途中に終了するときは、同じ通常入口でfailed objectを作る:

```bash
uv run --project "$UV_PROJECT" --locked python "$RUN_HELPER" fail \
  --request "$REQUEST" --reason "$REASON"
```

stateがある場合は `--state "$STATE_FILE"` を追加する。非runnerならrequestを省く。理由は観測した不足/失敗を具体的に書く。失敗後に通常headへfallbackしたり、別modelで保存したりしない。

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

停止条件: API/認証失敗、model未観測、wrong repo、commit object無し、moving PR head、worktree commit変更、request変更、skill変更、destination変更、成果欠落/不整合、cleanup拒否。いずれも利用者への確認待ちにせずfailedで終了する。
