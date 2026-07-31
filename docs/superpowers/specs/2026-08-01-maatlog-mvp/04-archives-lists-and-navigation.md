# 子 Spec 04: 一覧・アーカイブ・ナビゲーション

## 1. 目的

確定済み公開対象スナップショットから、全投稿一覧、分類別・年月別アーカイブ、ページネーション、通常文書への埋め込み一覧、投稿間ナビゲーションを生成する。

## 2. 生成 docname

`maatlog_archive_docname = "blog"` を root とし、次の規則を使う。

| page | page 1 | page 2 以降 |
|---|---|---|
| 全投稿 | `blog` | `blog/page/<n>` |
| tag | `blog/tag/<id>` | `blog/tag/<id>/page/<n>` |
| category | `blog/category/<id>` | `blog/category/<id>/page/<n>` |
| author | `blog/author/<id>` | `blog/author/<id>/page/<n>` |
| month | `blog/month/YYYY-MM` | `blog/month/YYYY-MM/page/<n>` |

root は設定値へ置換する。page number は10進数で2以上、leading zero を使わない。

全投稿 page 1 は公開投稿が0件でも生成する。分類・年月 page は該当する公開投稿が1件以上ある場合だけ生成する。予約・下書き・終了済み投稿だけが持つ分類は生成 docname、sidebar、inventory に露出しない。

生成 docname が source docname、Sphinx の既知 docname、別の MaatLog page と衝突した場合は `maatlog.generated-docname.conflict` で失敗する。

## 3. URI 解決

内部リンクは次を守る。

- destination URI は対応 Builder の `get_target_uri()` から得る。
- current page からの相対化は Builder／Sphinx の relative URI helper を使う。
- `.html`、末尾 slash、`index.html` を MaatLog が条件分岐で組み立てない。
- template context の URL は現在ページから使用可能な URI とし、Atom 用 absolute URL と混同しない。

これにより `html` では Builder の `.html` 規則、`dirhtml` では directory URI 規則に従う。

## 4. 並び順と filter

基準順序は子 Spec 02 の公開スナップショット順である。

- 同一分類軸で複数 ID を指定した場合は OR。
- 異なる分類軸は AND。
- month は高々1値。
- 追加の利用者定義 sort、reverse、query language は提供しない。
- filter 後も基準順序を維持する。

## 5. pagination

`maatlog_page_size` 件ごとに1-origin で分割する。

- page 1 の URL に `/page/1` alias を作らない。
- 最終 page を超える docname を生成しない。
- `previous_url` は page number が1小さい page、`next_url` は1大きい page とする。
- 1 page の場合も `PaginationView(current=1, total_pages=1, ...)` を渡す。
- page size の変更時は追加・不要となる page を再計算する。

ここでの previous／next は一覧 page の移動であり、投稿間の newer／older とは別概念である。

## 6. archive projection

各 archive page は `maatlog/archive.html` を使い、次を context へ渡す。

- `page_kind = "archive"`
- page slice の `PostCardView`
- `ArchiveView`
- `PaginationView`
- 現在 archive に対応する feed link
- 公開対象だけから構築した taxonomy navigation

archive title は次の既定値とし、theme が表示だけを上書きできる。

- all: Sphinx project titleを基にした「Posts」
- tag/category/author: 分類表示名
- month: `YYYY-MM`

生成 page の title node と HTML title の意味を一致させ、Sphinx search index に空題名を渡さない。

対応 HTML Builder では Sphinx の `html-collect-pages` event から `(pagename, context, template)` を返して仮想 page を生成する。投稿 source page の context 拡張は `html-page-context` で行う。生成 page を source file が存在するかのように environment へ偽装せず、Sphinx の page collector と template loader を利用する。

## 7. 埋め込み directive

公開名は `.. maatlog:post-list::`、MyST では標準 fenced directive 記法を使う。

```rst
.. maatlog:post-list::
   :tags: sphinx, python
   :categories: engineering
   :authors: alice
   :month: 2026-08
   :limit: 5
```

### 7.1 options

| option | 型 | 規則 |
|---|---|---|
| `tags` | comma-separated IDs | 同一軸 OR |
| `categories` | comma-separated IDs | 同一軸 OR |
| `authors` | comma-separated IDs | 同一軸 OR |
| `month` | `YYYY-MM` | 1値 |
| `limit` | positive integer | 省略時は全件 |

未知 option、空 list、不正 ID、未定義 allowlist ID、不正 month、不正 limit は directive location 付きエラーとする。directive は pagination を生成せず、基準順序の先頭から `limit` を適用する。

HTML Builder では `.maatlog-post-list` と `post-card` components を描画する。非 HTML Builder では投稿タイトル、公開日、投稿 source doc への参照から成る標準 bullet list node を生成する。0件の場合は空 component を生成し、非公開投稿の存在を示す文言を出さない。

## 8. 投稿間ナビゲーション

全公開対象の基準順序に対して、現在投稿の直前要素を `newer_post`、直後要素を `older_post` とする。同一日時は slug 順で安定する。

- 最も新しい投稿の `newer_post` は `None`。
- 最も古い投稿の `older_post` は `None`。
- 分類別ではなくサイト全体の公開順を使う。
- 非公開投稿を飛ばす。
- URL は source docname から Builder API で求める。

## 9. sidebar taxonomy navigation

`TaxonomyNavigationView` は公開対象から次を構築する。

- tag、category、author: `id`、`label`、公開件数、archive URL
- month: `YYYY-MM`、公開件数、archive URL
- 各軸は label の Unicode code point 順、month は降順

件数0の分類を含めない。cloud weighting、階層 category、任意 taxonomy は提供しない。

## 10. stale output

MaatLog が生成した page の相対出力 path を environment の `generated_outputs["pages"]` に記録する。次回成功ビルドで不要になった MaatLog 所有 page は、以前の page manifest と現在の page manifest の差分だけを対象に削除する。feed manifest は参照・変更しない。

- source document の出力は削除しない。
- output directory 外を対象にしない。
- symlink を辿って削除しない。
- manifest にない file を削除しない。
- ビルド失敗時は旧 manifest を更新せず、stale cleanup を行わない。Sphinx が失敗前に書き込んだ partial output の rollback は保証しない。

差分削除と manifest 更新は `build-finished` で exception がない場合だけ行う。Builder の出力 path は Builder API から解決し、`html`／`dirhtml` の拡張子を独自推測しない。

これは分類や pagination の stale page を残さないための限定処理であり、終了済み・下書きになった source document の個別 HTML 削除や秘匿は保証しない。

## 11. 診断

- `maatlog.archive.docname-invalid`
- `maatlog.archive.option-invalid`
- `maatlog.archive.filter-undefined`
- `maatlog.archive.output-unsafe`
- `maatlog.generated-docname.conflict`

## 12. 段階受入条件

1. all、tag、category、author、month の page と2ページ以上の pagination を生成できる。
2. `html` と `dirhtml` の link が各 Builder 規則に一致する。
3. directive の OR／AND／month／limit が規定どおりになる。
4. newer／older が境界と同時刻を含めて安定する。
5. 非公開投稿が archive、件数、sidebar、navigation に現れない。
6. 増分ビルドで不要になった MaatLog 所有 archive page だけが除去される。
