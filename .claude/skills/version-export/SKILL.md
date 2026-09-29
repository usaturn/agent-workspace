---
name: version-export
description: "MaatLog を指定したバージョンで公開リポジトリ（usaturn/maatlog）からリリースするときに使う。「0.1.0 をリリースして」「バージョンを上げて PyPI に出して」「GitHub Release を作って」「リリースノートを書いて」といった依頼、および公開側の version bump・タグ・GitHub Release のいずれかが必要になった場面でトリガーする。バージョン番号が未指定の依頼も対象。"
---

# バージョン指定リリース（公開リポジトリ）

MaatLog を指定バージョンで公開リポジトリ (`usaturn/maatlog`) からリリースする手順。公開側の bump PR、CI 確認、merge SHA の固定、`v<version>` タグ、GitHub Release、PyPI 公開確認までを **エージェントが最後まで実行する**。

**中核原則: バージョン番号の定義元は公開リポジトリの `pyproject.toml` である。** リリースは公開リポジトリ側だけで完結する。親リポジトリへの同期、親側の bump PR、`public/` submodule 指針の更新は、通常のリリース手順には含めない。

## リポジトリの対応

| 呼び方 | 実体 | `gh` での指定 |
|---|---|---|
| 公開リポジトリ | `usaturn/maatlog` | `--repo usaturn/maatlog` を必ず付ける |
| 親リポジトリ | `usaturn/maatlog-poc` | この手順では操作しない |

**公開 PR のマージ方式は `--squash`**（既存履歴に揃える）。

## エージェントが実行する範囲

プロジェクト CLAUDE.md の「デプロイとプロビジョニングは人間が行う」に対し、**本スキルの手順は明示的な例外**である。次をすべてエージェントが実行する。

- 公開リポジトリのリリース PR の作成と `gh pr merge --squash`
- 公開リポジトリへの `git push`（タグを含む）
- `v<version>` タグの push（= PyPI 公開ワークフローの発火）
- `gh release create`

例外は公開リポジトリのリリース経路に限る。他のデプロイ／プロビジョニングには波及しない。

**エージェントが実行しないもの:** リモートブランチの削除（マージ後の整理は `repo-cleanup-after-merge` へ渡す。`gh pr merge` に `--delete-branch` を付けない）、親リポジトリへの PR・タグ・push、PyPI への直接 upload。

## 開始前に確定させること

**バージョン番号。** 依頼に含まれていなければ `AskUserQuestion` で確認する。現行版は公開側の `grep '^version' pyproject.toml` で確認する。

これ以外にユーザの承認待ちは無い。リリースノートも含め、エージェントが作って進める。

## 作業場所

リリース作業は **公開リポジトリの専用 worktree** で行う。`public/` の checkout 内でブランチを切り替えてはならない（親側に `modified: public` が残り、指針がずれる）。worktree は submodule の origin から切り、公開リポジトリの単独 clone でもよい。

```bash
# 親 checkout から公開側 worktree を作る例
# PARENT_ROOT は親 checkout の root。一時ファイルの置き場所の解決に使う
PARENT_ROOT="$(git rev-parse --show-toplevel)" && printf 'PARENT_ROOT=%s\n' "$PARENT_ROOT"
git -C public remote get-url origin                     # https://github.com/usaturn/maatlog.git であること
git -C public fetch origin main
git -C public worktree add /tmp/maatlog-release-<version> -b release/<version> origin/main
cd /tmp/maatlog-release-<version>
git remote get-url origin                               # 公開リポジトリを指すことを再確認
```

以降の `git -C public ...` は親 checkout からの実行を前提とする。リリース worktree が公開リポジトリの単独 clone の場合は、`git -C public` をその clone 内の `git` と読み替える。

### 一時生成物の置き場所

**リリース worktree の中に、追跡されない生成物を作らない。** リリースノート本文のような一時ファイルは、親の main worktree の `tmp/agents/` に作ったセッションディレクトリに置く（CLAUDE.md の「コミットしないファイルの置き場所」）。helper は自分の置き場所から親の main worktree を求めるので、リリース worktree に `cd` した後でも同じ場所に作られる。

```bash
PARENT_ROOT=<表示された親 checkout の root>
NOTES_DIR="$(uv run --no-project python "$PARENT_ROOT/.agents/scripts/agent_tmp.py" mkdir "version-export-<version>")" && printf 'NOTES_DIR=%s\n' "$NOTES_DIR"
```

シェル変数は Bash の呼び出しをまたいで残らない。このブロックでは、先頭で `PARENT_ROOT` を「作業場所」節で表示された値に設定し直す。リリース worktree へ `cd` した後に `git rev-parse --show-toplevel` を実行すると公開側の root が返るので、`PARENT_ROOT` の取り直しには使わない。表示された `NOTES_DIR` の絶対パスを控え、以降 `$NOTES_DIR` を使う呼び出しでは先頭で `NOTES_DIR=<表示された絶対パス>` を設定し直す。Write ツールでは表示された絶対パスをそのまま使う。

`$NOTES_DIR` は、手順 5-3 で GitHub Release の本文を確認した後に消す。

worktree 直下の untracked ファイルは、`repo-cleanup-after-merge` から見るとユーザの未保存データと区別が付かず、片付けのたびにゲート A で停止する。`.gitignore` への追加も解にならない。

## 手順 1: 公開側でバージョン bump

リリース worktree で行う。

### 1-1. 現行バージョン文字列を全網羅する

版番号の残存確認は**版固有の表現に限定して検索する**。裸の `<現行版>` で grep すると無関係な値（`docs/Makefile` の bind address `0.0.0.0`、依存パッケージの版 `40.0.0` など）まで拾い、残存確認が成立しなくなる。

```bash
# 管理箇所はキーを直接見る（正規の箇所に旧版が見えることを確認してから更新する）
grep '^version' pyproject.toml
grep '^release' docs/conf.py
grep -A1 '^name = "maatlog"' uv.lock

# テスト群は版固有の表現だけで検索する
grep -rnF 'maatlog-<現行版>' tests --include='*.py'
grep -rnF 'Version: <現行版>' tests --include='*.py'
grep -rn "def test_.*<現行版をアンダースコア区切りにした形>" tests --include='*.py'
```

更新対象は以下。実成果物との比較だけでなく、自己完結したテストデータや禁止文字列も含む。
後者は旧版のままでも個別テストが失敗するとは限らないため、表を更新したあとに上記の版固有検索を再実行し、
旧版の残存が 0 件であることを完了条件にする。

| ファイル | 内容 |
|---|---|
| `pyproject.toml` | `[project] version` — PyPI に出る唯一の正 |
| `docs/conf.py` | `release = "..."` |
| `uv.lock` | `name = "maatlog"` エントリの `version`（手で編集せず `uv lock` で再生成） |
| `tests/acceptance/test_distribution.py` | `WHEEL_NAME` / `SDIST_NAME`、`project["version"]`、`package["version"]`、`'release = "..."'`、`Version: ...` メタデータ、`maatlog-<版>/PKG-INFO`、`_isolated_version` の比較 |
| `tests/integration/test_distribution_fixture.py` | `WHEEL_NAME` / `SDIST_NAME` と fake `uv build` stub が作る同名ファイル（自己完結したテストデータとして一緒に更新） |

`tests/acceptance/test_distribution.py` の `WHEEL_NAME` / `SDIST_NAME` は fixture が glob で見つけた成果物名との
比較に使うため、更新漏れは `AssertionError` になる。integration test 側の同名定数は実 `dist/` の固定パスではなく、
stub が作る fake artifact 名と manifest の期待値を揃えるためのものである。
実際の変更箇所は実行時点の公開 `origin/main` で検索して確定する。

### 1-2. 版番号を含む識別子とアサートも直す

置換だけでは落ちる箇所がある。以下を必ず個別に確認する。

- **テスト関数名**に版番号が入っている。数を決め打ちせず、必ず次で洗い出してから全部リネームする。

  ```bash
  grep -rn "def test_.*<現行版をアンダースコア区切りにした形>" tests --include='*.py'
  # 例: 0.0.0 なら  grep -rn "def test_.*0_0_0" tests --include='*.py'
  ```
- **否定アサート**が存在する: `tests/acceptance/test_distribution.py` の `test_docs_release_matches_distribution_version` は
  `assert 'release = "0.0.0"' in text` と `assert 'release = "0.1.0"' not in text` の対になっている。
  この否定側は「次に上げようとしている版」を弾く番人なので、**新バージョンがちょうど否定側の値だと必ず失敗する。**
  肯定側を新バージョンに、否定側をさらに次の版（例: 0.1.0 へ上げるなら 0.2.0）に書き換える。

### 1-3. lock 再生成と検証

```bash
uv lock                       # uv.lock の maatlog エントリを更新（verify.sh 冒頭の uv lock --check 対策）
./scripts/ci/verify.sh full   # 公開側の唯一の検証入口
```

## 手順 2: 公開リポジトリへ PR を作る

```bash
git add pyproject.toml docs/conf.py uv.lock tests
git commit -m "chore: release <version>"
git push -u origin release/<version>
gh pr create --repo usaturn/maatlog --base main --title "chore: release <version>" --body ...
```

`--repo usaturn/maatlog` を必ず付ける。付けない `gh` 呼び出しは親 checkout の `origin` に解決され、別リポジトリの同番号 PR を操作する。

## 手順 3: 公開 CI gate

`PR_NUMBER` は手順 2 で作った公開 PR の番号。

```bash
# version-export public CI gate
gh pr checks "$PR_NUMBER" --repo usaturn/maatlog --watch
gh pr checks "$PR_NUMBER" --repo usaturn/maatlog --json name,bucket,workflow
```

- 公開 CI の matrix（full/minimum/latest）がすべて green であること。
- C の secret scan job が公開 main に入っている場合は、その job も成功していること。
- 親リポジトリの CI 免除（課金の都合で親 PR は CI 完了を待たない規約）は、**公開リポジトリの PR には適用しない**。green を確認せずに merge してはならない。

## 手順 4: merge と merge SHA の固定

```bash
gh pr merge "$PR_NUMBER" --repo usaturn/maatlog --squash
git -C public fetch origin main
gh pr view "$PR_NUMBER" --repo usaturn/maatlog --json mergeCommit --jq .mergeCommit.oid
git -C public rev-parse origin/main
```

`gh pr view` の mergeCommit と `rev-parse origin/main` が一致することを確認し、その値を `RELEASE_SHA` として記録する。以降のタグはこの merge SHA を対象にする。

## 手順 5: タグと GitHub Release

PyPI 公開は **公開リポジトリの `v*` タグ push** が唯一のトリガー（公開側 `.github/workflows/publish-to-pypi.yml`）。親リポジトリのタグでは発火しない。

### 5-1. リリースノートを作る

差分の材料:

```bash
git -C public fetch origin main
git -C public log --oneline "v<前版>..origin/main"
```

`--generate-notes` は使わない（英日併記にならない）。以下の形で本文ファイルを作る。ユーザ承認は不要。

**本文ファイルはリリース worktree の中に作らない。** `"$NOTES_DIR/release-notes-<version>.md"` として作り、以降これを `<ノートファイル>` と表記する。Release 作成後は GitHub Release の本文（`gh release view "v$VERSION" --repo usaturn/maatlog --json body`）を基準にし、ローカルのファイルは手順 5-3 で消す。

### 取捨選択の基準

`Changes` に載せるのは「**利用者から観測できる変化**」のみ。`v<前版>..origin/main` のコミットをそのまま列挙するのではなく、利用者への影響単位に束ねて書く。

**載せる**（利用者向け）:
- 挙動・出力・見た目を変える変更（新機能・修正・挙動変更・廃止）
- 破壊的変更（最上部に明示。`**BREAKING:**` を付け、必要な移行手順を併記する。プロジェクト方針「Theme API は下位互換しない破壊的変更」に沿い、公開 API の変更は必ず破壊的変更として明示する）
- 依存・環境の変更で利用者に影響があるもの

**載せない**（内部変更。明示的に除外する）:
- リリース運用のみの変更（バージョン bump・リリースワークフロー内部）
- テスト・CI・lint・リファクタなど、利用者から観測できない変更
- ドキュメントの内部的な更新（公開 API・挙動の初出説明を除く）

`Changes` 内は優先度順に並べる: 破壊的変更 → 新機能/追加 → 修正 → 挙動・見た目の変更 → 内部変更（必要な場合のみ）。文は「何ができるようになった／変わったか」を利用者視点で動詞始まりに簡潔に書く。英語側と日本語側は必ず 1 対 1 で対応させる。

```markdown
## Overview

<このリリースが何を変えたかを英語で 1〜3 文>

## Changes

**BREAKING:**
- <破壊的変更と移行手順（英語）>

- <利用者から観測できる変化のみを、影響単位で。優先度順: 新機能 → 修正 → 挙動・見た目の変更>
- ...

---

## 概要

<同じ内容を日本語で 1〜3 文>

## 変更点

**破壊的変更:**
- <破壊的変更と移行手順（日本語）>

- <日本語の箇条書き。英語側と 1 対 1 で対応させる>
- ...
```

### 5-2. タグを push して Release を作る

**タグ push はやり直しが効かない。** 次の guard を先に通す。ここを飛ばして下のブロックへ進まない。

`VERSION` は依頼された版、`RELEASE_SHA` は手順 4 で記録した merge SHA。親 checkout から実行する例:

```bash
# version-export tag guard
if ! git -C public fetch origin main; then
    printf 'version-export: cannot fetch public origin/main\n' >&2
    exit 1
fi
ACTUAL_SHA="$(git -C public rev-parse origin/main)"
if [[ "$ACTUAL_SHA" != "$RELEASE_SHA" ]]; then
    printf 'version-export: public origin/main moved from %s to %s; re-verify before tagging\n' "$RELEASE_SHA" "$ACTUAL_SHA" >&2
    exit 1
fi
if ! REMOTE_TAGS="$(git -C public ls-remote --tags origin "v$VERSION")"; then
    printf 'version-export: cannot list remote tags\n' >&2
    exit 1
fi
if printf '%s' "$REMOTE_TAGS" | grep -q .; then
    printf 'version-export: tag v%s already exists on the public remote\n' "$VERSION" >&2
    exit 1
fi
```

`origin/main` が記録した merge SHA と違う、またはタグが既にある場合は、tag / push に進まず原因を報告する。

guard が通ってからタグを打つ。既存の `v0.0.0` / `v0.0.1` は注釈タグなので、注釈タグで揃える。

```bash
git -C public tag -a "v$VERSION" -m "maatlog $VERSION" "$RELEASE_SHA"
git -C public push origin "v$VERSION"
gh release create "v$VERSION" --repo usaturn/maatlog --verify-tag \
  --title "v$VERSION" --notes-file <ノートファイル>
```

タグ push で PyPI 公開ワークフローが走る。`--verify-tag` は、先に push したタグが存在することを検証してから Release を作成するための指定。Release 作成はこのワークフローを再発火させない（トリガーは `workflow_dispatch` とタグ push のみ）。

### 5-3. 公開を確認する

推測で「成功したはず」と報告しない。次の 3 つを実際の出力で確かめる。

```bash
gh run list --repo usaturn/maatlog --workflow "Publish Python distribution" --limit 3
gh run watch <run-id> --repo usaturn/maatlog        # completed / success を確認
curl -fsS "https://pypi.org/pypi/maatlog/$VERSION/json" > /dev/null && echo "PyPI OK"
gh release list --repo usaturn/maatlog
```

ワークフローが失敗していたら、Release は作成済みでもリリースは未完了である。ログを読んで報告する。

Release の本文が `<ノートファイル>` と一致していることを確認してから、セッションディレクトリを消す。

```bash
NOTES_DIR=<表示された絶対パス>
gh release view "v$VERSION" --repo usaturn/maatlog --json body --template '{{.body}}' | diff - "<ノートファイル>" && rm -rf -- "${NOTES_DIR:?}"
```

`diff` が差分を出した場合は `$NOTES_DIR` を消さず、完全パスを報告する。`NOTES_DIR` が空なら `:?` が失敗し、何も消さない。

## 親リポジトリとの関係

- 通常のリリースでは親リポジトリに PR を作らない。親側で `public/` submodule の指すコミットを進める checkpoint が必要なときだけ、明示的に依頼された別タスクの別 PR で行う。
- 親リポジトリの CI 免除（課金の都合）は親の PR にだけ適用する。公開 PR の green 確認を免除しない。
- リリース worktree が submodule 由来の場合、`public/` 自体の checkout は動かしていないため親の状態は変わらない。メイン作業ツリーの `modified: public` 後片付け手順は不要になった。

## 誤りやすい点

| やりがちな判断 | 実際 |
|---|---|
| 親リポジトリで version を bump して公開へ運ぶ | バージョン番号の定義元は公開 `pyproject.toml`。公開側で bump して公開 PR を出す |
| `pyproject.toml` と `docs/conf.py` だけ直す | テスト 2 ファイルに版番号が直書きされており必ず落ちる |
| 版番号を一括置換して終わり | テスト関数名と否定アサート (`not in`) は置換では直らない |
| `uv.lock` を手編集する | `uv lock` で再生成する |
| 公開 PR で CI を待たずに `gh pr merge` する | `gh pr checks --repo usaturn/maatlog --watch` で green を確認してからマージする |
| `gh pr merge --delete-branch` を付ける | リモートブランチ削除は `repo-cleanup-after-merge` のユーザ確認ゲートの管轄 |
| `public/` 内でブランチを切り替えて作業する | 親に `modified: public` が残る。submodule の別 worktree か単独 clone を使う |
| 親リポジトリにタグを打つ | PyPI トリガーは公開リポジトリのタグ |
| `gh release create --generate-notes` で済ませる | 英日併記の本文を自分で書く |
| リリースノート本文をリリース worktree 直下に作る | 片付け時に判定不能な untracked として残る。親の main worktree の `tmp/agents/`（`$NOTES_DIR`）に作る |
| Release を作った時点で完了と報告する | ワークフロー成功と PyPI 反映を実出力で確認するまで未完了 |
| `gh` 呼び出しの `--repo` を省略する | 親 checkout では親リポジトリへ解決される。すべての `gh` に `--repo usaturn/maatlog` を付ける |

## 完了チェックリスト

- [ ] バージョン文字列の残存が無い（手順 1-1 の版固有検索 — `maatlog-<旧版>` / `Version: <旧版>` / 版番号入りテスト関数名 — がすべて空。`pyproject.toml` / `docs/conf.py` / `uv.lock` の管理箇所には新版が入っている。`docs/Makefile` の `0.0.0.0` 等の無関係な一致は対象外）
- [ ] リリース worktree で `verify.sh full` が通り、公開 PR を公開 CI green 確認後に `--squash` でマージ済み
- [ ] `RELEASE_SHA` が公開 `origin/main` の merge commit と一致していることを確認済み
- [ ] tag guard（`origin/main` 不変・`v<version>` 未使用）を通してから注釈タグを push 済み
- [ ] 英日併記のリリースノートを `$NOTES_DIR`（親の main worktree の `tmp/agents/`）に作成済み（リリース worktree 直下に置いていない）
- [ ] `gh release create` を実行済み
- [ ] "Publish Python distribution" の成功、PyPI 上の新バージョン、`gh release list` を実出力で確認済み
- [ ] Release 本文と `<ノートファイル>` の一致を確認し、`$NOTES_DIR` を削除済み
- [ ] リリース worktree に untracked の生成物が残っていない（`git -C <リリース worktree> status --short` が空）
- [ ] 残ったブランチ／worktree を `repo-cleanup-after-merge` に引き継ぎ済み

## 関連スキル

- `repository-ownership` — 作業対象リポジトリの判定と `public/` の origin 確認
- `repo-cleanup-after-merge` — リリース後に残るブランチ・worktree・リモートブランチの整理
