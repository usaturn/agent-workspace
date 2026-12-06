# resonite-photo-offset（usaturn/resonite-photo-offset）の規則

- リポジトリ: [usaturn/resonite-photo-offset](https://github.com/usaturn/resonite-photo-offset)。種類: `item`、公開範囲: `public`、登録名: `resonite-photo-offset`。
- `repo-create` で作ったものではなく、ResoLoop のワールドプロジェクトから抽出した既存のリポジトリ。`LICENSE` は無い。機能は開発中。
- 内容は、Resonite の Shift+P（撮影）のカメラ位置をアバターのメニューから調整するツール。宣言は `content/photo-offset/`、ProtoGraph は `flux/photo-offset/`、初期接続用の CLI（Photo Offset CLI）は `scripts/photo_offset.py`、オフラインの回帰テストは `tests/test_photo_offset.py` にある。

## 準備と作業場所

- `auto_prepare = false`。必要になったらワークスペースの main worktree の root で `uv run --project tools/devenv --locked python -m tools.workspace prepare resonite-photo-offset` を実行する。登録された clone（`projects/resonite-photo-offset`）は編集しない。
- 変更する場合は、clone の最新の `origin/main` からワークスペースの `.claude/worktrees/` に作業 worktree を作る（`repository-ownership` の「プロジェクトの振り分け先」）。clone の中には worktree を作らない。編集・検証・commit の前に、作業 worktree の root で `repository-ownership` の `assert_working_root resonite-photo-offset` を実行する。
- Issue・PR の操作には毎回 `--repo usaturn/resonite-photo-offset` を指定する。
- 同梱スキルは [resoloop.md の「同梱スキル」](resoloop.md#同梱スキル)の手順に従い、使う CLI と同じ版をワークスペースから読み込む。Spec・Plan はワークスペースの `docs_draft/superpowers/` に置く。

## リポジトリ内の `AGENTS.md` との関係

ワークスペースの規則とリポジトリ内の `AGENTS.md` を併読する。Issue・PR・worktree の扱いはワークスペースの規則に従い、`main` に直接 push せず、PR で取り込む。

リポジトリ内の `AGENTS.md` が定める Photo Offset 固有の制約も守る。所有ルート（`ResoLoop_Test_*`）と意図した撮影参照の範囲だけを対象にし、`Root`・未検証の ID・所有外のユーザーコンテンツ・第三者や既存の撮影参照を変更しない。装備中のアバターへ apply / deploy しない。Resonite の ID はセッション固有なので、再起動・再接続の後は現在の観測から取り直す。リポジトリ内の `AGENTS.md` は書き換えない。

README の「必要な環境」は create-reso-world の Dev Container を前提にしている。このワークスペースの検証（下の「検証・公開」）には、実 Resonite・実 `resoloop`・`flux-sdk`・Resonite の managed DLL は要らない。

## 実機（Resonite）に触る作業

この登録で使えるようにするのは、ソースの編集、実機の要らない検証、Issue・PR の流れである。実 Resonite のセッションに対する Photo Offset CLI の `prepare`・`connect`・`disconnect`、`resoloop diff`・`apply` は、このワークスペースからは実行しない。`prepare` は実機を書き換えないが、実セッションを観測して bundle を作るので同じ扱いにする。ワークスペースの clone を用意する `prepare resonite-photo-offset`（`tools.workspace`）とは別の操作である。

studio worktree（`.agents/scripts/studio_worktree.py` の `create`・`bind-state`・`run`）も作らない。Photo Offset CLI の state は bundle の下に置かれ、`studio_worktree.py` が前提とする `.resoloop/state/<所有キー>.json` と同じ配置とは限らない。実機の作業と、studio worktree・state への対応は、必要になった段階で別の Issue で扱う。既存の pytest が偽の `resoloop` を使って CLI を確かめることは、この制限に含めない。

## 追跡するファイルと commit しないもの

- `content/photo-offset/`・`flux/photo-offset/` は Git で追跡している。ほかの Resonite のリポジトリの規則にある「追跡していない資産の移行待ち」は、このリポジトリには当たらない。
- 実セッションの bundle・state を作業 worktree へ写さない。
- `.resoloop/`・`artifacts/`・`tmp/`・`*.brson`・`flux/build/`・`flux/.protograph/` と、実セッションの ID を含むファイル（プローブ・fixture の宣言、deploy manifest など）を commit しない。前の 6 つは `.gitignore` で除外しているが、ID を含むファイルは名前では除外できないので、stage する前に差分で確かめる。

## 検証・公開

`repository-ownership` の関数を定義したうえで、作業 worktree の root で実行する。登録値は次の形で `bash -c` に渡す。

```bash
assert_working_root resonite-photo-offset &&
  VERIFY=$(workspace_cli show resonite-photo-offset | jq -er .verify) &&
  bash -c "$VERIFY" </dev/null
```

`projects.toml` の `verify` の値:

```text
uv run --locked pytest
```

- `uv.lock` があるので、`uv run --locked` が作業 worktree に `.venv` を作り、依存（pytest）を入れる。依存がまだ無ければ、取得のためにネットワークを使う。
- テストは偽の `resoloop` を使って Photo Offset CLI の各サブコマンドを実行する。実 Resonite のセッションには接続しない。実機での動作は保証しない。
- テストが 0 件になった場合の終了コード 5 は成功としない。既存のテストを除外して合格させない。
- GitHub Actions は無効で `ci_required = false`。ローカルで検証する。`release = false` のため `version-export` の対象外。

### 公開前の秘密検査

[resoloop.md の「公開前の秘密検査」](resoloop.md#公開前の秘密検査)に従う。取り込み先の base に `.gitleaks.toml` があれば、作業 worktree の root で `scan_before_push resonite-photo-offset origin main` を使う。

base に `.gitleaks.toml` が無い場合は、作業ツリーに `.gitleaks.toml`・`.gitleaksignore`（リンクを含む）が無いことを確認してから、承認済みの版の Gitleaks の既定の設定で検査する。作業ツリーにこれらのファイルがあれば停止する。base の設定を読めなかっただけの場合は「無い」と扱わない。

```bash
# VERIFIED_SHA は正式検証に通った完全な commit SHA。
assert_working_root resonite-photo-offset &&
  [[ -n "${VERIFIED_SHA:-}" && ! -e .gitleaksignore && ! -L .gitleaksignore &&
     ! -e .gitleaks.toml && ! -L .gitleaks.toml ]] &&
  BASE_SHA=$(scan_base_sha origin main) &&
  BASE_CONFIG=$(git ls-tree --full-tree --name-only "$BASE_SHA" -- .gitleaks.toml) &&
  [[ -z "$BASE_CONFIG" ]] &&
  SCANNED_SHA=$(git rev-parse --verify HEAD) &&
  [[ "$SCANNED_SHA" == "$VERIFIED_SHA" ]] &&
  scan_commit_range "$BASE_SHA" "$SCANNED_SHA"
```

秘密検査に通り、検査した SHA と検証済みの SHA が一致する場合だけ、その SHA を指定して feature branch に push する。

## Issue の対象領域（area: ラベル）

| ラベル | 色 | 説明 |
| --- | --- | --- |
| `area: code` | `1d76db` | 制作ソース・設定 |
| `area: docs` | `1d76db` | README などの文書 |
| `area: test-ci` | `1d76db` | テスト・検証 |
