# 子 Spec 06: Builder・診断・統合品質

## 1. 目的

Builder ごとの保証範囲、診断形式、増分・並列ビルド、テスト matrix、MVP 受入シナリオを固定する。個別子 Spec の局所テストだけでは検出できない統合不整合を防ぐ。

## 2. Builder matrix

| Builder class | 投稿本文 | MaatLog role | archive/list/theme | Atom・HTML metadata |
|---|---:|---:|---:|---:|
| `html` | 保証 | 保証 | 保証 | 保証 |
| `dirhtml` | 保証 | 保証 | 保証 | 保証 |
| 非 HTML Builder | 保証 | post は link、分類は inline label | 保証しない | 無効 |
| その他 HTML 系 Builder | 保証 | post は link、分類は inline label | 無効 | 無効 |

非 HTML Builder の代表 test 対象は `text` と `latex` とする。Python 環境に TeX toolchain がなくても LaTeX source 生成完了までを検証し、PDF toolchain を MaatLog の依存にしない。

その他 HTML 系 Builder を検出した場合は `maatlog.builder.partial-support` を1回警告し、archive、Theme API validation、feed、MaatLog HTML metadata injection をすべて無効にする。部分的な archive や feed を生成しない。

## 3. Sphinx 機能との共存

統合 fixture は次を同一 project で使用する。

- 通常 `.rst` 文書
- 通常 `.md` 文書
- reST 投稿
- MyST 投稿
- Python module と autodoc page
- Python domain role
- `:doc:`、`:ref:`、`:py:obj:`、MaatLog roles
- toctree と orphan page

MaatLog は通常 document title、search indexing、toctree、Pygments、image node、autodoc、intersphinx の挙動を置換しない。MaatLog を無効にした baseline と通常文書の doctree 意味が一致することを regression test する。

検索は Sphinx HTML Builder の標準静的検索をそのまま有効にする。投稿 source page は通常文書と同じ検索 index へ入り、MaatLog は独自 index、検索 UI、日本語 tokenizer を追加しない。`html_search_language` など利用者の Sphinx 検索設定を上書きしない。生成 archive page は `html-collect-pages` により Sphinx が収集できる page として渡すが、分類 metadata を独自検索 field として追加しない。

## 4. 診断契約

診断の人間可読形式は次を基準とする。

```text
<source>:<line>: ERROR: [maatlog.<code>] <summary>; field=<name>; value=<repr>; expected=<condition>
```

### 4.1 必須属性

- 安定 code
- severity
- source path と可能な限り正確な line
- 修正対象 field／config／theme item
- 問題値の安全な表現
- 期待条件
- 複数 source が関係する場合は全 location

secret を受け取る公開設定はないが、URL の userinfo は診断へ出す前に redact する。長い excerpt や body を診断へ全文出力しない。

### 4.2 failure policy

次は `-W` に依存せず `MaatlogBuildError` で失敗する。

- 公開対象を一意に決められない metadata／datetime
- schema、slug、分類、画像、URL の必須契約違反
- slug 重複
- Domain merge conflict
- generated docname／output path conflict
- feed 前提・XML・安全性違反
- Theme API 不整合

missing cross-reference と対応外 Builder は Sphinx warning とし、Sphinx の通常の `-W` policy に従う。

### 4.3 aggregation

独立した metadata／slug／分類／画像／theme contract error は可能な限り1回の読込で収集し、決定論的に `source path, line, code` 順で報告する。unsafe output や内部 merge conflict など継続が危険なエラーは即時停止してよい。

## 5. test levels

### 5.1 unit

- metadata scalar／sequence 正規化
- ID、URL、docname、timezone validation
- DST の ambiguous／nonexistent local time
- 4公開状態と境界
- sort、filter、pagination、newer／older
- feed URL と XML projection
- manifest version comparison
- diagnostic formatting

offset なし日時が DST fold／gap に入る場合は推測せず `maatlog.datetime.invalid` とする。

### 5.2 parser parity contract

同じ意味を持つ reST と MyST の parameterized fixture を用意し、次の完全一致を検証する。

- `Post` の全 field
- source-independent な診断 code と field
- publication status
- taxonomy membership
- archive/filter result
- Atom entry の意味内容

### 5.3 Sphinx integration

Sphinx の test application fixture または公開 testing support で次を build する。

- clean `html`
- clean `dirhtml`
- clean `text`
- LaTeX source
- warning-as-error
- parallel `html -j auto`
- parallel `dirhtml -j auto`

HTML は DOM parser、Atom は namespace-aware XML parser で意味を検証し、whitespace や属性順だけに依存する巨大 snapshot を避ける。

### 5.4 incremental scenarios

同じ output／doctree directory を使い、順番に次を実行する。

1. 投稿追加
2. metadata と本文変更
3. slug 変更
4. 分類変更
5. 公開境界を `SOURCE_DATE_EPOCH` で移動
6. page size 変更
7. 投稿削除
8. 代表画像変更・削除
9. theme 変更
10. feed taxonomy 変更

各 step で Domain、inventory、archive、navigation、feed、stale owned output を clean build と比較する。

### 5.5 theme contract

fixture は最低4件とする。

- `maatlog-base` 継承 theme
- standalone compliant theme
- incompatible major theme
- required template／block 欠落 theme

第三者 theme fixture は別 Python package と Sphinx 標準 theme registration を使い、MaatLog 内部 import に依存させない。

## 6. 元仕様の end-to-end 受入シナリオ

### A1 入力形式同等性

同義の reST／MyST 投稿が公開判定、分類、card、archive、Atom で同値になる。

### A2 文書共存

通常文書、投稿、autodoc page を同じ source tree と build で処理できる。

### A3 非公開除外

下書き、未来日付、終了境界到達済み投稿が all／taxonomy archive、directive、sidebar count、newer／older、Atom に存在しない。

### A4 診断

duplicate slug と各 metadata schema 違反が source、line、field、期待条件を示して失敗する。

### A5 4分類

tag、category、author、month の role、archive、sidebar から対象投稿へ到達できる。

### A6 Atom

全体および4分類 feed が公開対象だけを含み、Atom namespace、absolute URL、canonical／external 規則を満たす。

### A7 相互参照

通常文書、Python API 文書、投稿の相互リンクと5種類の MaatLog role が Sphinx の参照解決を通る。

### A8 対応 Builder

`html` と `dirhtml` で投稿、archive、pagination、metadata、feed の URI が各 Builder 規則へ一致する。

### A9 既定 theme

`html_theme = "maatlog-default"` だけで投稿、一覧、archive、sidebar、newer／older を表示できる。

### A10 第三者 theme

標準登録された `maatlog-base` 継承 package が template、block、CSS property を上書きできる。

### A11 Theme API 診断

非互換 version、manifest、template、block の各不足が theme 名、不足契約、core／theme version を示す。

### A12 非 HTML Builder

`text` と LaTeX source build が HTML template、feed、CSS、JavaScript を要求せず、投稿本文、通常参照、投稿 role を処理する。

## 7. 品質 gate

実装完了には次をすべて必要とする。

- formatter／lint／type check が成功する。
- unit、parity、integration、incremental、theme、A1〜A12 が成功する。
- 最低依存版と最新安定版が成功する。
- serial と parallel の意味出力が一致する。
- build log に unexpected warning がない。
- package wheel に2テーマ、template、CSS、manifest が含まれる。
- source distribution から install した隔離環境でも同じ test project を build できる。

coverage percentage 単独を完成条件にせず、公開契約と分岐の scenario coverage を優先する。

## 8. 性能と決定性

- 投稿索引構築は投稿数に対して概ね線形、sort は `O(n log n)` とする。
- archive ごとに全投稿を無制限再走査する構造を避け、taxonomy index を使う。
- serial／parallel、hash seed、source 読込順が変わっても公開順と XML bytes を安定させる。
- Go 製 SSG と同等の build time や固定の性能数値は保証しない。

## 9. リリース互換性

公開 metadata key、設定、role、directive、Theme API major、生成 docname 規則、diagnostic code は互換性管理対象である。0.x の間も Spec からの破壊的逸脱は changelog と migration note なしに行わない。

依存上限を固定しない方針のため、Sphinx または MyST Parser の新 major 公開時は最新 CI job を一時的に failure 許容せず、互換性を確認してから対応済み範囲を表明する。private API への依存で上限なしを実現しない。

## 10. 完成条件

A1〜A12 と品質 gate がすべて成功し、親 Spec の非目標を新たな必須依存や公開 API として持ち込んでいないことをレビューで確認した時点で MaatLog MVP を受け入れる。
