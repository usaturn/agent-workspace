# {{name}}

TRPG の書籍の校正データと検索用データを置く非公開リポジトリです。種類: `{{kind}}`

開発は [usaturn/agent-workspace](https://github.com/usaturn/agent-workspace) の登録プロジェクトとして行います。

| 場所 | 内容 |
|---|---|
| `books.toml` | 書籍の一覧（版・刷、渡された画像の枚数、渡されていない頁） |
| `game.toml` | システム名と取り込みの方針（`[policy]`） |
| `books/<書籍の id>/` | 校正データ |

## Git に入れるもの・入れないもの

- 入れる: 上の 2 つの TOML、`books/` の配下の JSONL・Parquet・`manifest.json`、コードと文書（`ocr` という名前のディレクトリに置いたものなどを除く。`AGENTS.md` を参照）
- 入れない: 書籍の画像と PDF、OCR の結果、DB、モデル

入れないものは `.gitignore` に定義しています。強制的に追跡させると検証が失敗します。`books/` の外では、一覧に無い形式は除外されず、検証でも見つかりません。

## 検証

検証入口: `{{verify}}`

git と [uv](https://docs.astral.sh/uv/) だけで動きます。
