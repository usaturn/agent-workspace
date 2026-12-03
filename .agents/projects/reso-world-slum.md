# reso-world-slum（usaturn/reso-world-slum）の規則

- リポジトリ: [usaturn/reso-world-slum](https://github.com/usaturn/reso-world-slum)。種類: `world`、公開範囲: `public`、登録名: `reso-world-slum`。
- `repo-create` で作ったものではなく、create-reso-world から切り出した既存のリポジトリ。`LICENSE` は無い。
- 所有キーは `slum02`、所有ルートスロットは `Slum02_Slum`。

## 準備と作業場所

- `auto_prepare = false`。必要になったらワークスペースの main worktree の root で `uv run --project tools/devenv --locked python -m tools.workspace prepare reso-world-slum` を実行する。登録された clone（`projects/reso-world-slum`）は編集しない。
- 変更する場合は、clone の最新の `origin/main` からワークスペースの `.claude/worktrees/` に作業 worktree を作る。編集・検証・commit の前に、作業 worktree の root で `repository-ownership` の `assert_working_root reso-world-slum` を実行する。
- Issue・PR の操作には毎回 `--repo usaturn/reso-world-slum` を指定する。
- 同梱スキルは [resoloop.md の「同梱スキル」](resoloop.md#同梱スキル)の手順に従い、使う CLI と同じ版をワークスペースから読み込む。Spec・Plan はワークスペースの `docs_draft/superpowers/` に置く。

## リポジトリ内の `AGENTS.md` との食い違い

ワークスペースから作業するときはワークスペースの規則に従う。`main` に直接 push せず、PR で取り込む。このワークスペースには `/workspaces/reso-world` が無いので、`.resoloop.json` の `blenderExecutable` を含め、そのパスを前提にした設定や手順は使わない。リポジトリ内の `AGENTS.md` は書き換えない。

## 実機（Resonite）に触る作業

Git で追跡していない資産・宣言・state（`content/`・`.resoloop/` など）は、元の環境からこのワークスペースへまだ移していない。元の state は `.resoloop/slum02/state/slum02.json` にあり、ワークスペースの `.agents/scripts/studio_worktree.py` が前提とする `.resoloop/state/<所有キー>.json` とは置き場所が異なる。

資産などの移行と、state の置き場所の違いへの対応は別の Issue で扱う。それまでは studio worktree を作らず、`studio_worktree.py` の `create`・`bind-state`・`run` や `resoloop diff`・`apply` を実行しない。

## 検証・公開

`repository-ownership` の関数を定義したうえで、作業 worktree の root で実行する。`set -e` のシェルに登録値を直接貼り付けると、終了コード 5 を読み替える登録では読み替えの前に止まる。登録値は次の形で `bash -c` に渡す。

```bash
assert_working_root reso-world-slum &&
  VERIFY=$(workspace_cli show reso-world-slum | jq -er .verify) &&
  bash -c "$VERIFY" </dev/null
```

`projects.toml` の `verify` の値:

```text
uv run --locked pytest --deselect tests/slum02/test_scaffold.py::test_project_root_is_slum02
```

- 除外する 1 件は checkout のディレクトリ名が `slum02` であることを前提にしている。`projects/reso-world-slum` や `.claude/worktrees/` 配下の通常の作業 worktree は名前が異なるため、このテストは失敗する。テスト自体の修正は `usaturn/reso-world-slum` 側の Issue で扱う。
- 残りのテストを実行する。テストが 0 件になった場合の終了コード 5 は成功としない。所要時間は約 2 分。オフラインの検証であり、実機での動作は保証しない。
- GitHub Actions は無効で `ci_required = false`。ローカルで検証する。`release = false` のため `version-export` の対象外。

### 公開前の秘密検査

[resoloop.md の「公開前の秘密検査」](resoloop.md#公開前の秘密検査)に従う。取り込み先の base に `.gitleaks.toml` があれば、作業 worktree の root で `scan_before_push reso-world-slum origin main` を使う。

base に `.gitleaks.toml` が無い場合は、作業ツリーに `.gitleaks.toml`・`.gitleaksignore`（リンクを含む）が無いことを確認してから、承認済みの版の Gitleaks の既定の設定で検査する。作業ツリーにこれらのファイルがあれば停止する。base の設定を読めなかっただけの場合は「無い」と扱わない。

```bash
# VERIFIED_SHA は正式検証に通った完全な commit SHA。
assert_working_root reso-world-slum &&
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
