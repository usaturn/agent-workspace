---
name: version-export
description: "projects.toml に登録された release=true のプロジェクトを、指定バージョンでリリースするときに使う。「0.1.0 をリリースして」「バージョンを上げて PyPI に出して」「GitHub Release を作って」「リリースノートを書いて」といった依頼、および対象の version bump・タグ・GitHub Release が必要になった場面が対象。登録先やバージョン番号が未指定の依頼も対象。"
---

# 登録されたプロジェクトのリリース

`projects.toml` の `release` と `.agents/projects/<name>.md` の「リリース」節から対象・更新箇所・検証・公開方法を決める。リリース PR、CI、merge SHA、注釈タグ、GitHub Release、配布サービスへの反映を順に確認する。アプリ固有のファイル・リポジトリ名を、このスキルのコマンドへ直書きしない。

## 開始前に確定する

1. `repository-ownership` を読み、ワークスペースの親 main worktree を `TOOL_ROOT` とする。親 checkout の `agent_tmp.py root` で取得した絶対パスを記録する。以降の Bash 呼び出しでも設定し直す。
2. 対象の登録名または owner/repo と、依頼されたバージョンを確定する。未指定・複数候補なら確認して止める。作業場所の origin だけで、明示された別プロジェクトの依頼を置き換えない。
3. 同スキルの route check の関数を、使う Bash 呼び出しで定義する。`NAME` に確定した対象を入れ、次を実行する。失敗時は別 root を推測せず、副作用に進まない。

```bash
# version-export release route
: "${NAME:?set NAME to the requested registered name or owner/repo}"
ENTRY="$(route_show "$NAME")" || exit 1
if ! jq -e '.kind == "project" and .release == true' <<<"$ENTRY" > /dev/null; then
    printf 'version-export: target is not a release-enabled project; stop\n' >&2
    exit 1
fi
NAME="$(jq -er .name <<<"$ENTRY")" || exit 1
REPO="$(jq -er .repo <<<"$ENTRY")" || exit 1
RULES="$(jq -er .rules <<<"$ENTRY")" || exit 1
VERIFY="$(jq -er .verify <<<"$ENTRY")" || exit 1
if [[ ! -f "$RULES" ]] || ! grep -q '^## リリース$' "$RULES"; then
    printf 'version-export: missing project release rules: %s\n' "$RULES" >&2
    exit 1
fi
APP_ROOT="$(project_clone "$NAME")" || exit 1
```

4. `RULES` 全体と、その「リリース」節を読む。次の項目が揃うことを確認する。項目の不足・既存公開設定との不一致・未登録・`release=false` は、bump / branch / push / merge / tag の前に止める。clone が無ければ `prepare <name>` の案内に従い、対象の規則を確認して準備する。

| プロジェクトの「リリース」節に必要な項目 | 用途 |
|---|---|
| バージョンの定義元・更新対象・版固有の残存確認・lock 再生成 | bump と明示 stage 対象を決める |
| 検証コマンド・必要な CI | registry の verify と profile、公開 CI の成功条件を決める |
| PR のマージ方式 | `MERGE_METHOD`（squash / merge / rebase）を決める |
| タグ形式・注釈・公開トリガー | `v<version>` push が何を発火させるかを確認する |
| 公開ワークフロー・配布サービスと名前・公開確認 | `PUBLISH_WORKFLOW` / `PACKAGE_NAME` と確認方法を決める |
| リリースノート・互換性の方針 | 利用者への影響と移行手順を書く |

現在の共通経路は、注釈付き `v<version>` タグを push して GitHub Release を作る形である。規則が異なるタグ形式・別の公開経路を要求する場合、このコマンド列を読み替えて実行せず、適合する手順を先に確認する。

## 実行の権限と境界

`AGENTS.md` のリリース例外は、**`release=true` の対象プロジェクトをこのスキルでリリースする場合だけ**に適用する。対象の release PR の作成・必要な CI 後の merge、対象への push / tag push、GitHub Release 作成を行う。他のデプロイ・プロビジョニング、ワークスペースの PR / push / タグには波及しない。

通常リリースでワークスペースの version bump・同期 PR は作らない。PyPI への直接 upload、リモートブランチの削除は行わない。`gh pr merge` に `--delete-branch` を付けず、整理は `repo-cleanup-after-merge` へ渡す。リリースを依頼されていない単なるスキル変更では、merge / tag / Release を実行しない。

## 作業場所と一時ファイル

登録された clone の最新 `origin/main` から、専用 feature worktree を親の ignored `.claude/worktrees/` の下に作る。登録 clone・親 main 自身では編集しない。`APP_ROOT` は開始時に確認した clone、`WORK_ROOT` は新しい worktree とする。

```bash
# version-export release worktree
: "${TOOL_ROOT:?}" "${NAME:?}" "${APP_ROOT:?}" "${VERSION:?}"
WORK_ROOT="$TOOL_ROOT/.claude/worktrees/$NAME-release-$VERSION"
git -C "$APP_ROOT" fetch origin main \
  && git -C "$APP_ROOT" worktree add "$WORK_ROOT" -b "release/$NAME/$VERSION" origin/main \
  && cd -- "$WORK_ROOT" \
  && assert_working_root "$NAME"
```

同名 branch / worktree / release PR が既にある場合は重複作成せず、その状態を確認する。編集・検証・commit の前に `assert_working_root "$NAME"` を通す。各呼び出しで `NAME` / `REPO` / `WORK_ROOT` など、記録した変数を再設定する。

ノートや検証ログは **親 main worktree の `tmp/agents/`** に置く。worktree 直下に未追跡のノート・ログを作らない。`TOOL_ROOT` をアプリ側の `git rev-parse` で取り直さない。

```bash
# version-export notes directory
: "${TOOL_ROOT:?}" "${VERSION:?}"
NOTES_DIR="$(uv run --no-project python "$TOOL_ROOT/.agents/scripts/agent_tmp.py" mkdir "version-export-$VERSION")" \
  && printf 'NOTES_DIR=%s\n' "$NOTES_DIR"
```

以降 `NOTES_FILE="$NOTES_DIR/release-notes-$VERSION.md"` とする。保存先の絶対パスを記録し、使う Bash 呼び出しごとに再設定する。自分のセッション以外の生成物やユーザの未保存ファイルを片付けない。

## 1. 対象のバージョンを更新・検証する

worktree root でプロジェクトのリリース節を実行する。

- 定義元の現行版と、版を持つ全ファイルを確認する。バージョンは依頼された値にする。
- 残存検索は配布物名・メタデータ・設定キー・版入り識別子など、**そのプロジェクトの版固有の表現**に限る。裸の数値を無関係な依存版・IP アドレスにまで一括置換しない。
- 実成果物との比較だけでなく、自己完結した fixture・stub、版入り関数名・否定アサートも規則に従って確認する。存在しない他プロジェクトのファイルを新設しない。
- lock は規則のコマンドで再生成し、手編集しない。
- registry の `VERIFY` とリリース節の profile で最終検証を実行し、ログ・終了値を読む。個別テストの成功で最終 verify を代用しない。

差分を確認し、規則が指定するファイルだけを stage / commit する。一括 stage をしない。

## 2. 対象に release PR を作る

プロジェクト規則の公開前の検査を実行する。base の `.gitleaks.toml` を CI で使う対象では `repository-ownership` の検査済み SHA の push 手順に従う。検査が失敗したら push / PR に進まない。

```bash
gh pr create --repo "$REPO" --base main --head "release/$NAME/$VERSION" \
  --title "chore: release $VERSION" --body-file "$PR_BODY_FILE"
```

PR 本文も `NOTES_DIR` 内に置く。全 `gh` 操作に `--repo "$REPO"` を付け、API の一覧を使うときは完全な `repos/$REPO/...` endpoint と pagination を使う。

## 3. CI gate

registry の `ci_required` とリリース節の必須 CI を確認する。別の登録先の CI 免除を対象へ流用しない。公開リリースに必要と規則が指定するジョブは省略しない。以下は必要な CI を待つブロックである。watch の失敗で停止し、後続の merge を行わない。

```bash
# version-export public CI gate
gh pr checks "$PR_NUMBER" --repo "$REPO" --watch || exit 1
gh pr checks "$PR_NUMBER" --repo "$REPO" --json name,bucket,workflow || exit 1
```

プロジェクトの必須ジョブすべての success を実出力で確認する。イベント条件で意図的に skipped となる別ジョブは区別し、必須ジョブが skipped / pending / fail のまま成功扱いしない。CI が無い・失敗・待機不能なら停止する。

## 4. merge と SHA の固定

```bash
gh pr merge "$PR_NUMBER" --repo "$REPO" "--$MERGE_METHOD" \
  && git -C "$WORK_ROOT" fetch --no-tags origin main
```

成功したら、次の 2 出力が一致することを確認し、その完全な SHA を `RELEASE_SHA` として記録する。

```bash
gh pr view "$PR_NUMBER" --repo "$REPO" --json mergeCommit --jq .mergeCommit.oid
git -C "$WORK_ROOT" rev-parse refs/remotes/origin/main
```

一致しなければタグへ進まない。記録した merge SHA 以外を、main が動いたからという理由で黙って採用しない。

## 5. ノート、タグ、Release、公開確認

### ノートを書く

前のタグから `RELEASE_SHA` までの差分を読む。初回リリースで前タグが無ければ、その事実に合わせて範囲を決める。

```bash
git -C "$WORK_ROOT" log --oneline "v$PREVIOUS_VERSION..$RELEASE_SHA"
```

`NOTES_FILE` に英日 1 対 1 の Overview / Changes、概要 / 変更点を作る。Changes は利用者から観測できる影響単位にまとめ、破壊的変更と移行手順 → 新機能 → 修正 → 挙動の変更の順にする。bump・内部 CI / テスト / lint / リファクタの commit をそのまま列挙しない。互換性の扱いはプロジェクト規則に従う。`--generate-notes` だけで済ませない。

### タグ直前の guard

`VERSION` は依頼された値、`RELEASE_SHA` は記録済みの merge SHA、`WORK_ROOT` は対象の専用 worktree。呼び出しごとに再設定する。**タグ push はやり直せないため、この guard の失敗を無視しない。**

```bash
# version-export tag guard
: "${WORK_ROOT:?}" "${VERSION:?}" "${RELEASE_SHA:?}"
if ! git -C "$WORK_ROOT" fetch --no-tags origin main; then
    printf 'version-export: cannot fetch target origin/main\n' >&2
    exit 1
fi
ACTUAL_SHA="$(git -C "$WORK_ROOT" rev-parse --verify refs/remotes/origin/main)" || exit 1
if [[ "$ACTUAL_SHA" != "$RELEASE_SHA" ]]; then
    printf 'version-export: target origin/main moved from %s to %s; re-verify before tagging\n' "$RELEASE_SHA" "$ACTUAL_SHA" >&2
    exit 1
fi
if ! REMOTE_TAGS="$(git -C "$WORK_ROOT" ls-remote --tags origin "refs/tags/v$VERSION")"; then
    printf 'version-export: cannot list remote tags\n' >&2
    exit 1
fi
if [[ -n "$REMOTE_TAGS" ]]; then
    printf 'version-export: tag v%s already exists on the target remote\n' "$VERSION" >&2
    exit 1
fi
```

main 移動、既存タグ、fetch / tag 一覧取得の失敗は原因を報告して止まる。再検証なしで古い merge SHA をタグにしない。

guard 成功後、規則の注釈でタグを作って push し、Release を作る。どれかが失敗したら後続へ進まない。既存タグの上書き・force push はしない。

```bash
git -C "$WORK_ROOT" tag -a "v$VERSION" -m "$PACKAGE_NAME $VERSION" "$RELEASE_SHA" \
  && git -C "$WORK_ROOT" push origin "refs/tags/v$VERSION" \
  && gh release create "v$VERSION" --repo "$REPO" --verify-tag \
    --title "v$VERSION" --notes-file "$NOTES_FILE"
```

公開トリガーはリリース節の設定を基準にする。Release 作成がタグ push の workflow を再発火させるとは推測しない。

### 公開とノート保存の確認

規則の `PUBLISH_WORKFLOW` を列挙し、**今回のタグ・`RELEASE_SHA` に対応する run** を選ぶ。古い成功 run を今回の成功としない。watch の前に、選んだ run の `status` を確かめる。

```bash
gh run list --repo "$REPO" --workflow "$PUBLISH_WORKFLOW" \
  --json databaseId,headSha,headBranch,event,status,conclusion
gh run view "$PUBLISH_RUN_ID" --repo "$REPO" --json status,url,jobs
```

公開の job が GitHub の environment の承認を必須にしている登録先（PyPI 向けの `pypi` など）では、run は build の後に承認待ちで止まり、`status` は `waiting` になる。承認されるまで `gh run watch` は戻らない。承認待ちは build が終わってから始まるので、`status` が `queued`・`in_progress` のうちは watch に進まない。間を空けて上の `gh run view` を繰り返し、`waiting` か `completed` になってから次に進む。`waiting` のときは、watch の前に何の承認を待っているかを確かめる。

```bash
gh api "repos/$REPO/actions/runs/$PUBLISH_RUN_ID/pending_deployments" \
  --jq '.[] | {environment: .environment.name, reviewers: [.reviewers[].reviewer | .login // .slug]}'
```

environment が返ったら承認待ちである。利用者への依頼は、run の URL、待っている environment とレビュアー、承認の手順（GitHub の run のページの **Review deployments** → environment を選ぶ → **Approve and deploy**）の 3 点で書く。承認・却下は利用者が行い、エージェントは代行しない（`pending_deployments` への POST をしない）。応答の `current_user_can_approve` が `true` でも、利用者が席を外していても同じである。依頼した後は、承認されて run が終わるまで下の watch で待つ（長い待ちは `monitoring-long-tasks` に従う）。待てずに報告を終えるときは、公開を成功とも失敗ともせず、承認待ちの未完了として報告する。

```bash
gh run watch "$PUBLISH_RUN_ID" --repo "$REPO" --exit-status
gh release view "v$VERSION" --repo "$REPO" --json tagName,body,url
```

配布サービス上の指定版の存在も、規則の方法で実際に確認する。GitHub Release があっても workflow の失敗や未反映なら未完了。PyPI の対象であれば規則の `PACKAGE_NAME` で確認する。

```bash
curl -fsS "https://pypi.org/pypi/$PACKAGE_NAME/$VERSION/json" > /dev/null
```

Release 本文とローカルノートが一致することを確認した後だけ、自分のノートディレクトリを削除する。

```bash
# version-export notes cleanup
: "${NOTES_DIR:?}" "${NOTES_FILE:?}" "${REPO:?}" "${VERSION:?}"
gh release view "v$VERSION" --repo "$REPO" --json body --template '{{.body}}' \
  | diff - "$NOTES_FILE" && uv run --no-project python "$TOOL_ROOT/.agents/scripts/agent_tmp.py" rm "${NOTES_DIR:?}"
```

一致確認・削除の失敗では残した完全パスと理由を報告する。自分のディレクトリだと確認できない場合は削除しない。

## 完了チェック

- [ ] 登録先・release=true・規則を確認した
- [ ] 規則の全更新箇所と版固有の残存を確認し、対象 worktree の最終 verify が通った
- [ ] 対象 PR を必要な公開 CI 成功後に規則の方式でマージした
- [ ] merge SHA と origin/main が一致し、タグ直前 guard を通った
- [ ] 記録した merge SHA の注釈タグと GitHub Release を作った
- [ ] 今回の公開 workflow と配布サービスの指定版を実出力で確認した
- [ ] 公開の run が environment の承認待ちになったら、利用者に承認を依頼し、自分では承認しなかった
- [ ] Release 本文との一致後、自分の NOTES_DIR を片付けた
- [ ] 実コマンド・結果・残った branch / worktree と未確認事項を報告し、整理を repo-cleanup-after-merge に引き継いだ
