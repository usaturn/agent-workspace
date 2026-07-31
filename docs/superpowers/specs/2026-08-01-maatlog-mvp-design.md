# MaatLog MVP 実装 Spec

## 1. 目的

本 Spec suite は、`docs_draft/maatlog_specification.rst` のうち「将来候補」を除く製品能力を、実装計画へ直接変換できる粒度で定義する。MaatLog は独立した静的サイトジェネレーターではなく、Sphinx に投稿モデル、分類、アーカイブ、Atom、ブログ参照、Theme API を追加する単一の拡張である。

本書は suite 全体の不変条件、公開インターフェース、依存方向、段階順序を定める。各機能の詳細は子 Spec を正とする。

## 2. スコープ

実装対象は次のとおりである。

- reStructuredText と MyST Markdown から同じ投稿モデルを構築する。
- 下書き、予約、公開中、終了済みをビルド開始時刻で判定する。
- slug、タグ、カテゴリ、著者、公開年月を登録・検証・参照する。
- 全投稿および分類別の一覧、アーカイブ、ページネーション、埋め込み一覧、前後投稿を生成する。
- 全体および分類別 Atom フィードを生成する。
- 投稿、分類、年月を Sphinx Domain の参照対象にする。
- バージョン管理された MaatLog Theme API、`maatlog-base`、`maatlog-default` を提供する。
- `html` と `dirhtml` でブログ固有の全機能を保証する。
- 非 HTML Builder で投稿本文と参照を処理する。
- ブログ固有メタデータ、画像、分類、Theme API をビルド時に検証する。

「将来候補」にある CLI、検証専用コマンド、下書きプレビュー、検索強化、リダイレクト定義、カスタムタクソノミー、画像最適化連携、テーマ部品プラグインは実装しない。

## 3. 非目標と責任分界

次は本体へ実装しない。

- パーサー、Jinja、テーマ探索・継承、静的ファイルコピー、検索エンジン、文書 URL 規則、一般的な相互参照、増分ビルドエンジンの再実装
- 再ビルドを伴わない予約公開・公開終了、HTTP リダイレクト、秘匿、コメント、会員機能、パーソナライズ
- 任意パーマリンク DSL、ページバンドル、1文書から複数投稿、MDX、HMR、Go 製 SSG と同等の性能保証
- CSS／JavaScript の圧縮・ハッシュ、画像変換、開発サーバー、デプロイ、分析、Font Awesome、Disqus
- 言語・場所タクソノミー、未知のフィード形式、ABlog 互換 API
- OGP、Twitter Card、sitemap、robots.txt の汎用生成

MaatLog は Sphinx、Docutils、MyST Parser が解析した文書を利用し、Sphinx の Builder、Domain、theme、template、asset、cross-reference の公開 API 上にブログ固有機能だけを追加する。

## 4. 基準環境と配布

- Python: `>=3.14`
- Sphinx: `>=9.1`
- MyST Parser: `>=5.1`
- 配布物: Python distribution `maatlog` 一つ
- Sphinx extension 名: `maatlog`
- Sphinx Domain 名: `maatlog`
- Theme API: `1.0`
- 公式テーマ: 同じ distribution に `maatlog-base` と `maatlog-default` を同梱する

依存関係の上限は固定しない。CI は最低対応版とテスト時点の最新安定版を検証する。MaatLog の `setup()` が `myst_parser` をセットアップするため、利用者が追加する extension は `maatlog` 一つでよい。

## 5. アーキテクチャ

依存方向は次の一方向とする。

```text
reST/MyST adapter
        |
        v
normalization + immutable Post model
        |
        v
MaatLog Domain + published snapshot
        |
        +--> cross references
        +--> archive/list/navigation projection
        +--> theme view models
        +--> Atom projection
```

- 入力アダプターは doctree から値とソース位置を取得するだけで、公開判定や出力を行わない。
- 中核モデルは Sphinx の application や builder を保持しない。
- Domain は永続状態、purge、parallel merge、参照解決を担当する。
- 一覧、テーマ、Atom は確定済みの公開対象スナップショットを変更しない。
- URL は docname と Builder API から求め、独自ルーターを持たない。

## 6. Spec suite と実装段階

| 段階 | 子 Spec | 完成時に利用可能な状態 |
|---:|---|---|
| 1 | [基盤・投稿入力](2026-08-01-maatlog-mvp/01-foundation-and-authoring.md) | reST／MyST 投稿を同一モデルへ正規化し、公開状態と文書単位の誤りを検出できる |
| 2 | [Domain・分類・参照](2026-08-01-maatlog-mvp/02-domain-taxonomy-and-references.md) | 投稿と分類を登録・参照でき、増分・並列読込後も索引が一致する |
| 3 | [Theme API・公式テーマ](2026-08-01-maatlog-mvp/03-theme-api-and-official-themes.md) | 投稿を既定テーマで表示し、第三者テーマの互換性を検証できる |
| 4 | [一覧・アーカイブ・ナビゲーション](2026-08-01-maatlog-mvp/04-archives-lists-and-navigation.md) | 全体・分類別ページ、埋め込み一覧、ページネーション、前後投稿を利用できる |
| 5 | [Atom・HTML メタデータ](2026-08-01-maatlog-mvp/05-atom-and-html-metadata.md) | 公開対象だけの全体・分類別 Atom と投稿固有メタデータを生成できる |
| 6 | [Builder・診断・統合品質](2026-08-01-maatlog-mvp/06-builders-diagnostics-and-acceptance.md) | Builder 契約と元仕様の全受入条件を継続的に検証できる |

各段階は、直前までの機能を壊さず、単独でテスト可能かつ動作可能な状態で完了させる。

## 7. 公開インターフェース一覧

### 7.1 投稿メタデータ

`maatlog-post`、`maatlog-published-at`、`maatlog-expires-at`、`maatlog-slug`、`maatlog-tags`、`maatlog-categories`、`maatlog-authors`、`maatlog-excerpt`、`maatlog-image`、`maatlog-canonical-url`、`maatlog-external-url` を公開する。

### 7.2 設定

`maatlog_timezone`、`maatlog_tags`、`maatlog_categories`、`maatlog_authors`、`maatlog_archive_docname`、`maatlog_page_size`、`maatlog_generate_feeds`、`maatlog_feed_taxonomies`、`maatlog_feed_limit` を公開する。絶対 URL は Sphinx 標準の `html_baseurl` を使用する。

### 7.3 roles と directive

- `:maatlog:post:`
- `:maatlog:tag:`
- `:maatlog:category:`
- `:maatlog:author:`
- `:maatlog:month:`
- `.. maatlog:post-list::`

### 7.4 テーマ

Theme API `1.0`、`maatlog-theme.toml`、必須テンプレート、Jinja の `maatlog` 名前空間、`maatlog-*` CSS クラス、`--maatlog-*` CSS カスタムプロパティを公開契約とする。

## 8. 全体不変条件

1. 同じ意味の reST と MyST 入力は、同値の `Post` を生成する。
2. 一覧、分類、参照、ナビゲーション、Atom は同一の公開対象スナップショットを読む。
3. ビルド中に「現在時刻」を再取得しない。
4. slug は全投稿間で一意とし、公開状態によって重複検査対象を変えない。
5. 生成ページの URI を文字列連結で推測しない。
6. 投稿本文と Sphinx の通常参照を MaatLog 固有ノードへ置換しない。
7. 増分ビルドで削除・変更された文書の古い Domain データを残さない。
8. 非公開投稿を公開用索引や生成物から推測できる形で露出しない。
9. Theme API の不足を Jinja の実行時エラーまで遅延させない。
10. 診断は修正対象の文書、行、項目、期待条件を示す。

## 9. MVP 受入条件との対応

| 元仕様の受入条件 | 主な検証 Spec |
|---|---|
| reST／MyST 同等性 | 01、06 |
| 通常文書と投稿の共存 | 01、06 |
| 非公開投稿の除外 | 01、04、05、06 |
| slug・メタデータ診断 | 01、02、06 |
| 4分類から投稿を探せる | 02、04 |
| 全体・分類別 Atom | 05、06 |
| 通常文書・Python API・投稿間参照 | 02、06 |
| `html`／`dirhtml` | 04、05、06 |
| `maatlog-default` の即時利用 | 03、06 |
| 第三者テーマの登録・上書き | 03、06 |
| Theme API 不整合診断 | 03、06 |
| 非 HTML Builder | 02、06 |

## 10. 完成の定義

MVP は、6段階の子 Spec がすべて満たされ、最低対応版と最新安定版の CI、`html`、`dirhtml`、代表的な非 HTML Builder、クリーン・増分・並列ビルド、12件の受入シナリオが成功した時点で完成とする。将来候補や非目標の実装は完成条件へ含めない。

## 11. 基準資料

- `docs_draft/maatlog_specification.rst`
- [Sphinx documentation](https://www.sphinx-doc.org/en/master/)
- [Sphinx package metadata and releases](https://pypi.org/project/Sphinx/)
- [MyST Parser documentation](https://myst-parser.readthedocs.io/en/latest/)
- [MyST Parser package metadata and releases](https://pypi.org/project/myst-parser/)
