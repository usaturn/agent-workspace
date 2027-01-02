# 種類 trpg-rag

`repo-create` の `--kind trpg-rag`。TRPG の書籍の校正データと検索用データを置く、非公開のリポジトリを作る。入力と出力の形式はこの文書に書き、検査は `template/scripts/check_metadata.py` が行う。

- 公開範囲は `private` だけを受け付ける。後処理が `state.json` の `inputs.visibility` を確かめ、違えば止まる。
- 後処理（`template/.repo-create-trpg-rag.py.in`）は、入力を検査して `books.toml` と `game.toml` を書き、初回 commit の前に自分を消す。
- ワークスペースは公開リポジトリなので、この profile・Issue・PR に実在の書名、書籍の内容、画像の場所を書かない。

## 入力

`repo-create` を実行する前に、`--work-dir` の直下に `trpg-rag.json`（UTF-8 の JSON）を置く。

```json
{
  "version": 1,
  "system": "架空の遊戯",
  "books": [
    {
      "id": "ALPHA",
      "title": "架空の基本ルール",
      "edition": "第2版",
      "printing": null,
      "images": 120,
      "missing_pages": ["1-8", "57"],
      "missing_pages_basis": "file_names"
    }
  ]
}
```

すべてのキーが必須で、表に無いキーは受け付けない。書籍は 1 冊以上書く。

| キー | 値 |
|---|---|
| `version` | `1` |
| `system` | システム名。空白だけでない 1 行の文字列 |
| `id` | 英数字・ハイフン・アンダースコア。一覧の中で一意。校正データの置き場所 `books/<id>/` の名前にもなる |
| `title` | 書名。空白だけでない 1 行の文字列 |
| `edition`・`printing` | 版と刷。分からなければ `null`（`books.toml` には「未確認」と書く） |
| `images` | 渡された画像の枚数。1 以上の整数 |
| `missing_pages` | 渡されていない頁。`"57"`（1 頁）か `"1-8"`（範囲）の文字列の配列。無いか分からなければ空の配列 |
| `missing_pages_basis` | `printed`（紙面の頁番号で確かめた）、`file_names`（ファイル名の番号から推定した）、`unknown`（分からない） |

## 出力

リポジトリの root に次の 2 ファイルを書く。

```toml
# books.toml
version = 1

[[books]]
id = "ALPHA"
title = "架空の基本ルール"
edition = "第2版"
printing = "未確認"
images = 120
missing_pages = ["1-8", "57"]
missing_pages_basis = "file_names"
```

```toml
# game.toml
version = 1
name = "架空の遊戯"

[policy]
full_text = false     # 本文の全文を収録しない（要約と構造化データだけを収録する）
separate_gm = false   # GM 向けの情報を区別しない
external_ocr = false  # 画像を外部の OCR サービスに送らない
```

`game.toml` には、共通ツールが新しい表を足せる。上のキーの意味は変えない。

## 止まったとき

入力や公開範囲の誤りでは、`repo-create` が GitHub に何も作らずに `stage: "generate"` で止まる。helper は後処理の標準エラーを表示しないので、理由は作業領域の `trpg-rag-error.txt` で読む。

- 入力の誤り: `trpg-rag.json` を直して同じ `--work-dir` で実行し直すと、`trpg-rag-error.txt` は消えて生成からやり直す。
- `public` で実行した: その作業領域は `private` では使えない（helper が終了コード 2 で拒否する）。[SKILL.md](../../SKILL.md) の「用意している種類」にある `trpg-rag` の手順に従い、新しい作業領域でやり直す。
