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
