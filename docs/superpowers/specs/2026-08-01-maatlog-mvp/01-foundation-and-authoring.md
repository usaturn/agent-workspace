# 子 Spec 01: 基盤・投稿入力

## 1. 目的

単一の Sphinx extension を登録し、reStructuredText と MyST Markdown の投稿メタデータを同じ不変モデルへ変換する。公開状態、入力値、ローカル画像を文書位置付きで検証する。

## 2. 配布と extension 登録

distribution `maatlog` は `src/maatlog/` パッケージを持ち、`maatlog.setup(app)` を公開する。`setup()` は次を行う。

1. `app.require_sphinx("9.1")` を呼ぶ。
2. `app.setup_extension("myst_parser")` を呼ぶ。
3. 設定、Domain、ノード、directive、event handler、2テーマを登録する。
4. extension metadata として version、`env_version`、並列安全性フラグを返す。

実行時依存は `Sphinx>=9.1`、`myst-parser>=5.1`、Python は `>=3.14` とする。Atom XML、日時、URL、タイムゾーンに標準ライブラリを使い、同じ責務の追加パッケージを導入しない。

## 3. 投稿宣言

### 3.1 reStructuredText

文書タイトルより前または直後の、Docutils が docinfo として解釈する先頭 field list に次の形式で記述する。

```rst
:maatlog-post: true
:maatlog-published-at: 2026-08-01T09:00:00+09:00
:maatlog-expires-at: 2027-01-01T00:00:00+09:00
:maatlog-slug: sphinx-extension
:maatlog-tags: sphinx, python
:maatlog-categories: engineering
:maatlog-authors: alice
:maatlog-excerpt: Sphinx 拡張を設計する。
:maatlog-image: _static/images/sphinx-extension.png
:maatlog-canonical-url: https://example.com/blog/sphinx-extension/
:maatlog-external-url: https://publisher.example/articles/42

Sphinx 拡張を設計する
=======================
```

### 3.2 MyST Markdown

YAML front matter のトップレベルへ同名キーを記述する。複数値は YAML sequence を推奨するが、reST と同じ comma-separated string も受理する。

```yaml
---
maatlog-post: true
maatlog-published-at: 2026-08-01T09:00:00+09:00
maatlog-slug: sphinx-extension
maatlog-tags: [sphinx, python]
maatlog-categories: [engineering]
maatlog-authors: [alice]
maatlog-excerpt: Sphinx 拡張を設計する。
maatlog-image: _static/images/sphinx-extension.png
---
```

### 3.3 宣言規則

- `maatlog-post` が boolean `true` の文書だけを投稿とする。
- `false` またはキーなしは通常文書である。他の `maatlog-*` 投稿キーを通常文書へ指定した場合は `maatlog.metadata.without-post` とする。
- 未知の `maatlog-*` キーは typo とみなし `maatlog.metadata.unknown` とする。
- 1ソース文書は最大1投稿である。本文内 directive で追加投稿を宣言する API は提供しない。
- 題名は Sphinx が認識した文書タイトルを唯一の情報源とし、投稿用の題名上書きキーは提供しない。

## 4. メタデータ schema

| キー | 正規化型 | 必須条件 | 規則 |
|---|---|---|---|
| `maatlog-post` | `bool` | 投稿宣言に必須 | `true` のみ投稿を作る |
| `maatlog-published-at` | aware `datetime` または `None` | 任意 | なしは下書き |
| `maatlog-expires-at` | aware `datetime` または `None` | 任意 | 指定時は公開日時より後 |
| `maatlog-slug` | `str` | 投稿で必須 | `[a-z0-9][a-z0-9._-]*`、大小文字を許可しない |
| `maatlog-tags` | `tuple[str, ...]` | 任意 | 重複除去、初出順維持 |
| `maatlog-categories` | `tuple[str, ...]` | 任意 | 重複除去、初出順維持 |
| `maatlog-authors` | `tuple[str, ...]` | 任意 | 重複除去、初出順維持 |
| `maatlog-excerpt` | `str` または `None` | 任意 | プレーンテキスト、前後空白除去、空文字は禁止 |
| `maatlog-image` | source-relative URI または `None` | 任意 | ローカルファイルのみ。fragment、query、絶対 URL を禁止 |
| `maatlog-canonical-url` | absolute URL または `None` | 任意 | `http`／`https`、userinfo と fragment を禁止 |
| `maatlog-external-url` | absolute URL または `None` | 任意 | `http`／`https`、userinfo と fragment を禁止。指定時は excerpt 必須 |

タグ、カテゴリ、著者の ID は slug と同じ文字規則を使う。YAML scalar の暗黙型変換後も文字列でなければエラーとし、数値を暗黙に文字列化しない。

field 間の制約は次のとおりである。

- `expires-at` は `published-at` なしでは指定できず、必ず公開日時より後である。
- `external-url` を指定する投稿は MaatLog 側へ残す要約として `excerpt` を必須とする。
- `canonical-url` と `external-url` は同値でもよい。canonical の意図を MaatLog が推測して書き換えない。

## 5. 設定

| 設定 | 型 | 既定値 | rebuild |
|---|---|---|---|
| `maatlog_timezone` | IANA timezone `str` | `"UTC"` | `env` |
| `maatlog_tags` | `dict[str, str] \| None` | `None` | `env` |
| `maatlog_categories` | `dict[str, str] \| None` | `None` | `env` |
| `maatlog_authors` | `dict[str, str] \| None` | `None` | `env` |
| `maatlog_archive_docname` | docname `str` | `"blog"` | `env` |
| `maatlog_page_size` | positive `int` | `10` | `env` |
| `maatlog_generate_feeds` | `bool` | `True` | `html` |
| `maatlog_feed_taxonomies` | sequence of axis names | `("tag", "category", "author", "month")` | `html` |
| `maatlog_feed_limit` | positive `int` | `20` | `html` |

mutable な既定値を共有しない。分類辞書の key は ID schema、value は空でない表示名として `config-inited` で検証する。`maatlog_archive_docname` は先頭・末尾 slash、`.`、`..`、空 segment を禁止する。

## 6. 中核モデル

中核は frozen dataclass または同等の不変値として次を表現する。

```text
Post
  docname: str
  source_path: str
  title: str
  slug: str
  published_at: aware datetime | None
  expires_at: aware datetime | None
  tags: tuple[str, ...]
  categories: tuple[str, ...]
  authors: tuple[str, ...]
  excerpt: str | None
  image_uri: str | None
  canonical_url: str | None
  external_url: str | None
  status: PublicationStatus
```

`PublicationStatus` は `DRAFT`、`SCHEDULED`、`PUBLISHED`、`EXPIRED` の4値とする。表示用 URL、HTML fragment、Builder、doctree node は `Post` に保持しない。永続化する datetime は timezone-aware の ISO 8601 へ直列化可能でなければならない。

## 7. 時刻規則

ビルド基準時刻は `builder-inited` より前に1回だけ確定し、全投稿へ共有する。

1. `SOURCE_DATE_EPOCH` があれば Unix seconds として UTC datetime へ変換する。不正値はビルドエラーとする。
2. なければ system clock の aware UTC datetime を1回取得する。
3. offset なしの投稿日時は `maatlog_timezone` を適用する。
4. 比較は UTC instant へ変換して行う。

判定式は次のとおりである。

- `published_at is None` -> `DRAFT`
- `published_at > build_time` -> `SCHEDULED`
- `expires_at is not None and build_time >= expires_at` -> `EXPIRED`
- その他 -> `PUBLISHED`

公開開始は境界時刻を含み、公開終了は境界時刻を含まない。

## 8. 入力正規化

- doctree が完成した後に docinfo node と文書タイトルを読む。
- reST の comma-separated list は comma の前後空白を除去し、空要素を拒否する。
- MyST sequence と comma-separated scalar は同じ tuple へ正規化する。
- title は Sphinx／Docutils が決定した plain text を使い、題名なしはエラーとする。
- 診断位置には metadata field の source と line を使い、取得不能の場合だけ文書先頭を使う。
- アダプター固有値を Domain へ保存しない。

## 9. ローカル画像

`maatlog-image` は記述したソース文書からの相対 URI として Sphinx の path 規則で解決する。解決先が source directory 外、存在しない、通常ファイルでない場合はエラーとする。依存ファイルを Sphinx environment へ登録し、画像変更時に該当投稿ページ、一覧、フィードを再生成する。コピー先 URI は HTML Builder に求め、中核モデルで推測しない。

## 10. この段階の診断

- `maatlog.metadata.unknown`
- `maatlog.metadata.without-post`
- `maatlog.metadata.type`
- `maatlog.metadata.required`
- `maatlog.metadata.value`
- `maatlog.metadata.combination`
- `maatlog.datetime.invalid`
- `maatlog.datetime.order`
- `maatlog.slug.invalid`
- `maatlog.taxonomy-id.invalid`
- `maatlog.url.invalid`
- `maatlog.image.invalid`
- `maatlog.image.missing`
- `maatlog.config.invalid`
- `maatlog.source-date-epoch.invalid`

すべて Sphinx logger で位置付き詳細を記録した後、収集済みエラーを `MaatlogBuildError(SphinxError)` としてまとめて失敗させる。

## 11. 段階受入条件

1. 同義の reST と MyST fixture が同値の `Post` を生成する。
2. 通常文書は MaatLog metadata なしで従来どおり処理される。
3. 4公開状態の境界が `SOURCE_DATE_EPOCH` で再現できる。
4. schema 違反が文書・行・key・期待型を示す。
5. 代表画像の存在と依存登録を確認できる。
6. `extensions = ["maatlog"]` だけで `.rst` と `.md` を同時にビルドできる。
