# 子 Spec 05: Atom・HTML メタデータ

## 1. 目的

対応 HTML Builder の付随成果物として、全体および分類別 Atom feed を生成する。投稿の canonical URL、外部掲載先、抜粋、代表画像、公開日時を theme と既存拡張が利用できる形で提供する。

## 2. 前提設定

`maatlog_generate_feeds = True` の場合、Sphinx 標準 `html_baseurl` は次を満たす必要がある。

- absolute `http` または `https` URL
- host が存在する
- userinfo、query、fragment がない
- path は許可し、末尾 slash の有無は正規化する

条件を満たさなければ `maatlog.feed.baseurl-required` でビルドを失敗させ、部分的な feed を書かない。feed を無効にした場合も HTML metadata context は生成するが、feed link と auto-discovery は空にする。

## 3. feed 集合と出力 path

| feed | relative output path |
|---|---|
| 全体 | `<archive-root>/atom.xml` |
| tag | `<archive-root>/tag/<id>/atom.xml` |
| category | `<archive-root>/category/<id>/atom.xml` |
| author | `<archive-root>/author/<id>/atom.xml` |
| month | `<archive-root>/month/YYYY-MM/atom.xml` |

分類別 feed は `maatlog_feed_taxonomies` に軸があり、該当する公開投稿が1件以上ある場合だけ生成する。許可値は `tag`、`category`、`author`、`month` で、重複を除去し指定順を維持する。全体 feed は `maatlog_generate_feeds` が true なら常に生成する。

`maatlog_feed_limit` は filter 後の基準順序へ適用する。HTML pagination の page size と連動させない。

## 4. URL model

投稿ごとに次を計算する。

```text
page_url      = html_baseurl + Builder が求めた投稿 URI
canonical_url = metadata canonical URL or page_url
external_url  = metadata external URL or None
primary_url   = external_url or page_url
```

URL join は RFC 準拠の URL API を使い、OS path join を使わない。Builder URI は percent encoding と末尾形式を保持する。

HTML 投稿ページでは `<link rel="canonical">` に `canonical_url` を使う。`external_url` がある場合、本文の主要掲載先であることを `.maatlog-external-link` を持つ明示リンクとして表示可能にする。MaatLog 側 page を自動 redirect にしない。

## 5. Atom feed metadata

Atom namespace は `http://www.w3.org/2005/Atom` とする。UTF-8、XML declaration 付きで出力する。

feed element は次を持つ。

- `id`: feed absolute URL
- `title`: Sphinx project title。分類 feed は `project — label` を付加
- `updated`: 最も新しい entry の `published`。entry がなければ build time
- `link rel="self" type="application/atom+xml"`: feed URL
- `link rel="alternate" type="text/html"`: 対応 archive URL
- `generator`: `MaatLog <version>`

## 6. Atom entry

各 entry は次を持つ。

- `id`: `canonical_url`
- `title`: 投稿タイトル
- `published`: `published_at` の RFC 3339 表現
- `updated`: MVP では `published` と同値。更新日時 metadata は導入しない
- `link rel="alternate"`: `primary_url`
- external post の場合 `link rel="related"`: `page_url`
- `author/name`: author 表示名。複数著者は複数 `author`
- tag／category は `category term="<id>" label="<display>" scheme="urn:maatlog:<axis>"`
- `summary type="text"`: excerpt がある場合だけ
- `content type="html"`: 内部掲載投稿では Sphinx が描画した投稿本文 fragment、外部掲載投稿では excerpt を1段落の HTML にした要約

著者なし投稿では Atom feed level の author fallback を設けず、entry author を省略する。Atom validator 上 author が必須となる構成を避けるため、feed に `author/name = Sphinx project author` を設定できる場合は Sphinx 標準 `author` を使用し、空の場合は project 名を使用する。

## 7. 本文 HTML と URL 絶対化

内部掲載投稿の本文は Sphinx HTML writer が描画した body fragment を再利用する。MaatLog が reST／MyST を別に HTML 化しない。外部掲載投稿は MaatLog 側に excerpt と外部掲載先リンクだけを公開し、source 本文 fragment を投稿ページまたは feed content に出力しない。

- `href` と `src` の相対 URL を投稿 `page_url` 基準で absolute URL にする。
- fragment-only URL は `page_url` に fragment を付与する。
- `mailto`、`tel`、`data`、既存 absolute URL は変更しない。
- script、raw HTML は信頼済み Sphinx source の描画結果として扱い、独自 sanitizer を導入しない。
- HTML は XML text として適切に escape し、二重 escape しない。

## 8. 代表画像

`PostView.image_url` と `PostCardView.image_url` は Builder がコピー・変換先として決定した URI を現在 page から使用可能な形で持つ。feed で画像を本文や enclosure として自動挿入しない。theme と外部 SEO extension が `image_url` を利用できることだけを保証する。

画像 metadata は alt text を持たないため、公式 theme の decorative card image は空 alt、投稿内容として必要な画像説明は本文の image directive で記述する。

## 9. HTML head と context

`maatlog_head` block の基準実装は次を出力する。

- 投稿 page の canonical link
- 全体 feed の auto-discovery link
- 投稿に属する tag、category、author、month feed の auto-discovery link

description、公開日時、画像、external URL は `maatlog.post` に渡すが、OGP／Twitter Card 固有 tag を core template で生成しない。通常文書では MaatLog canonical を出力せず、Sphinx／theme の既存挙動を変更しない。

投稿 source page の `html-page-context` で内部掲載投稿には描画済み body、外部掲載投稿には excerpt と外部 link の view を設定する。feed 用の内部掲載 body fragment は environment へ永続化せず、その HTML build の一時状態として master process が収集する。

## 10. 出力の一貫性と安全性

- feed XML は memory 上または一時 file で完全生成・検証後、出力先へ atomic replace する。
- 出力先 parent は output directory 内に限定する。
- 分類 ID を path として再検証し、traversal を許さない。
- 前回の `generated_outputs["feeds"]` にあり今回不要になった MaatLog 所有 feed だけを成功ビルド後に削除する。page manifest は参照・変更しない。
- source document、theme asset、manifest 外 file を削除しない。
- 同じ入力、設定、`SOURCE_DATE_EPOCH` から byte-identical XML を生成する。

## 11. Builder lifecycle

本文 fragment と Builder URI が確定した後、`build-finished` に至る前の master process で全 feed projection を作り、一時 file を準備する。`build-finished` で exception がない場合だけ atomic replace、stale feed 削除、manifest 更新を行う。parallel writer が同じ XML path を書かない。feed 生成失敗は build status を失敗にし、成功 manifest を更新しない。

## 12. 診断

- `maatlog.feed.baseurl-required`
- `maatlog.feed.taxonomy-invalid`
- `maatlog.feed.limit-invalid`
- `maatlog.feed.url-invalid`
- `maatlog.feed.render-failed`
- `maatlog.feed.xml-invalid`
- `maatlog.feed.output-unsafe`

## 13. 段階受入条件

1. 全体と4分類の Atom が公開投稿だけを含む。
2. feed limit、順序、empty global feed が規定どおりになる。
3. canonical、external、page URL が HTML と Atom で区別される。
4. reST／MyST 本文の link と image URI が正しく絶対化される。
5. `html`／`dirhtml` の feed URL と archive URL が Builder 規則へ一致する。
6. feed 無効時に XML と discovery link が生成されない。
7. 増分ビルドで stale な MaatLog 所有 feed だけが除去される。
