# Agent Workspace

このリポジトリ (`usaturn/agent-workspace`) は Dev Container、開発環境、エージェント設定を管理します。開発するリポジトリ（MaatLog アプリ本体の [`usaturn/maatlog`](https://github.com/usaturn/maatlog) など）は `projects.toml` に登録し、`projects/<name>` に通常の clone として置きます（`projects/` は git に無視されます）。

プロジェクトの Issue、worktree、変更、検証、PR はそのリポジトリで行ってください。このリポジトリの変更は開発環境とエージェント設定に限定します。

XRift のワールド・アイテムも、それぞれ独立したリポジトリとして `projects.toml` に登録します（例: `hand-deck-world01`・`hand-deck-kit01`）。XRift CLI と公式スキルの導入、ポート、ホストでの確認と運用は [`.devcontainer/README.md` の XRift の節](.devcontainer/README.md#xrift-cli-と認証ディレクトリのマウント1203)を参照してください。

Dev Container の作成時に、一覧のプロジェクトの clone と準備（`setup`）が行われます。手で行う場合は次を実行します。

```sh
uv run --project tools/devenv --locked python -m tools.workspace prepare
./scripts/ci/verify-devenv.sh
```

旧 `maatlog-poc` / `/workspaces/maatlog` からの切替は、[名前と状態の移行手順](.devcontainer/README.md#ワークスペースの名前と状態の移行630)を参照してください。GitHub のリネーム、フォルダ移動、状態移行の実行、旧リポジトリのアーカイブは利用者が行います。

このリポジトリの検証入口は `verify-devenv.sh` です。プロジェクトの検証は、そのリポジトリの clean checkout で `projects.toml` の `verify`（MaatLog は `./scripts/ci/verify.sh full` など）を実行します。
