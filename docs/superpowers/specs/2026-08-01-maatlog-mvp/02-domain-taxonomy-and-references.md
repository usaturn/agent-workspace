# 子 Spec 02: Domain・分類・参照

## 1. 目的

投稿と分類を Sphinx environment に安全に永続化し、slug 重複、分類許可値、文書削除、並列読込を一貫して処理する。投稿、タグ、カテゴリ、著者、年月を Sphinx の参照対象として公開する。

## 2. Domain

Domain 名と label は `maatlog` とする。Domain data の schema version は extension metadata の `env_version` で管理し、非互換変更時は必ず整数を増やして environment の再構築を要求する。

永続データは pickle 可能な標準型と frozen value object のみで構成する。

```text
posts_by_docname: dict[docname, PostRecord]
docname_by_slug: dict[slug, docname]
taxonomy_members: dict[axis, dict[id, set[docname]]]
source_locations: dict[(object_type, object_id), SourceLocation]
generated_docnames: set[docname]
generated_outputs: dict["pages" | "feeds", set[relative_output_path]]
```

`pages` と `feeds` の所有 manifest は独立して更新し、一方の stale cleanup が他方の成果物を削除してはならない。

Builder、application、environment、doctree node、logger、open file handle を Domain data に保存しない。

## 3. 登録と全体検証

文書読込時は `posts_by_docname[docname]` だけを置換する。slug 索引、分類索引、公開年月、公開スナップショットは全文書読込後に Domain data から決定論的に再構築する。これにより読込順と worker 分割に依存しない。

slug 重複検査は下書き、予約、終了済みを含む全投稿を対象とする。重複時は該当するすべてのソース位置を1件の `maatlog.slug.duplicate` 診断へ含める。

分類設定が `None` の軸は投稿で使われた ID を自動登録し、表示名を ID とする。辞書が指定された軸は辞書の key だけを許可し、未定義 ID を `maatlog.taxonomy.undefined` とする。設定済みだが投稿から使われない ID は Domain object と公開アーカイブを作らない。

公開年月は `published_at` を `maatlog_timezone` へ変換した暦年月から `YYYY-MM` として導出する。UTC 変換後の日付をそのまま使わない。

## 4. ライフサイクル

| Sphinx event／hook | MaatLog の処理 |
|---|---|
| `config-inited` | 設定 schema と分類辞書を検証する |
| `env-purge-doc` | 対象 docname の投稿と派生データを除去する |
| `doctree-read` | 投稿を抽出・正規化し、docname 単位で登録する |
| `env-merge-info` | worker の `posts_by_docname` を docname 単位で merge する |
| `env-updated` | 全体索引、公開スナップショット、生成 docname を確定し、全体エラーを報告する |
| `missing-reference` または Domain resolver | MaatLog role を対象 Builder に応じて解決する |

merge で同じ docname が複数 worker から届いた場合、値が同一なら1件に畳み、異なる場合は内部整合性エラーとして失敗する。集合と辞書の反復順は公開順序へ使わない。

## 5. 公開対象スナップショット

`env-updated` で `status is PUBLISHED` の投稿だけを次の sort key で並べた不変 sequence を構築する。

```text
(-published_at_utc, slug, docname)
```

投稿公開日時は公開対象では必ず存在する。全体、分類、アーカイブ、埋め込み一覧、前後投稿、Atom はこの sequence を filter して使用する。個別機能が status を再計算してはならない。

## 6. Domain object と role

| object type | role | canonical key | 表示名 |
|---|---|---|---|
| `post` | `:maatlog:post:` | slug | 投稿タイトル |
| `tag` | `:maatlog:tag:` | ID | 設定表示名または ID |
| `category` | `:maatlog:category:` | ID | 設定表示名または ID |
| `author` | `:maatlog:author:` | ID | 設定表示名または ID |
| `month` | `:maatlog:month:` | `YYYY-MM` | locale 非依存の `YYYY-MM` |

role は標準の明示タイトル構文を受理する。

```rst
:maatlog:post:`sphinx-extension`
:maatlog:post:`設計記事 <sphinx-extension>`
:maatlog:tag:`Sphinx <sphinx>`
:maatlog:month:`2026-08`
```

大文字小文字を正規化せず、完全一致で解決する。相対名や fuzzy match は提供しない。`get_objects()` は Sphinx inventory に全 object を列挙し、第三者拡張と intersphinx が標準 API で利用できる状態にする。

## 7. 参照先

- 投稿 role は投稿ソースの docname と文書先頭 anchor へ解決する。投稿 URL を slug から作らない。
- 分類・年月 role は公開対象投稿が1件以上ある場合だけ、子 Spec 04 の生成 docname へ解決する。
- `html`／`dirhtml` では Builder の relative URI API を使う。
- 非 HTML Builder では投稿 role は通常の document reference として維持し、分類・年月 role は表示名の inline node へ解決する。HTML 専用アーカイブ docname を参照しない。
- 対応外 HTML Builder では分類・年月を inline node とし、`maatlog.builder.partial-support` を1ビルド1回だけ警告する。

非公開投稿への `:maatlog:post:` 参照はソース文書への通常参照として解決する。これは個別文書の秘匿を保証しないという製品境界に従う。一方、分類 object と inventory には公開対象がない分類を載せない。

## 8. 増分ビルド

- source の追加、変更、削除で `posts_by_docname` が完全に追随する。
- 分類設定、timezone、archive docname、page size が変われば全派生索引と生成ページを無効化する。
- build time の変化で予約・終了境界を跨ぐ可能性があるため、投稿を含む environment では公開スナップショット依存の全生成ページとフィードを毎ビルド再評価する。
- 投稿本文だけの変更でも、本文を含む Atom と投稿カードを再生成する。
- 代表画像変更は子 Spec 01 の依存登録から該当出力を無効化する。

## 9. 並列安全性

読込 worker は自分が担当する docname の投稿だけを書く。全体の slug 検査、分類索引、公開順序は master process の `env-updated` で行う。書込段階の projection は不変スナップショットを読み、共有 mutation を行わない。

`parallel_read_safe` は add/change/delete と重複 slug の `-j auto` テストが通る場合だけ `True` とする。`parallel_write_safe` は生成ページと Atom の出力競合がないことを子 Spec 06 で検証してから `True` とする。

## 10. 診断

- `maatlog.slug.duplicate`
- `maatlog.taxonomy.undefined`
- `maatlog.month.invalid`
- `maatlog.reference.missing`
- `maatlog.domain.merge-conflict`
- `maatlog.generated-docname.conflict`
- `maatlog.builder.partial-support`

missing reference は Sphinx の通常 warning として location を保持する。データを一意に決められない duplicate、merge conflict、generated docname conflict はビルドエラーである。

## 11. 段階受入条件

1. 5種類の role が明示タイトルを含めて解決する。
2. 通常文書、Python API 文書、投稿間で Sphinx の標準参照と MaatLog role を併用できる。
3. 下書きを含む slug 重複が全ソース位置付きで失敗する。
4. allowlist 有無の分類挙動が規定どおりになる。
5. source の追加・更新・削除後に古い投稿・分類が残らない。
6. serial build と `-j auto` build の Domain data が同値になる。
