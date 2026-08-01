# Main Review Remediation Design

## 1. 目的

`docs/reviews/main/` の4レビューを現行仕様、実装、隔離再現結果と照合し、確認できた欠陥だけを修正する。MaatLogが宣言する並列write対応を維持し、Atom本文、代表画像、stale outputの安全性を直す。あわせて、仕様上必要な公式カード画像、不要なtaxonomy再ソート、version一元化、MyST YAMLの説明不足を解消する。

## 2. 検証結果とスコープ

### 2.1 修正対象

1. `parallel_write_safe=True` の並列HTML buildで、workerが収集した内部投稿本文がmaster processへ戻らず、Atom `<content>` が空になる。
2. 未公開投稿だけが参照する代表画像をworkerが`builder.images`へ登録してもmasterへ戻らず、`_images/`へコピーされない。
3. stale outputの中間directoryがsymlinkの場合、リンク先がoutdir内なら未所有ファイルを削除できる。
4. 公式テーマのpost-cardが`image_url`を描画せず、子Spec 05が規定するdecorative card imageを提供しない。
5. taxonomy feed生成が、既に公開順であるmembersを`tuple.index()`付きで再ソートする。
6. extension metadataとAtom generatorが別々のversion取得経路を持つ。
7. MyST YAMLの暗黙型変換により、引用していないtaxonomy IDや日付形式が文字列契約を外れる点がauthoring文書に明記されていない。

### 2.2 修正しない指摘

- SVGを含むfragment-only URLは投稿`page_url`へ絶対化する。これは子Spec 05 §7の明示契約である。
- `PostView.tags`、`categories`、`authors`と`PostCardView`の同名fieldはID列であり、Theme API 1.0へ表示名fieldを追加しない。
- full HTMLのpost-card template描画例外は、必ず生成されるarchive pageでも同じtemplateが描画されるためbuild全体では隠蔽されない。partial HTML builderのfallbackは対応外警告下の既存挙動として維持する。
- stale file削除後の空directoryはMaatLog所有物として定義されていないため削除しない。
- 代表画像は公式post-cardへ表示するが、公式投稿ページへの表示は現行仕様の必須要件ではないため追加しない。

## 3. 並列Atom本文

### 3.1 原因

`html-page-context`は並列write時にworker processでも実行される。現在の`BodyFragmentCache`は`Sphinx` application属性上のprocess-local dictなので、workerが追加した本文を`build-finished`のmaster processが参照できない。

既存の直列・並列一致テストは同一projectとoutdirを連続利用している。結果objectが出力fileのsnapshotを保持しないため、比較時には直列側も後段の並列出力を読み、異なる成果物を同一fileとして比較している。

### 3.2 設計

本文断片をbuild-localなfile-backed storeへ保存する。store pathは
`<doctreedir>/maatlog_body_fragments/`、recordは
`sha256(docname).json`とし、UTF-8 JSONの`docname`と`body_html`を持たせる。

- storeは`doctreedir`配下のMaatLog専用directoryとする。
- `write-started`はmaster processでstoreを空にし、今回のwriteだけの状態を開始する。
- 内部投稿の`html-page-context` handlerは、docnameから衝突しない安全なfile名を導出し、同じdirectory内の一時fileへUTF-8本文を書いた後に`os.replace()`する。
- 1 docnameは1 writerだけが担当するため、worker間で同一fileを更新しない。
- recordにはdocnameも含め、読み戻し時にhash、docname、本文型の対応を検証する。
- `project_feeds()`はmemory cacheではなくstoreから全内部投稿本文を読む。欠落recordは空本文として黙認せず、`maatlog.feed.render-failed`相当のbuild failureにする。
- `write_feeds_after_success()`は成功、既存build exception、feed生成例外のいずれでも`finally`相当でstoreを除去する。既にbuild exceptionがある場合はcleanup失敗で元例外を置き換えず、Sphinx loggerへcleanup failureを記録する。
- feed無効時は本文storeを作成せず、投稿templateへ渡す現在pageの`body_html`だけを使用する。

この方式ではenvironmentへHTMLを永続化せず、workerが単独で書くdocname単位fileだけをprocess間共有する。`parallel_write_safe=True`を維持する。

### 3.3 テスト

直列と`parallel=4`を別project、別outdir、別doctreedirへbuildする。固定した`SOURCE_DATE_EPOCH`の下で次を比較する。

- 全体Atomのbytes
- tag、category、author、month Atomのbytes
- 各内部投稿固有の本文markerが全entryへ存在すること
- `<content type="html"/>`が内部投稿に存在しないこと
- build終了後に本文storeが残らないこと

## 4. 並列代表画像

### 4.1 原因

代表画像はdoctreeのimage nodeではない。現在はpage context作成時の`image_url_for()`が`env.images`から`builder.images`へ昇格する。worker側の`builder.images`変更はmasterへ戻らないため、masterが実行する`copy_image_files()`の対象から漏れる。

### 4.2 設計

`write-started` handlerを追加し、master processで全MaatLog投稿の`image_uri`を走査する。`env.images`に登録済みの画像を`builder.images`へ事前登録してからwriteを開始する。

- 公開状態にかかわらず全投稿を対象とする。
- `html`と`dirhtml`だけで実行する。
- URL解決は引き続きBuilderのimage mappingを使い、コピー先をMaatLogが推測しない。
- `image_url_for()`はURL取得の役割を維持し、copy対象登録の正しさをpage書込順へ依存させない。

直列と並列の双方で、未公開投稿だけが参照する画像が`_images/<builder-destination>`に存在することをintegration testで固定する。

## 5. stale outputのsymlink安全性

`safe_owned_path()`はleafだけでなく、outdirからleafまでの既存path componentを順に検査する。いずれかがsymlinkなら、解決先がoutdir内外のどちらでも`maatlog.archive.output-unsafe`を送出する。

- absolute path、`.`、`..`、空segmentの現在の拒否を維持する。
- file削除前に同じ検査を行う。
- outdir自体は信頼するrootとし、その子componentだけを対象にする。
- staticな中間symlink脅威を対象とする。directory handleと`O_NOFOLLOW`を用いるOS固有の競合耐性は、cross-platformなMVP契約へ追加しない。

outdir内向きと外向きの中間directory symlinkをテストし、診断codeとリンク先file保持を検証する。通常のnested owned file削除も回帰テストする。

## 6. 公式カード画像

`maatlog-base/maatlog/components/post-card.html`は`card.image_url`がある場合だけ装飾画像を描画する。

```html
<img class="maatlog-post-card-image" src="..." alt="" />
```

- 空`alt`により、metadataだけで指定された代表画像を本文内容の代替として扱わない。
- `maatlog-default` CSSは画像の最大幅、縦横比維持、cardからのoverflow防止を定義する。
- archiveと`maatlog:post-list`の双方で同じshared componentを使う。
- 公式投稿ページへ新たな画像要素は追加しない。

acceptance testは画像付き公開投稿についてarchiveとembedded listに解決可能な`_images/`参照と空`alt`があることを検証する。

## 7. 小規模な整合修正

### 7.1 taxonomy feed順序

`DomainIndex.members`が`index.published`の走査順を保持するため、`project_feeds()`の再ソートを削除する。全体feedとtaxonomy feedのentry相対順が一致するunit testを追加し、順序契約を実行可能な形で残す。

### 7.2 package version

`src/maatlog/version.py`を設け、package metadataから取得した`PACKAGE_VERSION: str`を公開する。extension metadataとAtom generatorの双方がこの定数を参照する。distribution testで`setup(app)["version"]`、`PACKAGE_VERSION`、`importlib.metadata.version("maatlog")`の一致を検証する。

### 7.3 MyST authoring文書

`docs/authoring.rst`へ、YAML parserがboolean、number、dateへ暗黙変換した値をMaatLogは文字列化しないことを追記する。taxonomy IDなど文字列である必要がある曖昧なscalarは引用し、日時は時刻とoffsetを含むISO 8601文字列を使う例を示す。厳密型の実装は変更しない。

## 8. エラー処理と互換性

- 本文storeの初期化、書込、読込、cleanup失敗は既存のfeed render failure境界から`MaatlogBuildError`として報告する。
- 既存の公開metadata key、設定、role、directive、Theme API field、生成docname、diagnostic codeを変更しない。
- Theme API versionは`1.0`のままとする。card画像は既存optional fieldの公式template利用であり、context schema変更ではない。
- `parallel_read_safe=True`と`parallel_write_safe=True`を維持する。

## 9. 検証基準

修正完了には次をすべて必要とする。

1. 新規回帰テストが修正前の実装で意図した理由により失敗する。
2. 直列・並列の全体／taxonomy Atom bytesが独立出力先で一致する。
3. 未公開投稿専用画像が直列・並列の双方でコピーされる。
4. 中間symlink経由でリンク先fileを削除せず、`maatlog.archive.output-unsafe`になる。
5. 公式card画像が空`alt`とBuilder解決済みURIを持つ。
6. taxonomy feed順序、version一致、MyST文書例が固定される。
7. `uv run pytest -q`、Ruff format、Ruff lint、Pyrightが成功する。
8. 作業treeに対象外変更を加えない。
