# 子 Spec 03: Theme API・公式テーマ

## 1. 目的

Sphinx HTML theme 機構の上に、ブログ表示へ必要な互換契約だけを追加する。基準実装 `maatlog-base`、即時利用可能な `maatlog-default`、第三者テーマの事前互換検証を提供する。

## 2. Theme API version

初期 API version は `1.0` とする。

- major: 必須テンプレート、context key、意味、必須 class の後方非互換変更で増やす。
- minor: optional key、optional block、optional class、既存契約を壊さない拡張で増やす。
- MaatLog core は major `1` を実装した theme を受理する。
- theme が要求する minor が core の minor より大きい場合は不適合とする。

## 3. theme manifest

選択される最終 theme は theme root に `maatlog-theme.toml` を持つ。

```toml
[maatlog]
api = "1.0"
implementation = "inherits-base"
```

`implementation` は次の2値である。

- `inherits-base`: Sphinx theme inheritance chain に `maatlog-base` が存在する。
- `standalone`: `maatlog-base` を継承せず、必須テンプレートと静的契約をtheme自身が実装する。

manifest の未知 key は将来の minor 拡張を妨げないため無視するが、`[maatlog]`、`api`、`implementation` は必須とする。選択された theme の親だけに manifest があっても不十分であり、最終 theme が自ら対応 API を宣言する。

## 4. 互換性検証

`builder-inited` で HTML Builder の選択 theme と inheritance chain を Sphinx theme API から取得して検証する。

1. manifest の存在と TOML schema
2. API major／minor
3. `inherits-base` の inheritance chain
4. `standalone` の全必須テンプレート
5. 必須 Jinja block の定義
6. inheritance chain から解決可能な `static/maatlog.css`

Jinja template は Sphinx の loader で解決し、ファイルシステムを独自探索しない。block 検査は Jinja parse tree の block 名を使い、render error まで不足を遅延させない。

## 5. 必須テンプレート

- `maatlog/post.html`
- `maatlog/archive.html`
- `maatlog/components/post-card.html`
- `maatlog/components/pagination.html`
- `maatlog/components/sidebar.html`
- `maatlog/components/feed-links.html`

`post.html` と `archive.html` は Sphinx の `layout.html` を継承可能なページ template である。components は include／import 可能で、暗黙の global mutation を行わない。

## 6. 必須 Jinja block

| block | 責務 |
|---|---|
| `maatlog_head` | canonical、feed discovery、theme追加 head |
| `maatlog_post_header` | 題名と公開情報 |
| `maatlog_post_meta` | 日時、分類、著者、外部掲載表示 |
| `maatlog_post_body` | Sphinx が描画した本文 |
| `maatlog_post_navigation` | newer／older links |
| `maatlog_archive_header` | archive 種別、表示名、件数 |
| `maatlog_archive_items` | post-card sequence |
| `maatlog_pagination` | page links |
| `maatlog_sidebar` | archive navigation と feeds |

block の引数契約は Jinja の `maatlog` context namespace だけを正とし、個別の top-level global を必須契約にしない。

## 7. context namespace

全 MaatLog template に top-level `maatlog` を渡す。key は常に存在し、非該当値は `None` または空 tuple とする。

```text
maatlog.api_version: "1.0"
maatlog.page_kind: "post" | "archive" | "normal"
maatlog.post: PostView | None
maatlog.posts: tuple[PostCardView, ...]
maatlog.archive: ArchiveView | None
maatlog.pagination: PaginationView | None
maatlog.navigation: NavigationView
maatlog.feeds: tuple[FeedLinkView, ...]
maatlog.taxonomies: TaxonomyNavigationView
```

### 7.1 `PostView`

`title`、`slug`、`docname`、`page_url`、`canonical_url`、`external_url`、`published_at`、`expires_at`、`excerpt`、`image_url`、`tags`、`categories`、`authors`、`body_html` を持つ。`body_html` は内部掲載投稿の投稿ページと full-content feed の描画時だけ設定する。外部掲載投稿では `None` とし、公式テーマは excerpt と外部掲載先リンクを本文領域へ表示する。

### 7.2 `PostCardView`

`title`、`page_url`、`published_at`、`excerpt`、`image_url`、`tags`、`categories`、`authors`、`external_url` を持つ。

### 7.3 `ArchiveView`

`kind`、`id`、`label`、`docname`、`page_number`、`total_posts` を持つ。全投稿一覧の `kind` は `all`、`id` は `None` とする。

### 7.4 `PaginationView`

`current`、`total_pages`、`previous_url`、`next_url`、`pages` を持つ。`pages` は page number と URL の全組を昇順で持つ。省略記号アルゴリズムは theme の責務とする。

### 7.5 `NavigationView`

`newer_post` と `older_post` を持つ。どちらも `PostCardView | None` とする。

view object は template 用読み取り専用値で、Domain の永続値を直接公開しない。

## 8. semantic HTML 契約

必須 class は次とする。

- `.maatlog-post`
- `.maatlog-post-header`
- `.maatlog-post-meta`
- `.maatlog-post-body`
- `.maatlog-post-navigation`
- `.maatlog-post-list`
- `.maatlog-post-card`
- `.maatlog-taxonomy`
- `.maatlog-archive`
- `.maatlog-pagination`
- `.maatlog-sidebar`
- `.maatlog-external-link`
- `.maatlog-feed-link`

主要 component root は `data-maatlog-component="post|post-card|archive|pagination|sidebar|feed-links"` を持つ。MVP core は必須 JavaScript を提供せず、data attribute は第三者 theme が progressive enhancement に使う安定 hook とする。

## 9. CSS custom properties

`maatlog-base` は少なくとも次を定義し、利用箇所へ fallback を持たせる。

- `--maatlog-content-width`
- `--maatlog-sidebar-width`
- `--maatlog-space-xs`、`--maatlog-space-sm`、`--maatlog-space-md`、`--maatlog-space-lg`
- `--maatlog-color-text`
- `--maatlog-color-muted`
- `--maatlog-color-link`
- `--maatlog-color-border`
- `--maatlog-card-background`

命名済み property の意味を major version 内で変更しない。

## 10. 公式テーマ

### 10.1 `maatlog-base`

- Sphinx `basic` theme を継承する。
- 全必須 template、block、class、custom property、data hook を実装する。
- layout は単一 column を基本とし、装飾を最小化する。
- 第三者 theme の contract test fixture として使える。

### 10.2 `maatlog-default`

- `maatlog-base` を継承する。
- 追加設定なしで投稿、カード一覧、分類 sidebar、pagination、newer／older navigation、feed link を表示する。
- narrow viewport では sidebar を本文後へ移動し、横スクロールを発生させない。
- keyboard focus、見出し順序、link text、画像 alt の基本アクセシビリティを満たす。
- icon framework や外部 CDN へ依存しない。

## 11. 静的資産

CSS は theme の `static/maatlog.css` と Sphinx の theme asset 機構で登録・コピーする。`inherits-base` theme は inheritance chain 上の同名 file を利用または上書きできる。MaatLog は独自コピー、fingerprint、minify、bundle を行わない。ユーザーの `html_static_path` と上書き順序は Sphinx の規則に従う。

## 12. 診断

- `maatlog.theme.manifest-missing`
- `maatlog.theme.manifest-invalid`
- `maatlog.theme.api-incompatible`
- `maatlog.theme.base-not-inherited`
- `maatlog.theme.template-missing`
- `maatlog.theme.block-missing`
- `maatlog.theme.stylesheet-missing`

診断には選択 theme、解決済み inheritance chain、core API、theme API、不足名を含める。

## 13. 段階受入条件

1. `html_theme = "maatlog-default"` だけで投稿ページを表示できる。
2. `maatlog-base` 継承 fixture が template、CSS、block を上書きできる。
3. standalone fixture が全契約を実装すれば受理される。
4. API major、minor、manifest、template、block の各不整合が固有診断になる。
5. context key が page kind にかかわらず安定して存在する。
6. 公式テーマが外部ネットワークと必須 JavaScript なしで表示できる。
