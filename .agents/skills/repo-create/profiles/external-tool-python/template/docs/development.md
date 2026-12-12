# 開発の手順（Python）

- Python は 3.14 以上。依存の管理・実行・ビルドは uv を使う。依存を変えたら `uv lock` で `uv.lock` を更新し、一緒に commit する。
- 検証入口は `./scripts/verify.sh`。共通の検査の後に、`uv sync --locked`、`ruff check`、`ruff format --check`、`ty check`（警告もエラーにする）、`pytest`、`uv build` を実行する。

## 名前の対応

| 対象 | 名前 |
|---|---|
| リポジトリ名 | `{{name}}` |
| 配布名（`pyproject.toml` の `name`） | `@DIST@` |
| import 名（`src/` の下のパッケージ） | `@MODULE@` |

配布名と import 名は、どちらもリポジトリ名の末尾の `.`・`_`・`-` を除いた名前から作ります。

- 配布名は、小文字にして連続する `-`・`_`・`.` を 1 つの `-` に置き換えた名前で比較します。`uv.lock` にある依存の配布名と重なる間は `-tool` を末尾に付けます。
- import 名は、小文字にして `-`・`.` を `_` に変え、先頭が数字なら `tool_` を付けます。Python の予約語・ソフトキーワード、起動時に読み込まれる `sitecustomize`・`usercustomize`、雛形の最上位のディレクトリ（`tests` など）、または検証用の Python 環境ですでに見つかるモジュール名と重なる間は `_tool` を末尾に付けます。
