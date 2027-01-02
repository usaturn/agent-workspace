# 台帳・差し替え依頼・記録の形式

`scripts/books.py` が書く。共通ツールと取り込み用スキルは、この文書の形式を前提に読む。

## 置き場所

親の main worktree（`uv run --no-project python .agents/scripts/agent_tmp.py root` の出力）の `tmp/trpg-rag/` に置く。Git で無視される。

```text
tmp/trpg-rag/
  <登録名>/
    replacements.jsonl       差し替え依頼の一覧
    <書籍ID>/pages.jsonl     台帳（1 行に 1 画像）
  .setup/<指定の識別子>/      rag-repo-create の再開の記録
    request.json             画像ディレクトリ、システム名、リポジトリ名、repo-create の作業領域
    survey.json              画像を調べた結果
    books.json               画像を見た記録
```

識別子は、画像ディレクトリの実パスとシステム名から決まる。探すときは `books.py start` を同じ指定で実行する。

- どちらの JSONL も UTF-8 で、1 行に 1 つの object を書く。UTF-8 で表せないファイル名は `\udcXX` のエスケープで書く。Python の `json.loads` と `os.fsencode` で元のパスに戻る。
- 読む側は、知らないフィールドを残す。書く側は、行を消さず、同じディレクトリの一時ファイルから置き換える。
- 台帳の記録（`state`・`kind`・`printed_pages` など）は作り直せない。消してよい条件は AGENTS.md の「コミットしないファイルの置き場所」にある。

## 台帳 `pages.jsonl`

| フィールド | 内容 |
|---|---|
| `version` | `1` |
| `book` | 書籍 ID。`books.toml` の `id` と同じ |
| `image` | 冊内で一意な画像 ID（`img-0001`）。頁番号ではない。一度付けたら変えない |
| `path` | 原画像の絶対パス |
| `sha256` | ファイルの SHA-256 |
| `width`・`height` | 画素数。複数頁の TIFF は先頭の頁の値。開けなければ `null` |
| `frames` | 画像の中の頁数。TIFF のほかは `1`。開けなければ `null` |
| `file_number` | ファイル名から読んだ番号。無ければ `null` |
| `printed_pages` | 紙面の頁番号の配列。印字のとおりの文字列で、全角は半角にする（`["12"]`・`["iv"]`・`["12", "13"]`）。未確認は `null`、印字が無ければ空の配列 |
| `kind` | 頁の種類。未分類は `null` |
| `state` | `new` → `transcribed` → `compared` → `structured` → `checked` |

`books.py ledger` は、`path` が台帳に無い画像だけを末尾に足す。既にある行は変えない。同じ `path` で中身が変わった画像と、無くなった画像は、結果の `changed`・`removed` で知らせるだけにする。

## 差し替え依頼 `replacements.jsonl`

| フィールド | 内容 |
|---|---|
| `version`・`book`・`image` | 台帳と同じ |
| `printed_page` | 紙面の頁番号（文字列）。分からなければ `null` |
| `level` | `unreadable`（全部読めない）・`partial`（一部読めない）・`unclear`（判別しづらい） |
| `place`・`problem` | 読めない箇所の位置と内容。画像全体なら `place` は `null` |
| `cause` | 考えられる原因 |
| `impact` | 影響の大きさ（`high`・`medium`・`low`） |
| `request` | 依頼したい画像。差し替えで直らない見込みなら `null` とし、理由を `cause` に書く |
| `status` | `open`・`requested`・`received`・`resolved`・`unavailable` |

`books.py ledger` が足すのは、開けない画像（`unreadable`）だけである。同じ `book`・`image` の依頼があれば、`status` によらず足さない。渡されていない頁は載せない。依頼が 1 件も無ければ、空のファイルになる。

## 見た記録 `books.json`

[book-images.md](book-images.md) の「見た記録を書く」に書く。
