# reso-world-sensoji（usaturn/reso-world-sensoji）の規則

- リポジトリ: [usaturn/reso-world-sensoji](https://github.com/usaturn/reso-world-sensoji)。種類: `world`、公開範囲: `public`、登録名: `reso-world-sensoji`。リポジトリ内の `AGENTS.md` にある「非公開」という記述は古い。
- `repo-create` で作ったものではなく、create-reso-world から切り出した既存のリポジトリ。`LICENSE` は無い。
- 所有キーは `asakusa01`、所有ルートスロットは `Asakusa01_Asakusa`（root slot key は `root`）。

## 準備と作業場所

- `auto_prepare = false`。必要になったらワークスペースの main worktree の root で `uv run --project tools/devenv --locked python -m tools.workspace prepare reso-world-sensoji` を実行する。clone のサイズは約 1 GB。登録された clone（`projects/reso-world-sensoji`）は編集しない。
- 変更する場合は、clone の最新の `origin/main` からワークスペースの `.claude/worktrees/` に作業 worktree を作る。編集・検証・commit の前に、作業 worktree の root で `repository-ownership` の `assert_working_root reso-world-sensoji` を実行する。
- Issue・PR の操作には毎回 `--repo usaturn/reso-world-sensoji` を指定する。
- 同梱スキルは [resoloop.md の「同梱スキル」](resoloop.md#同梱スキル)の手順に従い、使う CLI と同じ版をワークスペースから読み込む。Spec・Plan はワークスペースの `docs_draft/superpowers/` に置く。

## リポジトリ内の `AGENTS.md` との食い違い

ワークスペースから作業するときはワークスペースの規則に従う。`main` に直接 push せず、PR で取り込む。このワークスペースには `/workspaces/reso-world` が無いので、`.resoloop.json` の `blenderExecutable` を含め、そのパスを前提にした設定や手順は使わない。リポジトリ内の `AGENTS.md` は書き換えない。

`si/<ID>` branch、兄弟ディレクトリの `worlds/asakusa01-<ID>/` に作る worktree、create-reso-world の Issue #69 の更新、旧履歴のバンドル（`/workspaces/reso-world/worlds/asakusa01-history-407ff5d.bundle`）を使う手順には従わない。一方、state を消さないため、このワークスペースでも `git clean` は使わない。

## 実機（Resonite）に触る作業

Git で追跡していない資産・宣言・state（`content/`・`.resoloop/` など）は、元の環境からこのワークスペースへまだ移していない。元の state は `.resoloop/asakusa01/state/asakusa01.json` にあり、ワークスペースの `.agents/scripts/studio_worktree.py` が前提とする `.resoloop/state/<所有キー>.json` とは置き場所が異なる。

資産などの移行と、state の置き場所の違いへの対応は別の Issue で扱う。それまでは studio worktree を作らず、`studio_worktree.py` の `create`・`bind-state`・`run` や `resoloop diff`・`apply` を実行しない。

## 検証・公開

ワークスペースの [AGENTS.md「PR の検証」](../../AGENTS.md#pr-の検証) に従う。

1. push 前に作業 worktree の root で `assert_working_root reso-world-sensoji` を実行し、対象の branch にいて作業ツリーが clean であることを確認する。`git rev-parse HEAD` が返す完全な SHA を `VERIFIED_SHA` に控え、下記の秘密検査を通った同じ SHA を push する。push 前にローカルで pytest を実行する必要はない。
2. PR の公開後は、最新 HEAD が push した SHA と一致し、GitHub Actions の必須チェック `verify` が成功したことを確認する。チェックがまだ表示されない場合や実行中の場合は待ち、失敗した場合はジョブログを調べる。追加の push をしたら、新しい HEAD で確認し直す。

CI を手元で再現するときは、作業 worktree の root で `uv run --locked pytest` を実行する。`uv.lock` に従って依存パッケージを用意し、全テストを実行する。所要時間は約 4 分。実機の起動は不要。

`release = false` のため `version-export` の対象外。

### 公開前の秘密検査

[resoloop.md の「公開前の秘密検査」](resoloop.md#公開前の秘密検査)に従う。取り込み先の base に `.gitleaks.toml` があれば、作業 worktree の root で `scan_before_push reso-world-sensoji origin main` を使う。

base に `.gitleaks.toml` が無い場合は、作業ツリーに `.gitleaks.toml`・`.gitleaksignore`（リンクを含む）が無いことを確認してから、承認済みの版の Gitleaks の既定の設定で検査する。作業ツリーにこれらのファイルがあれば停止する。base の設定を読めなかっただけの場合は「無い」と扱わない。

```bash
# VERIFIED_SHA は対象と branch を照合した clean HEAD の完全な SHA。
assert_working_root reso-world-sensoji &&
  [[ -n "${VERIFIED_SHA:-}" && ! -e .gitleaksignore && ! -L .gitleaksignore &&
     ! -e .gitleaks.toml && ! -L .gitleaks.toml ]] &&
  BASE_SHA=$(scan_base_sha origin main) &&
  BASE_CONFIG=$(git ls-tree --full-tree --name-only "$BASE_SHA" -- .gitleaks.toml) &&
  [[ -z "$BASE_CONFIG" ]] &&
  SCANNED_SHA=$(git rev-parse --verify HEAD) &&
  [[ "$SCANNED_SHA" == "$VERIFIED_SHA" ]] &&
  scan_commit_range "$BASE_SHA" "$SCANNED_SHA"
```

秘密検査に通り、検査した SHA と控えた `VERIFIED_SHA` が一致する場合だけ、その SHA を指定して feature branch に push する。

## Issue の対象領域（area: ラベル）

| ラベル | 色 | 説明 |
| --- | --- | --- |
| `area: code` | `1d76db` | 制作ソース・設定 |
| `area: docs` | `1d76db` | README などの文書 |
| `area: test-ci` | `1d76db` | テスト・検証 |
