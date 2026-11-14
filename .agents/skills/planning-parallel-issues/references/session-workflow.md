# ボードの子を選択して実行または計画を引き継ぐ

依頼の分岐（ボード作成のみ・候補照会のみ・親からの通常実装・明示された計画の引き継ぎ）は [SKILL.md](../SKILL.md) に従う。候補照会だけなら「読み取りでの選択」で終了し、claim・書き込み・実装を行わない。通常の実装依頼は「読み取りでの選択」→「実行側の事前確認と claim」→「継続・公開・解放」の順に `issue-to-pr` へ直行し、事前の 4 点公開・復元を求めない。claim の具体的な GitHub / Git 操作は [github-operations.md](github-operations.md) にのみ置き、ここに複製しない。

## 読み取りでの選択

入口として親を読み、次に native の子、各候補の最新の本文、コメントの全ページ、依存関係（`blocked_by`）、必須の PR、claim ref（`refs/heads/agent-claims/issue-N`）を取得する。ページ分割されるどの集合も 1 回目の応答を完全な証拠として扱わず、状態で選ぶ前にページ送りをたどる（GitHub CLI では `gh api --paginate` を使う）。

親の実行マップにある Ready や既存の `planning: ready` ラベルは snapshot であり、実装の許可でも除外条件でもない。候補照会・選択では `planning: ready` だけを理由に候補から外さない。

1. **先行 Issue と入力の確認:** Issue が close されていることだけでなく、必須の変更が対象 branch に含まれていることを確かめる。既定の選択条件では、実装の先行 Issue がそれぞれ `state_reason=completed` で close され、必須 PR が対象 branch にマージされ、必要な入力・インターフェースが利用できる必要がある。`not_planned` と `duplicate` は依存関係を満たさない（`duplicate` の先行 Issue は重複先の Issue を特定して評価する）。成果物だけが入力になる先行 Issue には、明示された完了の証拠を求める。ボードが名指しし、必須の入力が確認済みの早い段階の計画ゲートは、**明示された計画の引き継ぎ**に限って計画の根拠にでき、実装の依存関係は満たさない。
2. **競合と停止条件の確認:** 他セッションの claim ref（古さにかかわらず除外）、対応する open PR（linked Issue・本文・branch を確認）、未解決の明示承認・判断要求（Issue 本文・コメント）がある子は選ばない。
3. **1 件の選択:** 条件を満たす open の子の中から、ボードの優先順位、または安定した決め手として最も小さい Issue 番号で 1 件を選ぶ。条件を満たす子が無ければ、各候補の blocker を列挙し、際限なくポーリングしたり claim を保持したりせずに終了する。
4. **照会のみの場合:** 候補・選んだ理由・blocker を報告して読み取り専用で終了する。claim の取得・Issue への書き込み・`issue-to-pr` の開始はしない。
5. **通常実装への受け渡し（親選択は読み取り専用）:**
   - 親からの選択では claim を取得しない。
   - 実行用 `INPUT` は「選んだ子の完全 URL（`https://github.com/<owner>/<repo>/issues/<N>`） + 利用者が書いたオプションの元の文字列」で構成する。利用者が書いた `--implement`・`--spec-review`・`--design-review`・`--merge`・ループ用オプションの順序・値・相対位置をそのまま保ち、親選択を依頼する自然文はオプション列へ混ぜない。書かれていないオプションや既定値を補わず、不正オプション・不足値・重複を修復しない（`issue-to-pr` の helper による拒否に従う）。
   - Pi で自然文だけの依頼かつ `/sp-*`・`/skill:*` 限定のセッション（明示入口から起動していない場合）では、選んだ子の完全 URL と利用者の元オプションを保持した明示入口（`/sp-brainstorm <選んだ子の完全 URL> [元のオプション] issue-to-pr を使い、推奨案で進めて途中で止めずに PR まで作成せよ`）を案内して終了し、モデルがスラッシュコマンドを実行したふりをしない。すでに明示入口（例: `/skill:planning-parallel-issues`、`/sp-*`）から開始した run（または Claude Code 等）では、次のコマンド入力を待たず、同じ依頼内で「実行側の事前確認と claim」および `issue-to-pr` へ直行する。

## 実行側の事前確認と claim

親から選択された子も、URL や `#番号` で直接指定された子も、実行側（`issue-to-pr`）が同じ実行手順を使う。`issue-to-pr` から親の選択や「明示された計画の引き継ぎ」へ循環して戻らない。リポジトリの方針が求める場合は、経過時間と主な作業の所要時間を記録する。

1. **対象解決と実行記録準備の後、worktree 作成前に最新状態を再確認する:** `issue-to-pr` の 2 章に従って対象解決（`resolve_issue.py`）・ボード親でないことの確認・実行記録の準備・設定検査（`check-options`・`implement_task.py check` 等）を終えた後、worktree 作成前に最新の Issue 本文・コメント全ページ・依存関係・PR・claim ref・対象 repository の既存 worktree/branch を再確認する。親からの選択後に他者 claim・対応 open PR・closed 化・依存未完了・明示承認待ちが生じていた場合は、取り直しや上書きをせず停止する。
2. **`BASE` と権限・制約の確認:** PR の向き先（`BASE`）は、子本文の「状態と反映」・親 Issue（本文・コメント）・現状に合う既存 handoff が指定する branch を確認して決める（整合すれば再利用し、指定が無ければ `main`。複数の指定が食い違う場合は勝手な優先順位で選ばず停止して報告する）。続けて、Issue の書き込み権限・contents の書き込み権限・`agent-claims/*` に適用される rulesets / branch protection・workflow の branch filter を確認する（[github-operations.md](github-operations.md) 冒頭の基準どおり、プラン上利用できない旨の明示応答は制限無しの証拠として記録し、判断できない `403`/`404` は未確認として停止する）。
3. **1 回だけの claim 取得と SHA 保存:** [github-operations.md](github-operations.md) の「固定 ref による claim のプロトコル」に従い、`BASE` の最新 remote commit を親とする一意の空 commit を作成し、`CLAIM_SHA` を保存してから固定 ref `refs/heads/agent-claims/issue-N` を新規作成する（feature worktree の作成基準とは分ける）。コメントと assignee は状況表示でありロックには使わない。所有権・セッション・ref・SHA・目的を子へ記録する。
4. **取得後の再確認と所有権照合:** claim 取得の直後に着手の条件・`repository-ownership` の route check・remote の ref 所有権を確かめ直す。remote ref が別の SHA に変わっていれば失権として書き込みを止め、他者 SHA を削除せずに停止する（自分の `CLAIM_SHA` のまま前提が変わっていた場合は理由を記録して自分の SHA のみ解放する）。
5. **worktree 作成と継続的な所有確認:** 対象 repository の最新 `origin/main` から worktree を作成する（`BASE` が統合用 branch の場合は作成直後に `fetch`・`merge` する）。以後のソース編集・外部書き込み・push・PR 作成の直前にも最新の状態と自分の所有権を照合する。自分のこの run が保存した同一 `(repo, Issue, ref, CLAIM_SHA)` だけは競合検査で他者 claim に数えないが、remote が別 SHA に変わっていた場合は失権として即停止し、再取得も削除もしない。
6. **既存資料・旧 `base SHA`・既存 worktree の再利用:** 既存の `planning: ready`、Spec・Plan・handoff は実装を妨げない。現状（現在の Issue・コード・`BASE`）と整合する有効部分や記載済みの `BASE` は再利用でき、通常経路で 4 点の復元・再公開を必須にしない。旧 handoff の `base SHA` は来歴・同一性の証拠であり、新規 worktree は最新の `origin/main`（統合用 branch なら作成直後に `fetch`・`merge`）から作る。既存の worktree を引き継ぐ場合は状態・HEAD・差分を確かめて再利用する。実際に別セッションの handoff を引き継ぐときだけ `agent-handoff` を読んで出典を確認する（hash はバイト同一の証拠であり、設計妥当性の証拠ではない）。

## 継続・公開・解放

実装の設計（Spec）・Plan・TDD・レビュー・検証・PR 作成・（`--merge` 明示かつ `BASE` が `main` のときの）ループは、`issue-to-pr` に従って同じ依頼内で進める。

- **終端と結果記録後の解放:**
  - **通常の終端（`--merge` なし、または統合用 branch の子）:** 指定 `BASE` 宛ての PR を作成し、必要な CI（`ci_required = true` の登録先は CI green）を確認し、`issue-to-pr` の実行記録コメント（PR URL・状況・残作業）を子へ投稿して確認した時点で、自分の保存した `CLAIM_SHA` のみを解放する（同じ内容の別状況コメントは追加しない）。統合用 branch の子は PR 作成で終了し、`--merge` やループは適用しない。
  - **`--merge` 明示（`BASE` が `main` のとき）:** PR 作成後のレビュー修正ループの `finish` 後に、実行記録および既存の `finish` 結果の状況コメントを子へ確認した上で、自分の `CLAIM_SHA` のみを解放する。
  - **途中停止時:** 停止理由・現在の状態・必要な残作業を子へ記録（実行記録コメントを再利用）して確認した後に、自分の `CLAIM_SHA` のみを解放する。
- **記録投稿が失敗・不可の場合:** `binding`/`ledger` 欠落や `post` 失敗で実行記録を投稿できないときは、再帰的に再投稿せず、PR 作成済み／停止状況と残作業を伝える短い状況コメントを 1 回だけ試みる。その投稿を読み戻して公開を確かめられた場合だけ、自分の `CLAIM_SHA` を解放する。状況コメントも公開・確認できない場合（GitHub が使えない場合など）は、安全条件を緩めず（未確認のまま解放せず）、ローカル記録と未解放 ref を明示して報告する。実行記録の `failed` は主結果（PR 作成・マージ・停止）と分けて報告し、残存した ref を古さで横取り可能にはしない。
- **解放の具体操作と失権時の扱い:** 正確な SHA による `force-with-lease` 削除と ref が無くなったことの確認は、[github-operations.md](github-operations.md) の「固定 ref による claim のプロトコル」の 5 に従う。他者の SHA に変わっていた場合は所有権を失ったものとして書き込みを止め、その ref を削除しない。説明の無いまま claim を保持して受け手を待つ状態で終えない。

## 明示された計画の引き継ぎ

この節は、**現在の利用者が「計画（Spec・Plan・handoff）まで」または「別セッションへの引き継ぎ」を明示的に依頼した場合**、または旧親に計画のみの指示があり利用者がそれに従うことだけを依頼した場合に限って実行する。ボード作成だけ・候補照会だけ・通常の実装依頼には適用しない（旧親に「planning の handoff まで」と書かれていても、現在の利用者が実装・PR までを依頼した場合は上の通常実装の経路で `issue-to-pr` へ進む）。

この経路でも、子へ外部書き込み（成果物公開・状況コメント・ラベル付与）をする前に、同じセッションが [github-operations.md](github-operations.md) のプロトコルで claim を 1 回取得・確認し、完了または途中の引き継ぎ記録の公開後に自分の保存 SHA のみ解放する。名指しされた、または有効で復元可能な `planning-ready` の子の手引き・成果物がすでにある場合は、重複を作る代わりにその成果物を検証・復元して到達点を報告する。

### ルーチンの承認で止まらずに続ける

求められている到達点は、推奨案を使った **Spec → Plan → agent-handoff** である。インストール済みのこれらのスキルを順に読んで適用する。見出しをまねるだけで済ませない。この手順には、ルーチンの planning の手順を完了させるための利用者の認可が含まれている。推奨案とその根拠は agent の判断として記録し、決して人間の承認として記録しない。設計の提示の時点、Spec の後、writing-plans の実行方式の選択のところで止まらない。

利用者は、明示された計画の依頼において、すべての子について文書の成果物を求めている。これは、Spec と Plan を省く、範囲の限られたタスク向けの brainstorming の近道より優先する。既存のコードへの小さな変更でも、brainstorming の Spec を書く経路を使う。文書の詳しさはタスクに合わせ、その後 writing-plans と handoff に進む。求められた文書を正当化するためだけに、単純な変更を複雑なものと分類し直さない。

| 観察できる状態 | 対応 |
|---|---|
| hash 付きの、全文がある既存の Spec・Plan | 正確なバイト列を復元して確かめ、現在の Issue と base に合うかを調べ、有効な部分を再利用する |
| 両立する既定値がある、通常の曖昧さ | 推奨案を選び、代替案と理由を記録して続ける |
| planning の途中で Spec が変わる | Spec とその hash を更新し、その後 Plan と handoff を整合させる |
| 有効な、完了済みの planning の handoff | 復元して確かめる。ファイルを作り直すためだけに brainstorming をやり直さない |
| 必須の入力・認可の不足、または範囲を変える未解決の決定 | 途中の成果物を残し、blocker と具体的な復旧の操作を記録する。進捗を記録した後に、自分の claim を解放する |
| 必須のスキルが無い | インストール済みのスキルを探す。使えなければ、足りない依存を正確に報告し、途中の作業を残す。代わりのものを、そのスキルを実行したと決して表示しない |

既存の成果物の hash が示すのはバイト列が同一であることで、設計が妥当であることではない。受け入れる前に、その決定事項を読み、現在のインターフェースを確かめる。別のエージェントの成果物を引き継ぐ場合は、読む側でも `agent-handoff` を適用する。

### 必須の成果物

パスはリポジトリの規則から決める。Superpowers の既定値は、リポジトリが上書きしていない場合だけ適用する。ignore された下書きのファイルも、remote からの復元が必要である。リンクを機能させるためだけに、ignore された成果物を force-add しない。

1. **Spec:** 目的、範囲と対象外、制約、提案する設計、推奨案を示した代替案、インターフェース、受け入れ基準、依存関係の証拠、決定した曖昧な点。`superpowers:brainstorming` を、そのレビューの手順も含めて使う。続行の根拠となる権限を正確に記す。
2. **Plan:** `superpowers:writing-plans` を、そのレビューも含めて使う。実際の Spec にリンクし、正確なファイル、タスクの順序、インターフェースの詳細、期待する結果を伴う意味のある検証、反映の制約を書く。子の担当範囲と前提のゲートを保つ。実装とテストのコマンドは将来の指示であり、実行したという主張ではない。リポジトリの contingency の要件に従う。
3. **handoff の対:** `agent-handoff` とそのインストール済みのスキーマを使う。親の main worktree（`uv run --no-project python .agents/scripts/agent_tmp.py root` が出力するディレクトリ）の下に、`tmp/docs_draft/claude_handoffs/<timestamp>-<session>.handoff.md` と、対になる `.handoff.json` を、同じ事実で書く。Schema v2 で必須なのは、`schema_version`、`generated_at`、`project_dir`、`session.id/stop_reason`、`decisions`、`out_of_scope`、`verification.commands/isolation`、`landing.branch/pr/prohibited`、`git.worktree/branch/head/status`、`sources.spec` である。`sources.plan` と次の操作も含める。誤って親の checkout の情報を書くのではなく、実際の Git の事実を書き入れる。null でないすべての出典のパスが存在することを確かめる。まだ作っていない PR は null とし、許される作成・再利用の方針を書く。
4. **復元の manifest:** ファイルごとに 1 項目を、役割、portable なパス、SHA-256、バイト数、remote の URL・コメント ID、エンコーディングと chunk の順序、成果物の revision、base SHA とともに保存する。元のホストのパスは、来歴としてだけ残す。受け手がそれを新しい checkout にどう対応付け、ホスト固有の handoff の事実をどう作り直すかを説明する。子に投稿する最後の状況コメントから、すべての項目にリンクする。

### 公開し、復元してから解放する

外部への書き込みのたびに、その前に、claim がまだ保存した SHA と一致することを確かめる。認可された Issue のコメントか、リポジトリ上の場所を通して公開する。バイト列をそのまま保つ。小さなファイルは、コードフェンスで全文を載せてよい。任意の内容を確実に扱うには、順序と decode 後のバイト列の hash を付けた base64 の chunk で保存する。認証情報や非公開の実行ログを決して公開しない。Spec、Plan、handoff の 2 ファイルを全文で含める。ローカルのパス、要約、SHA だけ、push していない commit は、復元の手段にならない。

ローカルの元のファイルを写さずに、公開した内容を新しい空のディレクトリに取得する。4 つのファイルすべてを decode・再構成し、manifest の hash とバイト数を確かめる。handoff の JSON を parse し、必須のフィールドを確かめ、その事実を Markdown と比べ、portable な出典のパスを再構成した一式の中で解決する。Spec と Plan の整合を確かめる。この往復の後でだけ、`planning: ready`、`implementation: not-started`、manifest へのリンク、実行できる次の手順を公開する。実装の Issue は open のままにする。planning の完了は、後続の実装の依存関係を満たさない。

正確な SHA による lease で解放し、ref が無いことを確かめる（[github-operations.md](github-operations.md)）。アップロードや往復に失敗した場合は、`planning: incomplete` とし、途中の結果への参照と復旧の操作を残す。進捗を公開した後に、自分の claim だけを解放する。GitHub が使えない場合は、復旧の記録をローカルに保存し、未解放の claim があることを明示して報告する。他者の SHA は、所有権を失ったことを意味する。書き込みを止め、その ref を削除しない。説明の無いまま claim を保持して受け手を待つ状態で、決して終えない。

最終の回答には、子の URL、4 つの成果物の実際のパスと remote の manifest、実際に行った確認、planning と実装の状態、claim の解放の結果、次の操作を含める。Plan や handoff を後で作ると申し出ない。それらはこのタスクの一部である。
