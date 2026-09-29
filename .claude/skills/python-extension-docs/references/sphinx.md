# Sphinx 環境・公開インターフェース・サンプル管理の方針

`python-extension-docs` が文書群レベルで「対象プロジェクトの公開インターフェースの棚卸し」「Sphinx 機能と記法の選択」「サンプルコード管理」「RST と MyST の境界」を決めるときの判断基準を定義する。`workflow.md` の Phase 1（調査）から Phase 3（執筆依頼）で参照する。

単一ページ内での記法選択・fallback は rst-writer の `references/sphinx-semantic-markup.md`、環境確認順と停止条件は同 `references/profiles/oss-python-extension.md`、RST 構造・言語別の段階を含む lint は同 `references/rst-core-style-guide.md` に定義されている。本ファイルはそれらの手順・表を複製せず、文書群として決めるべきことだけを書く。

## 公開インターフェースの棚卸し

Phase 1 の調査で、次を公開インターフェースとして列挙する。Configuration・Directive・Role・Python API に加えて、公開されていれば CLI と Event / Hook も対象とする。

- `conf.py` 設定値: `setup()` 内の `add_config_value` 呼び出しを根拠にする。型・既定値・例は実装から確認し、確認できない項目は「未確認」と記録して推測しない。
- directive / role: `setup()` の `add_directive` / `add_role`、定義クラス・関数の位置を根拠にする。
- 公開 Python API: `__all__`、公開モジュール、entry_points、利用者が呼ぶ `setup(app)` 等を根拠にする。
- CLI: entry_points、`__main__`、同梱スクリプト。公開されていなければ「公開 CLI なし」と記録する。
- event / hook: `app.connect(...)` で受け付ける event 名やプロジェクトが定義する hook API。標準 domain に event 専用の意味的記法がない点に留意する。

棚卸しの各要素について対応する document_type を記録する: 設定値は `configuration-reference`、directive は `directive-reference`、role は `role-reference`、Python API は `api-reference`。CLI・event・hook は公開形態に応じた種別へ対応づけ、根拠をページ記録の `rationale` に書く。対応先が決まらない要素は不足情報として残す。

新規の設定名を提案する場合は、他の拡張との衝突を避けるため拡張名を prefix とする命名を推奨する（例: `myextension_enabled`）。既存の公開 API・設定名の改名は提案しない。

## Sphinx 機能・拡張の選択

doc set が必要とする `extensions` は目的ごとに選び、全拡張を一律に有効化しない。推奨・不採用の理由を計画に記録する。

- `sphinx.ext.autodoc` / `sphinx.ext.autosummary`: API Reference（`api-reference` ページ）の生成に限定して提案する。概要・Quick Start・ガイド等の自動生成には使わない。
- `sphinx.ext.napoleon`: 対象コードが Google / NumPy スタイルの docstring を使っている、または使う方針が確認できた場合だけ選ぶ。
- `sphinx.ext.intersphinx`: 外部プロジェクト（Sphinx・Python 本体・依存ライブラリ等）への参照が必要で、対象 inventory が取得できる場合に選ぶ。
- `sphinx.ext.viewcode`: 対象コードが import 可能でソース表示を提供したい場合に選ぶ。
- 対象プロジェクトの既存 `extensions` とローカル拡張を尊重し、必要のない追加・置き換えをしない。

委譲の前提条件: rst-writer の `oss-python-extension` profile は Sphinx 9.1.0 以上を前提とし、`needs_sphinx`・依存の Sphinx 制約に宣言された下限のいずれかが 9.1 未満の場合、または実行中の Sphinx が 9.1 未満の場合は writer が停止する。下限の宣言がなく実行中の Sphinx が 9.1 以上なら委譲可能である。委譲前にこの条件を確認し、満たさないページは `workflow.md` の規則どおり構成提案を保存して `blocked` とする。確認できた下限と根拠は委譲本文に自然言語で添える。委譲入力名は増やさない。

## 記法と最小対応 Sphinx

文書群が前提にできる記法は、対象の最小対応 Sphinx と有効化する extensions で決まる。

- 最小対応 Sphinx は `needs_sphinx` または依存制約から確認した下限であり、未確認なら推定しない。
- `confval` とその options（`:type:`・`:default:` 等）、RST/Python domain、`versionadded`・`versionchanged`・`deprecated` は対象環境で使えることを確認する。使えないと判明した記法は、互換な記法（見出し・フィールドリスト・literal 等）で情報を保持する方針を計画と委譲本文に記録する。委譲が Sphinx 前提条件で `blocked` となる場合も、この方針は構成提案・計画の残作業に記録する（下限引き上げ後の再委譲や、対象プロジェクトが別手段で文書化する場合の入力になる）。
- 版番号・型・既定値を裏付けなしに書かない。版履歴は対象の実履歴（changelog・release notes・tag 等）が確認できる場合だけ書く。
- ページ内で具体的にどの role/directive を使いどう fallback するかは rst-writer の `references/sphinx-semantic-markup.md` に従う。本ガイドが決めるのは「文書群が前提にしてよい環境条件の確認」と「使えない場合の情報保持方針」までである。

## サンプルコードの管理

- `literalinclude` は実在する共有サンプルを対象にする。`docs/snippets/` や対象プロジェクトの既存の例ファイル・テスト用コードなど、文書とコードで二重管理しない場所にサンプル本体を置く。
- 委譲本文と計画には、包含元 RST から解決可能な相対パスと、必要な行・領域の参照（`:lines:`・`:start-at:` 等）を明記する。
- 対象ファイルの不存在・パス未解決・参照領域の不確実さは不足情報として報告する。推測したパスや空のサンプルファイルを作らない。
- サンプルの新規配置・生成は文書群計画の残作業として管理し、writer の単一ページ作業に含めない（writer が変更するのは `target_path` の1ファイルのみ）。

## RST と MyST の境界

- 本スキルが新規作成するページは RST とし、rst-writer へ委譲する。
- 既存の MyST（`.md`）ページは保持し、RST へ変換しない。MyST ページの作成・編集を rst-writer へ委譲しない（rst-writer は単一 `.rst` 専用）。
- 対象プロジェクトが Markdown ページを必要とする場合、既存の記法・生成手段（`myst-parser` の導入有無・`.md` の既存構成）を確認して計画と残作業に記録する。
- 記法統一のための変換や `myst-parser` 等の依存追加は行わない。必要と判断した場合は提案として記録し、実行は対象プロジェクト側の判断に委ねる。
