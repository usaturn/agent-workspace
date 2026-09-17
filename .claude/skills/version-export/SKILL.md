---
name: version-export
description: "MaatLog を指定したバージョンでリリースするときに使う。「0.1.0 にして export して」「バージョンを上げて公開リポジトリに反映して」「新しいバージョンを PyPI に出して」「リリースを作って」「リリースノートを書いて」といった依頼、および version bump 後に public 同期・タグ・GitHub Release のいずれかが必要になった場面、リリース後に親リポジトリで `modified: public` が消えない場面でトリガーする。バージョン番号が未指定の依頼も対象。"
---

# バージョン指定リリース export

MaatLog を指定バージョンで公開リポジトリ (`usaturn/maatlog`) へ export し、PyPI 公開と GitHub Release、そして親リポジトリの後片付けまでを **エージェントが最後まで実行する**手順。

**中核原則: バージョンは親リポジトリで確定させる。export はそれを公開リポジトリへ運ぶだけ。**
`public/` 側でバージョン文字列を書き換えてはならない。`classify_state` は親 worktree の shared スナップショットと public のコミットを digest 比較するため、公開側だけを編集すると差分が「未 import」として検出され、次の export で巻き戻る。

## リポジトリの対応

| 呼び方 | 実体 | `gh` での指定 |
|---|---|---|
| 親リポジトリ | `usaturn/maatlog-poc` | `--repo` を付けない |
| 公開リポジトリ | `usaturn/maatlog` | `--repo usaturn/maatlog` を必ず付ける |

マージ方式も揃えないと履歴が乱れる。**親は merge commit (`--merge`)、公開は squash (`--squash`)** である（既存履歴がそうなっている）。

## エージェントが実行する範囲

プロジェクト CLAUDE.md の「デプロイとプロビジョニングは人間が行う」に対し、**本スキルの手順は明示的な例外**である。次をすべてエージェントが実行する。

- 3 つの PR (bump / export / gitlink) の作成と `gh pr merge`
- 公開リポジトリへの `git push`
- `v<version>` タグの push（= PyPI 公開ワークフローの発火）
- `gh release create`
- フェーズ 5 の後片付け

例外はこの 2 つのリポジトリのリリース経路に限る。他のデプロイ／プロビジョニングには波及しない。

**エージェントが実行しないもの:** リモートブランチの削除。マージ後のブランチ／worktree 整理は `repo-cleanup-after-merge` スキルに渡す（ユーザ確認ゲートがそちらにある）。`gh pr merge` に `--delete-branch` を付けない。

## 開始前に確定させること

**バージョン番号。** 依頼に含まれていなければ `AskUserQuestion` で確認する。現行版は `grep '^version' pyproject.toml` で確認する。

これ以外にユーザの承認待ちは無い。リリースノートも含め、エージェントが作って進める。

## 作業場所

**フェーズ 1〜4 を 1 つのリリース worktree で行う。** 途中で作業ツリーを変えない。フェーズ 5 だけがメイン作業ツリー (`/workspaces/maatlog`) に戻る。

```bash
cd /workspaces/maatlog
git fetch origin
git worktree add -b release/<version> .claude/worktrees/release-<version> origin/main
cd .claude/worktrees/release-<version>
git submodule update --init public          # 必須
```

`git worktree add` は submodule を展開しないため、初期化しないと `public/` が空になり `status` / `export` / `ack` が `public checkout missing` で失敗し、`verify.sh full` も `test_publish_workflow_contract` で落ちる。

`.worktrees/` は `public_sync` が import / export の作業 worktree（`public-import-<short>` / `public-export-<short>`）を作るために使うディレクトリなので、リリース worktree はそこに作らない。

### 一時生成物の置き場所

**リリース worktree の中に、追跡されない生成物を作らない。** リリースノート本文のような使い捨てファイルは、セッションの scratchpad ディレクトリ（システムプロンプトが指定する `/tmp/claude-*/<project>/<session>/scratchpad`。指定が無い環境では `mktemp -d` の出力）に置く。

**原則: 生成物は worktree の外に出す。** 追跡もされず gitignore もされないファイルを worktree 内に作らない。

worktree 直下の untracked ファイルは、`repo-cleanup-after-merge` から見るとユーザの未保存データと区別が付かない。正本と照合する述語が無いため、片付けのたびにゲート A（git 管理外ファイルの削除確認）で停止し、毎回ユーザの判断を要求することになる。

`.gitignore` への追加は解にならない。gitignore 対象は `repo-cleanup-after-merge` の「やらないこと」で削除禁止であり、訊かれなくなる代わりに判定不能なまま残り続ける。

## フェーズ 1: バージョン bump（親リポジトリ）

### 1-1. 現行バージョン文字列を全網羅する

版番号の残存確認は**版固有の表現に限定して検索する**。裸の `<現行版>` で grep すると無関係な値（`docs/Makefile` の bind address `0.0.0.0`、依存パッケージの版 `40.0.0` など）まで拾い、残存確認が成立しなくなる。

```bash
# 管理箇所はキーを直接見る（正規の箇所に旧版が見えることを確認してから更新する）
grep '^version' pyproject.toml
grep '^release' docs/conf.py
grep -A1 '^name = "maatlog"' uv.lock

# テスト群は版固有の表現だけで検索する
grep -rnF 'maatlog-<現行版>' tests tools --include='*.py'
grep -rnF 'Version: <現行版>' tests tools --include='*.py'
grep -rn "def test_.*<現行版をアンダースコア区切りにした形>" tests tools --include='*.py'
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
| `tools/public_sync/tests/test_distribution_gate.py` | `maatlog-<版>/...` のアーカイブメンバ名 |
| `tools/public_sync/tests/test_shared_quality_entrypoint.py` | `FORBIDDEN_SHARED_TEXT` の `maatlog-<版>/sync/`、`maatlog-<版>/tools/` |

`tests/acceptance/test_distribution.py` の `WHEEL_NAME` / `SDIST_NAME` は fixture が glob で見つけた成果物名との
比較に使うため、更新漏れは `AssertionError` になる。integration test 側の同名定数は実 `dist/` の固定パスではなく、
stub が作る fake artifact 名と manifest の期待値を揃えるためのものである。

### 1-2. 版番号を含む識別子とアサートも直す

置換だけでは落ちる箇所がある。以下を必ず個別に確認する。

- **テスト関数名**に版番号が入っている。数を決め打ちせず、必ず次で洗い出してから全部リネームする。

  ```bash
  grep -rn "def test_.*<現行版をアンダースコア区切りにした形>" tests tools --include='*.py'
  # 例: 0.0.0 なら  grep -rn "def test_.*0_0_0" tests tools --include='*.py'
  ```
- **否定アサート**が存在する: `tests/acceptance/test_distribution.py` の `test_docs_release_matches_distribution_version` は
  `assert 'release = "0.0.0"' in text` と `assert 'release = "0.1.0"' not in text` の対になっている。
  この否定側は「次に上げようとしている版」を弾く番人なので、**新バージョンがちょうど否定側の値だと必ず失敗する。**
  肯定側を新バージョンに、否定側をさらに次の版（例: 0.1.0 へ上げるなら 0.2.0）に書き換える。

### 1-3. lock 再生成と検証

```bash
uv lock                       # uv.lock の maatlog エントリを更新（verify.sh 冒頭の uv lock --check 対策）
./scripts/ci/verify.sh full   # 唯一の検証入口
```

### 1-4. PR を作ってマージする

```bash
git add -A
git commit -m "chore: release <version>"
git push -u origin release/<version>
gh pr create --base main --title "chore: release <version>" --body ...
gh pr merge --merge                           # 親は merge commit。CI は待たない
```

`--repo` は付けない（親リポジトリ）。親（`usaturn/maatlog-poc`）の PR は CLAUDE.md どおり CI の完了を待たない（課金の都合で CI が失敗するため）。直前の `verify.sh full`（1-3）が通っていれば `gh pr merge --merge` する。公開側の CI green ゲートはフェーズ 2 だけである。

## フェーズ 2: export（公開リポジトリへ）

bump が `origin/main` にマージされてから実行する。マージ前に export すると公開側が親の `origin/main` より先行し、以後の同期が壊れる。

```bash
git fetch origin && git reset --hard origin/main   # リリース worktree を更新
git submodule update --init public
uv run python -m tools.public_sync status
```

`state` の扱い:

| state | 対応 |
|---|---|
| `export-required` | そのまま次へ |
| `synchronized` | bump が origin/main に入っていない。フェーズ 1 に戻る |
| `import-required` | 公開側が先行している。`next_action` に従い `import` または `ack` で解消してから再開 |
| `unsafe` | 手順を進めず原因を報告する |

```bash
uv run python -m tools.public_sync export
```

出力 JSON の `worktree`（`.worktrees/public-export-<short>`）へ移動し、そこで:

```bash
./scripts/ci/verify.sh full
git diff --cached --stat        # バージョン関連以外の差分が意図通りか確認
git commit -m "chore: release <version>"
git push origin HEAD            # ブランチ名は export が付けた sync/export-parent-<short>
gh pr create --repo usaturn/maatlog --base main --title "chore: release <version>" --body ...
gh pr checks --repo usaturn/maatlog --watch
gh pr merge --repo usaturn/maatlog --squash    # 公開は squash
```

`--repo usaturn/maatlog` を必ず付ける。

マージ後、export worktree は自動削除されない。エラー時も含め、エラーメッセージ末尾の cleanup コマンド（`git -C <public> worktree remove <path>`）で必ず片付ける。残っていると次回 export が `worktree already exists` で失敗する。

## フェーズ 3: gitlink を ack（親リポジトリ）

公開側 PR をマージしたら、**リリース worktree に戻って** 実行する。

```bash
cd /workspaces/maatlog/.claude/worktrees/release-<version>
git switch -c release/<version>-gitlink      # フェーズ 2 で origin/main に reset 済みのため新しいブランチを切る
uv run python -m tools.public_sync ack
git commit -m "chore: advance public gitlink to <version>"
git push -u origin release/<version>-gitlink
gh pr create --base main --title "chore: advance public gitlink to <version>" --body ...
gh pr merge --merge                           # 親 PR。CI は待たない
```

- **この PR は親リポジトリ側に立てる。`--repo usaturn/maatlog` を付けてはならない。** 公開リポジトリに gitlink は存在しない。フェーズ 2 のコマンドから `--repo` をそのまま引き写す事故が起きやすい。bump と同様、親 PR なので CI の完了は待たない。
- フェーズ 1 のブランチ `release/<version>` はフェーズ 2 の `git reset --hard origin/main` で push 済みの内容から離れている。使い回すと push が非 fast-forward で弾かれるので、上記のとおり別ブランチを切る。
- **ここで使うのは `ack` であって `import` ではない。** `prepare_ack` は shared 変更を含む advance でも、親 worktree と公開側 P1 の digest が一致すれば通す。export 由来のマージは定義上一致するので `ack` が正解。`import` を回すと不要な worktree を作るだけになる。
- **`ack` は「実行したリポジトリの index」に gitlink を stage する。** 別のツリーで実行してから feature ブランチで commit しようとしても、stage は移らない。必ずフェーズ 1〜2 と同じリリース worktree で実行し、その場で commit する。
- `ack` は `public/` の中で `git fetch origin main` を自分で実行する。手動 fetch は不要。ただし `public/` が detached HEAD かつ clean でないと弾かれる。
- ack が `import before ack` で拒否された場合は、公開側 PR が未マージか、マージ後に公開側だけが進んでいる。`status` を取り直して判断する。

## フェーズ 4: タグと GitHub Release

PyPI 公開は **公開リポジトリの `v*` タグ push** が唯一のトリガー（`public/.github/workflows/publish-to-pypi.yml`）。親リポジトリのタグでは発火しない。

### 4-1. リリースノートを作る

差分の材料:

```bash
git -C public fetch origin main
git -C public log --oneline v<前版>..origin/main
```

`--generate-notes` は使わない（英日併記にならない）。以下の形で本文ファイルを作る。ユーザ承認は不要。

**本文ファイルはリリース worktree の中に作らない。** scratchpad に `release-notes-<version>.md` として作り、以降これを `<ノートファイル>` と表記する（「作業場所 — 一時生成物の置き場所」を参照）。本文の正本は作成後の GitHub Release（`gh release view v<version> --json body`）であり、ローカルのファイルはタグ push 後に不要になる。

### 取捨選択の基準

`Changes` に載せるのは「**利用者から観測できる変化**」のみ。`v<前版>..origin/main` のコミットをそのまま列挙するのではなく、利用者への影響単位に束ねて書く。

**載せる**（利用者向け）:
- 挙動・出力・見た目を変える変更（新機能・修正・挙動変更・廃止）
- 破壊的変更（最上部に明示。`**BREAKING:**` を付け、必要な移行手順を併記する。プロジェクト方針「Theme API は下位互換しない破壊的変更」に沿い、公開 API の変更は必ず破壊的変更として明示する）
- 依存・環境の変更で利用者に影響があるもの

**載せない**（内部変更。明示的に除外する）:
- リリース運用のみの変更（バージョン bump・gitlink 更新・リリースワークフロー内部）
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

### 4-2. タグを push して Release を作る

**タグ push はやり直しが効かない。** 次の事前確認を先に通す。ここを飛ばして下のブロックへ進まない。

```bash
git -C public fetch origin main
git -C public log --oneline -1 origin/main          # フェーズ 2 でマージした公開側リリースコミットであること
git -C public ls-remote --tags origin 'v<version>'  # 出力が空（タグ未使用）であること
```

`origin/main` が想定と違う、またはタグが既にある場合は、tag / push に進まず原因を報告する。

事前確認が通ってからタグを打つ。既存の `v0.0.0` / `v0.0.1` は注釈タグなので、注釈タグで揃える。

```bash
git -C public tag -a v<version> -m "maatlog <version>" origin/main
git -C public push origin v<version>
gh release create v<version> --repo usaturn/maatlog --verify-tag \
  --title "v<version>" --notes-file <ノートファイル>
```

タグ push で PyPI 公開ワークフローが走る。`--verify-tag` は、先に push したタグが存在することを検証してから Release を作成するための指定。Release 作成はこのワークフローを再発火させない（トリガーは `workflow_dispatch` とタグ push のみ）。

### 4-3. 公開を確認する

推測で「成功したはず」と報告しない。次の 3 つを実際の出力で確かめる。

```bash
gh run list --repo usaturn/maatlog --workflow "Publish Python distribution" --limit 3
gh run watch <run-id> --repo usaturn/maatlog        # completed / success を確認
curl -fsS "https://pypi.org/pypi/maatlog/<version>/json" > /dev/null && echo "PyPI OK"
gh release list --repo usaturn/maatlog
```

ワークフローが失敗していたら、Release は作成済みでもリリースは未完了である。ログを読んで報告する。

## フェーズ 5: 後片付け（メイン作業ツリー）

**ここまでで終わりにしない。** フェーズ 1〜4 はすべてリリース worktree で行っており、メイン作業ツリー `/workspaces/maatlog` は取り残されている。この状態でユーザが `git fetch && git checkout origin/main && git status` を叩くと、必ずこう出る。

```
Changes not staged for commit:
	modified:   public (new commits)
```

**これは「未コミットの変更」ではない。** `git checkout` は submodule の作業ツリーを動かさないため、`public/` の checkout が旧コミットのまま取り残され、新しい gitlink との差として見えているだけである。

```bash
cd /workspaces/maatlog
git fetch origin --prune
git status --short -- . ':!public'          # public 以外が空であることを確認
git checkout --detach origin/main           # ローカル main ブランチは作らない（プロジェクト規約）
git submodule update --init public          # ← modified: public はこれで消える
git status                                  # 空になったことを確認
git submodule status                        # 先頭に + / - が付かないことを確認
```

`git submodule update` は不足コミットを自分で fetch するので、`public/` 側で先に fetch する必要は無い。

`git status --short -- . ':!public'` が空でなければ、ユーザの作業途中である。**checkout せずに報告して止まる。**

### `modified: public` にやってはいけないこと

| やりがちな操作 | 何が起きるか |
|---|---|
| `git add public && git commit` | **リリースを巻き戻す。** stage されるのは「作業ツリーの現在の submodule コミット」= 旧版であり、advance したばかりの gitlink を旧コミットへ戻す commit ができる |
| `git restore public` / `git checkout -- public` | 何も直らない。gitlink の復元であって submodule の作業ツリーは動かない |
| `git submodule update` を `--init` 無しで叩いて「効かなかった」と報告する | 未初期化なら無言の no-op になる。`--init` を付ける |
| 「gitignore すればよい」「無視してよい差分」と説明して放置する | 次に誰かが `git add -A` した瞬間に gitlink が巻き戻る |

### ブランチと worktree

リリース worktree (`.claude/worktrees/release-<version>`) と 2 本のローカルブランチ、公開側のリモートブランチが残る。これらの整理は `repo-cleanup-after-merge` スキルに渡す（リモートブランチ削除のユーザ確認ゲートがそちらにある）。本スキルではリモートブランチを消さない。

## 誤りやすい点

| やりがちな判断 | 実際 |
|---|---|
| `public/` 側で version を書き換えて export する | 親で確定させる。公開側編集は次の同期で巻き戻る |
| `pyproject.toml` と `docs/conf.py` だけ直す | テスト 3 ファイルに版番号が直書きされており必ず落ちる |
| 版番号を一括置換して終わり | テスト関数名と否定アサート (`not in`) は置換では直らない |
| `uv.lock` を手編集する | `uv lock` で再生成する |
| 親（maatlog-poc）の bump / gitlink で CI green を待ってからマージする | 親 PR は CI を待たない。ローカル `verify.sh full` のあと `gh pr merge` する |
| 公開（maatlog）PR で CI を待たずに `gh pr merge` する | `gh pr checks --repo usaturn/maatlog --watch` で green を確認してからマージする |
| 親も公開も同じマージ方式で通す | 親は `--merge`、公開は `--squash` |
| `gh pr merge --delete-branch` を付ける | リモートブランチ削除は `repo-cleanup-after-merge` のユーザ確認ゲートの管轄 |
| 公開側マージ後に `import` を回す | 正解は `ack` |
| `ack` を別ツリーで実行して feature ブランチで commit する | stage は移らない。同じ worktree で実行して commit する |
| gitlink の PR を `--repo usaturn/maatlog` で立てる | gitlink は親リポジトリのもの。`--repo` なしで立てる |
| フェーズ 1 のブランチを gitlink commit に使い回す | reset 済みで非 fast-forward になる。新しいブランチを切る |
| リンク worktree でそのまま `status` を叩く | `git submodule update --init public` が先 |
| 親リポジトリにタグを打つ | PyPI トリガーは公開リポジトリのタグ |
| `gh release create --generate-notes` で済ませる | 英日併記の本文を自分で書く |
| リリースノート本文をリリース worktree 直下に作る | 片付け時に判定不能な untracked として残り、ゲート A で毎回ユーザ確認を要求する。scratchpad に作る |
| Release を作った時点で完了と報告する | ワークフロー成功と PyPI 反映を実出力で確認するまで未完了 |
| フェーズ 4 で終わってメイン作業ツリーを放置する | ユーザ側に `modified: public` が残る。フェーズ 5 まで実行する |
| `modified: public` を `git add public` で解消する | リリースを巻き戻す。`git submodule update --init public` が正解 |

## 完了チェックリスト

- [ ] バージョン文字列の残存が無い（フェーズ 1-1 の版固有検索 — `maatlog-<旧版>` / `Version: <旧版>` / 版番号入りテスト関数名 — がすべて空。`pyproject.toml` / `docs/conf.py` / `uv.lock` の管理箇所には新版が入っている。`docs/Makefile` の `0.0.0.0` 等の無関係な一致は対象外）
- [ ] 親側 `verify.sh full` が通り、bump PR を CI 待ちせず `--merge` でマージ済み
- [ ] export worktree で `verify.sh full` が通り、公開側 PR を CI green 確認後に `--squash` でマージ済み
- [ ] export worktree を cleanup 済み
- [ ] `ack` 後に `status` が `synchronized`、gitlink 更新 PR をマージ済み
- [ ] 英日併記のリリースノートを scratchpad に作成済み（リリース worktree 直下に置いていない）
- [ ] `v<version>` タグ push と `gh release create` を実行済み
- [ ] "Publish Python distribution" の成功、PyPI 上の新バージョン、`gh release list` を実出力で確認済み
- [ ] メイン作業ツリーが `origin/main` に detach 済みで、`git status` が空（`modified: public` が無い）
- [ ] リリース worktree に untracked の生成物が残っていない（`git -C <リリース worktree> status --short` が空）
- [ ] 残ったブランチ／worktree を `repo-cleanup-after-merge` に引き継ぎ済み

## 関連スキル

- `repo-cleanup-after-merge` — フェーズ 5 で残るブランチ・worktree・リモートブランチの整理
