# ページ種別: 目的・採用条件・導線

rst-writer `document-types.md` の OSS 14種それぞれについて、目的（そのページで読者ができるようになること）・採用/統合/省略の条件・index/toctree 上の導線を定める。
文書群の規模判定と規模別の標準ページ集合の定義元は [structure.md](structure.md)、ページ記録フォーマットと委譲の流れの定義元は [workflow.md](workflow.md) である。規模別の既定を含む各種別の採用条件の定義元は本ファイルであり、structure.md の採用条件はその要約である。RST の書き方・semantic markup・template の選択は rst-writer が所有し、本ファイルは複製しない。

## 種別ごとの目的と条件

| document_type | 目的（読者ができるようになること） | 採用条件 / 統合・省略の目安 | index/toctree 上の位置 |
|---|---|---|---|
| `landing-page` | 文書群の入口。対象の概要と各層への導線 | 常に `adopt`（master doc）。小規模では Install・最小動作確認・使い方の節を収容 | root。採用ページを toctree に列挙 |
| `installation` | 前提条件の確認と導入手順の完了 | 小規模は index へ `integrate` が既定。前提条件が複数・導入経路が複数ある場合は独立採用 | getting-started 層の先頭 |
| `quickstart` | 最小の成功結果（動作確認）を得て次に進む先を知る | 成功結果と次の参照先（guide/usage・configuration 等）を必須内容とする。小規模は index へ `integrate` してよいが導線は維持 | installation の直後または index 内 |
| `tutorial` | 順を追って学習を完了する | 初めて使う読者が主で段階的学習が必要な場合のみ。学習ステップを構成できない場合は `omit` | getting-started 層 |
| `how-to` | 特定の問題・タスクを解決する | タスク数が少なければ usage/guide ページ内の節へ `integrate`、増えたら `how-to/` 群として分割 | guide 層または独立群 |
| `explanation` | 概念・設計・背景を理解する | 概念の理解が利用判断に必要な場合のみ採用 | guide 層 |
| `configuration-reference` | 設定値の名前・型・デフォルト・説明・例を正確に確認する | conf 値・オプションが存在する場合に採用。委譲本文に上記5項目を必要情報として明記する。設定がない拡張では `omit` | configuration 層 / reference 層 |
| `directive-reference` | directive の構文・オプション・出力を確認する | 対象が directive を提供する場合に採用 | reference 層 |
| `role-reference` | role の構文・用途を確認する | 対象が role を提供する場合に採用 | reference 層 |
| `api-reference` | 公開 Python API の正確な仕様を確認する | 公開 API がある場合に採用。数項目程度なら usage 等のページ内節への `integrate` も許容する。定義ブロックの生成方式（autodoc/autosummary・手書き `py` directive・fallback）は rst-writer の api-reference template に従い、autodoc を新たに有効化しない。Guide/Usage の代替にしない | reference 層 |
| `troubleshooting` | 既知の問題と対処法を確認する | 既知問題と対処法が実在する場合のみ採用。空ページ禁止 | 末尾層。重大な問題は quickstart 等から到達可能に |
| `limitations` | 仕様上の制約・非対応事項を確認する | 制約が実在する場合のみ採用。重大な制約は quickstart 等の必要な場所から到達可能にする | 末尾層 |
| `migration` | 破壊的変更をまたぐ移行手順を得る | 移行要件（破壊的変更の履歴または予告）がある場合のみ採用 | 末尾層 |
| `changelog` | 変更履歴を確認する | 既存の変更履歴がある場合に採用。既存形式（CHANGELOG・HISTORY・タグ等）への参照を優先し、履歴本文を複製しない | 末尾層 |

## 「Guide/Usage」と document_type の対応付け

Issue やユーザ依頼に出る「Guide」「Usage」は概念的な層名であり、rst-writer の document_type には対応する種別がない。ページ記録の `document_type` は14種のいずれかを使い、内容に応じて対応付ける:

- 手順・タスク中心の内容 → `how-to`
- 概念・背景・設計の説明 → `explanation`
- 順次進める学習内容 → `tutorial`
- 1ページに複数の目的を収容する小規模構成では、そのページの主要目的に対応する種別を `document_type` に選び、収容する他の目的は候補ページ側の `integrate` 記録で表す。`usage`/`guide` といった未定義の種別名を作らない。
- CLI（コマンドラインインターフェース）の使い方・オプション説明 → 専用の document_type は作らず、内容に応じて `how-to`・`explanation` 等の既存種別へ収容する
- 開発者向けページ（貢献手順 contributing・内部設計 internals）→ 専用の document_type は作らず、内容に応じて `how-to`・`explanation` 等の既存種別へ収容する。貢献・保守の導線がある場合に採用し、development 層に置く

## index/toctree の導線ルール

- 採用した全ページは `landing-page`（index）から toctree 経由で到達可能にする。どの層（getting-started / guide / configuration / reference / development / 末尾）に置くかは種別表の位置に従う。開発者向けページ（contributing / internals）は対応付け節の規定に従い development 層に置く。
- toctree への登録・doc set 全体の build 統合は rst-writer の仕様外（writer は `target_path` の1ファイルのみを変更する）。ページ記録と検証計画では「残作業」として管理し、未登録のまま完了と報告しない（workflow.md Phase 2/4 の既存ルール）。
- `troubleshooting` / `limitations` / `migration` / `changelog` は該当条件を満たさない場合 `omit` とし、空ページを生成しない。既存資料への参照が有用な場合は、index や関連ページの本文に含める指示を委譲本文に添える。
- 重大な制約・既知問題は、`quickstart`（またはそれを収容した index）等の必要な場所から到達可能にする。`omit` した `limitations` の重大な制約が残る場合は、収容先ページへの記載を委譲本文で指示する。

## 委譲時に添える文脈

rst-writer への委譲要求では、workflow.md の必須4値に加えて各種別に必要な文脈を本文に添える:

- `quickstart`: 最小の成功結果の定義（何が動けば成功か）と次の参照先
- `configuration-reference`: 名前・型・デフォルト・説明・例を含める指定
- `api-reference`: 対象の公開 API 一覧（モジュール/シンボル）と、guide の代替ではない旨
- `troubleshooting` / `limitations` / `migration`: 採用根拠となった実在の問題・制約・移行要件
- `changelog`: 既存の変更履歴の場所と形式
- `integrate` で他ページへ収容する内容: 収容する内容に対応する種別の採用条件・必要文脈（生成方式・要件・成功結果など）を、収容先ページの委譲本文へ明記する
