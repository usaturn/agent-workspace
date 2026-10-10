# MaatLog（usaturn/maatlog）の規則

`projects.toml` の `[projects.maatlog]` に登録したリポジトリの規則。作業の前に `repository-ownership` が読ませる。

## 概要

MaatLog は Python 製ドキュメント生成ツール Sphinx のブログ拡張。

## 互換性の方針

- Theme API は開発安定まで後方互換を保証しない。既知の利用者がいない前提で破壊的変更を許容する

## 検証プロファイル

- 公開リポジトリの作業対象 checkout（登録された clone `projects/maatlog` から作った worktree、または単独 clone）の root で `./scripts/ci/verify.sh <profile>` を実行する。以下のパスと収集対象はすべて公開側 root からの相対パスとする
- 差分全体に次の基準を適用し、該当する最も重いプロファイルを選ぶ。優先順位は `full`、`quick`、`static` の順とする
- `full` — `pyproject.toml`、`uv.lock`、`package.json`、`package-lock.json`、`MANIFEST*`、`scripts/ci/verify.sh`、`src/maatlog/themes/`、`tests/acceptance/`、frontend ツールのルート設定(`.nvmrc`、`.prettierignore`、`eslint.config.mjs`、`prettier.config.mjs`、`stylelint.config.mjs`、`tsconfig.json`)の変更、またはリリース前の `version-export`
- `quick` — `full` と `static` のいずれにも該当しない変更。Python ロジック、`browser` マーカーのないテストの変更を含む
- `static` — 型注釈、docstring、コメント、フォーマット、文書だけの変更。pytest は実行しない
- `quick` は `browser` マーカー付きのテスト（アクセシビリティを含むブラウザ受け入れテスト）を実行しない。Python の静的検査（ruff / pyright。npm 系は `full` / `static` だけ）のあと、`-n auto --dist loadgroup -m 'not browser'` の1回の並列実行で検査する。distribution テストもこの実行に含まれ、`xdist_group` で単一 worker に固定される
- `full` は静的検査、非browser・非distribution、browser・非distribution、配布物のbuildとdistributionの順に実行する。browserは `--dist loadscope`、既定2 workers。`VERIFY_BROWSER_WORKERS` で1〜4を指定できる
- 収集対象や件数の確認には、同じ公開側 root で次を使う。各実行区分は `-m 'not browser and not distribution'`、`-m 'browser and not distribution'`、`-m distribution` を付けて確認できる。件数は固定しない

```bash
uv sync --locked --all-groups
uv run --no-sync pytest tests --collect-only -q
```

## 静的 lint の自動修正の補足

- F401 は、Sphinx の `setup()` やプラグイン登録などの副作用 import を消していないと確認できた場合だけ autofix する

## テーマ開発

テーマ開発はアプリケーション側の作業であり、登録された clone（`projects/maatlog`）から作った worktree で行う。

- HTML/CSS の設計には `frontend-design`、実ブラウザ検証には `webapp-testing` と Python Playwright、品質監査には `web-quality-skills` を使う
- `example-skills`、`web-quality-skills`、`ripgrep`、Playwright chromium は Dev Container に導入済みのため再導入しない。詳細は `.devcontainer/install_beforehand.bash` と `.devcontainer/README.md` を参照する
- MaatLog テーマは `tests/acceptance/project` を `uv run sphinx-autobuild tests/acceptance/project tests/acceptance/project/_build/html` で配信して検証する。リファレンスドキュメント用の `docs/Makefile` の `serve` は使わない

## rst-writer の profile

`maatlog`
