# 開発の手順（Python）

- Python は 3.14 以上。依存の管理・実行・ビルドは uv を使う。依存を変えたら `uv lock` で `uv.lock` を更新し、一緒に commit する。
- 検証入口は `./scripts/verify.sh`。共通の検査の後に、`uv sync --locked`、`ruff check`、`ruff format --check`、`pyright`（strict）、`pytest`、`uv build` を実行する。

## 名前の対応

| 対象 | 名前 |
|---|---|
| リポジトリ名 | `{{name}}` |
| 配布名（`pyproject.toml` の `name`） | `@DIST@` |
| import 名（`src/` の下のパッケージ） | `@MODULE@` |

配布名はリポジトリ名の末尾の `.`・`_`・`-` を除いたもの、import 名は配布名を小文字にして `-`・`.` を `_` に変えたものです。先頭が数字なら `tool_` を前に、Python の予約語か標準ライブラリのモジュール名なら `_tool` を後ろに付けます。
