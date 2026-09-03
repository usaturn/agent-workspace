# 個人開発環境

このディレクトリとルートのエージェント設定は、private な親リポジトリで
実ファイルとして管理する。環境構築に旧 `devenv` サブモジュールや
`setup.sh` は使用しない。

公開用リポジトリは `public/` サブモジュールに置く。日常開発は親で行い、
`public/` の通常チェックアウトを開発作業ツリーにしない。同期操作は
`uv run python -m tools.public_sync status|import|export|ack` を使う。

`postCreateCommand` は `/bin/bash .devcontainer/install_beforehand.bash` である。
`.devcontainer/` を変更した場合は Dev Containers: Rebuild Container を実行する。
Herdr の復元手順は `.devcontainer/docs/herdr-session-cwd-restore.md` を参照する。

## Herdr Agents サイドバー（Issue #114）

同梱の `.devcontainer/herdr.toml` は Agents を 2 行表示し、`herdr-agent-task` が投稿する
`$task` トークンと `state_text` 用 state-label を描画する。

```bash
herdr-agent-task set "Implement page transition" --state working
herdr-agent-task set "Review Issue #67" --state reviewing
herdr-agent-task clear
```

`install_beforehand.bash` は `~/bin/herdr-agent-task` を配置する。
既に `~/.config/herdr/config.toml` がある環境では初回コピーは走らないため、次を手動でマージする。

1. リポジトリの `.devcontainer/herdr.toml` から `[ui] status_indicators` と
   `[ui.sidebar.agents]`（および `[ui.sidebar.spaces] row_gap`）を既存 config へコピーする
2. `herdr config check` で `config: ok` を確認する
3. `herdr server reload-config` で反映する
4. 必要なら `cp .devcontainer/herdr-agent-task.bash ~/bin/herdr-agent-task && chmod +x ~/bin/herdr-agent-task`

Spaces / Agents パネルの縦方向フレックス配分そのものは Herdr 本体の責務であり、
本リポジトリの設定では制御できない。

## エージェント向けツールの導入

`install_beforehand.bash` は Claude Code のプラグインと Playwright chromium を
導入する。Dev Container を使う限り手動実行は不要で、リビルド時も自動で再実行される。

Dev Container を使わないローカル環境のみ、以下を手動で順に実行する。

1. `claude plugin marketplace add dashed/claude-marketplace`
2. `claude plugin install example-skills@anthropic-agent-skills`
3. `claude plugin install web-quality-skills@addy-web-quality-skills`
4. `claude plugin install ripgrep@alberto-marketplace`
5. `uv run playwright install --with-deps chromium`

`--with-deps` は sudo を使うため、エージェントではなく人間が実行する。
OS 依存を省くと `libglib-2.0.so.0` が見つからず起動に失敗する
（Dev Container では `libglib2.0-0t64` を apt で導入済み）。

プラグインの有効化は `.claude/settings.json` の `extraKnownMarketplaces` と
`enabledPlugins` で行う。設定の反映には Claude Code の再起動が必要である。
