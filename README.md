# MaatLog development workspace

このリポジトリ (`usaturn/maatlog-poc`) は Dev Container、開発環境、エージェント設定を管理します。MaatLog アプリ本体は `public/` submodule の [`usaturn/maatlog`](https://github.com/usaturn/maatlog) で管理します。

アプリの Issue、worktree、変更、検証、PR は公開リポジトリで行ってください。親リポジトリの変更は開発環境とエージェント設定に限定します。

```sh
git submodule update --init public
./scripts/ci/verify-devenv.sh
```

親の検証入口は `verify-devenv.sh` です。アプリの検証は公開リポジトリの clean checkout で `./scripts/ci/verify.sh full` を実行します。

`public` の gitlink は検証済み公開 main への明示的な checkpoint で更新します。通常のアプリ変更ごとには自動で stage しません。
