# resonite-acceptance-world（usaturn/reso-world-kisarazu-megastage）の規則

- リポジトリ: [usaturn/reso-world-kisarazu-megastage](https://github.com/usaturn/reso-world-kisarazu-megastage)。種類: `world`、公開範囲: `public`、登録名: `resonite-acceptance-world`。登録名はリポジトリ名の変更前の名前を残している（`.claude/worktrees/studio-resonite-acceptance-world` のパスを保つため）。
- `auto_prepare = false`。必要ならワークスペースの main worktree で `uv run --project tools/devenv --locked python -m tools.workspace prepare resonite-acceptance-world` を実行して clone する。`projects/resonite-acceptance-world` は編集しない。Issue・PR の対象は `--repo usaturn/reso-world-kisarazu-megastage` で明示する。非公開リポジトリの fetch・push に HTTPS を使う場合は `gh auth setup-git` で credential helper を設定する。

## 準備と作業場所

制作と制作資産・state を扱う作業は、このリポジトリ専用の常設 studio worktree `.claude/worktrees/studio-resonite-acceptance-world` で行う。未作成ならワークスペースの root で次を実行する。すでにある場合は作り直さない。

```bash
uv run --project tools/devenv --locked python .agents/scripts/studio_worktree.py create resonite-acceptance-world --branch studio/<作業名>
```

制作の詳細とファイル配置は、生成リポジトリの `docs/production.md` と `docs/studio.md` を参照する。初回の所有キーだけ `studio_worktree.py bind-state --initial` で結び付ける。対象のセッションと親を確かめ、diff・apply は studio に対して `studio_worktree.py run` でだけ行う。同梱スキルが示す直接の diff・apply は実行しない。既存の state を手で変更・複製せず、復旧方法とロックの扱いはワークスペースの `AGENTS.md` に従う。

同梱スキルは `.agents/projects/resoloop.md` の「同梱スキル」の手順で、選んだ CLI と同じ版をワークスペースから読み込む。Spec・Plan はワークスペースの `docs_draft/superpowers/` に置き、作品のリポジトリでは追跡しない。

資産・state を使わない文書・設定の変更だけなら、登録先 clone の最新の `origin/main` から別の feature worktree を作る。編集・検証・commit の前に、対象 worktree の root で `repository-ownership` の `assert_working_root resonite-acceptance-world` を実行する。

## 検証・公開

- 作業 worktree の root で `./scripts/verify.sh </dev/null` を実行する。既定のオフライン検証は実機の操作や保存後の再利用を保証しない。
- GitHub Actions は無効で `ci_required = false`。ローカルで検証する。`release = false`。`true` の場合だけ `version-export` の対象。
- push 前の秘密検査は `repository-ownership` に従う。取り込み先に `.gitleaks.toml` があれば `scan_before_push resonite-acceptance-world` に対象の remote・branch を渡す。無ければ `scan_base_sha` で取り込み先を取得し、検証済みの HEAD までを `scan_commit_range` の既定の設定で検査する。検査で拒否された場合は push しない。

## Issue の対象領域（area: ラベル）

| ラベル | 色 | 説明 |
| --- | --- | --- |
| `area: code` | `1d76db` | 制作ソース・設定 |
| `area: docs` | `1d76db` | README などの文書 |
| `area: test-ci` | `1d76db` | テスト・検証 |
