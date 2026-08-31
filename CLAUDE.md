# CLAUDE.md

## リポジトリの概要

Python のドキュメント生成ツール Sphinx のブログ拡張 MaatLog

## 基本


## 基本ルール

- ユーザの指示が曖昧な場合は AskUserQuestion ツールを積極的に使う
- 実装速度よりコード品質、保守性、テスト容易性を優先する
- 計画や設計が必要な変更では、十分に検討してから実装に入る
- `docs_draft/` 配下はドラフトドキュメントである為、指定があった時以外は勝手に読み込んではいけない
- エージェントは自動でデプロイ／プロビジョニングせず、必ず人間が実行する
- 指示された時以外に勝手に git commit しない
- スキル: superpowers で作成する Spec ファイル, Plan ファイルは `$MAIN_ROOT/docs_draft/superpowers` 配下に配置する。`docs_draft/` は `.gitignore` 対象のため、これらは履歴に残らない(= **コミットしない**)。superpowers 標準の保存先 `docs/superpowers/` は使用しない。形式は Markdown (`.md`) とする
- スキル: superpowers:executing-plans, superpowers:subagent-driven-development でリポジトリを更新する際は、worktree で作業し commit を許可する
- ローカルに `main` ブランチを作成しない
- 正とするブランチは常に `origin/main`
- `origin/main` を更新する変更は、`origin/main` から worktree を作成して feature ブランチ上で作業し、PR で取り込む。`main` 上では commit しない
- 「解説せよ」「ドキュメントを作成せよ」などと指示を受け、ドキュメントを作成する場合は必ず `source/` 配下ではなく、 `docs_draft/` 配下に restructuredtext 形式で作成する
- リポジトリ内の python ツールは全て uv で実行する
- 親リポジトリで full verification を実行する前に `git submodule update --init public` を実行する
- Gitleaks は `.devcontainer/install_beforehand.bash` と同じ approved pin を使う。Dev Container では事前導入済み
- 検証入口は `./scripts/ci/verify.sh full` とする
- MaatLog の開発が安定するまで、Theme API の更新は下位互換しない破壊的変更とする。パッケージは公開済みだが既知の利用者がいないため、Theme API を破壊しても困る利用者はいない前提で進める
- 以下の Python 拡張とビルドバックエンドを使用する
    - pydantic
    - pytest
    - Pyright
    - uv build

## フロントエンド品質（テーマ開発）

テーマの HTML/CSS を扱う際は、以下のスキル／ツールを組み合わせて品質を担保する。

- デザイン設計: `frontend-design` スキル（example-skills 内）— ビジュアル設計の指針。テーマの見た目を新規作成／改修する際は設計意図を先に決める
- 実ブラウザ検証: `webapp-testing` スキル（example-skills 内）＋ Python Playwright — 生成サイトを実ブラウザでレンダリングしてレイアウト・動作を確認する
- 品質監査: `web-quality-skills` プラグイン — Lighthouse / Core Web Vitals / WCAG / SEO を監査する

環境整備 (dev 依存に `playwright` 導入済み。プラグインは `.claude/settings.json` で marketplace 登録（`extraKnownMarketplaces`）と `enabledPlugins` への列挙済み):

- Dev Container (`postCreateCommand: .devcontainer/install_beforehand.bash`) が以下を自動実行する。リビルド時に手動実行は不要

  1. `claude plugin install example-skills@anthropic-agent-skills`
  2. `claude plugin install web-quality-skills@addy-web-quality-skills`
  3. `claude plugin marketplace add dashed/claude-marketplace` + `claude plugin install ripgrep@alberto-marketplace`
  4. `uv run playwright install --with-deps chromium`

- Dev Container を使わないローカル環境のみ、上記を手動で順に実行する。
  `--with-deps` は sudo を使うため、エージェントではなく人間が実行する。
  OS 依存を省くと `libglib-2.0.so.0` が見つからず起動に失敗する（Dev Container では `libglib2.0-0t64` を apt で導入済み）
- ローカルで生成サイトを配信して検証する際は、dev 依存の `sphinx-autobuild` を使って確認する。
  テーマ検証の配信対象は `tests/acceptance/project`（`html_theme = "maatlog-default"` 有効）であり、例えば `uv run sphinx-autobuild tests/acceptance/project tests/acceptance/project/_build/html` で配信する。
  `docs/Makefile` の `serve` はリファレンスドキュメント（`html_theme = "alabaster"`）用であり、MaatLog テーマの検証には使わない
- プラグイン設定の反映には Claude Code の再起動が必要

## 環境

- Windows11 上の WSL2(Gentoo Linux) で Docker を起動し、Dev Containers(Ubuntu 26.04 LTS) のコンテナ内で動かしている

## 使用ツール

<!-- context7 -->
Use the `ctx7` CLI to fetch current documentation whenever the user asks about a library, framework, SDK, API, CLI tool, or cloud service -- even well-known ones like React, Next.js, Prisma, Express, Tailwind, Django, or Spring Boot. This includes API syntax, configuration, version migration, library-specific debugging, setup instructions, and CLI tool usage. Use even when you think you know the answer -- your training data may not reflect recent changes. Prefer this over web search for library docs.

Do not use for: refactoring, writing scripts from scratch, debugging business logic, code review, or general programming concepts.

## Steps

1. Resolve library: `npx ctx7@latest library <name> "<user's question>"` — use the official library name with proper punctuation (e.g., "Next.js" not "nextjs", "Customer.io" not "customerio", "Three.js" not "threejs")
2. Pick the best match (ID format: `/org/project`) by: exact name match, description relevance, code snippet count, source reputation (High/Medium preferred), and benchmark score (higher is better). If results don't look right, try alternate names or queries (e.g., "next.js" not "nextjs", or rephrase the question)
3. Fetch docs: `npx ctx7@latest docs <libraryId> "<user's question>"`
4. Answer using the fetched documentation

You MUST call `library` first to get a valid ID unless the user provides one directly in `/org/project` format. Use the user's full question as the query -- specific and detailed queries return better results than vague single words. Do not run more than 3 commands per question. Do not include sensitive information (API keys, passwords, credentials) in queries.

For version-specific docs, use `/org/project/version` from the `library` output (e.g., `/vercel/next.js/v14.3.0`).

If a command fails with a quota error, inform the user and suggest `npx ctx7@latest login` or setting `CONTEXT7_API_KEY` env var for higher limits. Do not silently fall back to training data.
<!-- context7 -->
