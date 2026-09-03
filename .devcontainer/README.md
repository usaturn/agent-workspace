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

## エージェント向けツールの導入

`install_beforehand.bash` は Claude Code のプラグインと Playwright chromium を
導入する。Dev Container を使う限り手動実行は不要で、リビルド時も自動で再実行される。

Dev Container を使わないローカル環境のみ、以下を手動で順に実行する。

1. `claude plugin marketplace add dashed/claude-marketplace`
2. `claude plugin install example-skills@anthropic-agent-skills`
3. `claude plugin install web-quality-skills@addy-web-quality-skills`
4. `claude plugin install ripgrep@alberto-marketplace`
5. `uv run playwright install --with-deps chromium`
6. `mkdir -p ~/.pi/agent && cp .devcontainer/pi-models.json ~/.pi/agent/models.json`
7. `mkdir -p ~/.local/bin && install -m 0755 .devcontainer/pigo ~/.local/bin/pigo`

`--with-deps` は sudo を使うため、エージェントではなく人間が実行する。
OS 依存を省くと `libglib-2.0.so.0` が見つからず起動に失敗する
（Dev Container では `libglib2.0-0t64` を apt で導入済み）。

プラグインの有効化は `.claude/settings.json` の `extraKnownMarketplaces` と
`enabledPlugins` で行う。設定の反映には Claude Code の再起動が必要である。

## pi のモデル定義と pigo

`~/.pi` は `devcontainer.json` で bind mount している。認証情報
（`~/.pi/agent/auth.json`）と拡張の状態がホスト側に残るため、リビルドしても
pi の再認証は不要である。

`install_beforehand.bash` は次の 2 つを配置する。挙動が異なるのは、片方が
bind mount の内側で、もう片方が外側にあるためである。

- `.devcontainer/pi-models.json` → `~/.pi/agent/models.json`。
  bind mount 側を正とし、ファイルが**無い場合のみ**配置する。毎回上書きすると、
  ホスト側で加えたモデル定義の変更がリビルドで失われる。逆に、定義を恒久化する
  ときは `~/.pi/agent/models.json` の内容を `.devcontainer/pi-models.json` へ
  反映してコミットする
- `.devcontainer/pigo` → `~/.local/bin/pigo`。`~/.local/bin` は bind mount の
  対象外でリビルドのたびに失われるため、毎回上書きで配置する

`pigo` は pi を `opencode-go` プロバイダの `muse-spark-1.3-contributor` で
起動するラッパーである。このモデルは pi の組み込みカタログ
（`~/.pi/agent/models-store.json`）に無いため `pi-models.json` で定義する。
定義には `baseUrl`（`https://opencode.ai/zen/go/v1`）が必須で、省略すると
リクエストが opencode-go のエンドポイントに解決されず 404 になる。
また `reasoning.effort` に `max` は指定できない（`none` / `minimal` / `low` /
`medium` / `high` / `xhigh` のみ）ため、`thinkingLevelMap` で `max` を `xhigh` に
対応付けている。
