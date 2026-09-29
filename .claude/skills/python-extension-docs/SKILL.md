---
name: python-extension-docs
description: Use when creating, reorganizing, or validating a Sphinx documentation set for an OSS Python extension (including adding its build, reference, and link checks to CI) — a multi-page structure chosen by reader purpose and project scale, delegating each page to rst-writer. 単一の .rst ページの作成・編集は rst-writer を使う。
---

# Python 拡張向け Sphinx 文書群

OSS の Python 拡張・プラグイン向けに、対象調査 → ページ構成 → 執筆委譲 → 品質検証を一つの流れで進める。
ワークフロー・ページ記録・委譲要求の定義元は [references/workflow.md](references/workflow.md) である。各 Phase の判断基準の定義元は下表の reference であり、本ファイルの「委譲入力」「不足情報と停止」はその要約である。食い違えば reference に従う。

## 使う場面 / 使わない場面

- Sphinx 文書群の新規作成・再構成: 本スキル。
- 単一 `.rst` ページの作成・編集: OSS 対象なら `profile: oss-python-extension` を明示して rst-writer へ案内し、本スキルのワークフローは実行しない。
- MyST（`.md`）ページの作成・編集は対象外。既存 MyST ページは変換せず保持する。

## 進め方

Phase 0〜4 を順に進め、各 Phase で右列の reference を読んでから判断する。

| Phase | やること | 読む reference |
|---|---|---|
| 0 起動と振り分け | 文書群か単一ページかを判定し、明示値を記録する | [workflow.md](references/workflow.md)「Phase 0」 |
| 1 対象調査 | 公開インターフェース・環境・Sphinx 条件・読者を確認し、事実と不足情報を分ける | [workflow.md](references/workflow.md)「Phase 1」、[sphinx.md](references/sphinx.md)「公開インターフェースの棚卸し」「記法と最小対応 Sphinx」 |
| 2 ページ構成と検証計画 | 規模判定 → 候補列挙 → ページ記録（`decision` と理由）、検証計画 | [structure.md](references/structure.md)、[page-types.md](references/page-types.md)、[workflow.md](references/workflow.md)「Phase 2」、[validation.md](references/validation.md)「3つの検査の分離」 |
| 3 執筆委譲 | `adopt` ページごとに rst-writer へ委譲する | [workflow.md](references/workflow.md)「Phase 3」、[page-types.md](references/page-types.md)「委譲時に添える文脈」、[sphinx.md](references/sphinx.md)「Sphinx 機能・拡張の選択」「サンプルコードの管理」「RST と MyST の境界」 |
| 4 品質検証と集約 | ページ別の状態（`generated` / `blocked` / `unverified`）、文書群の3検査、残作業を報告する | [workflow.md](references/workflow.md)「Phase 4」、[validation.md](references/validation.md) |

## 委譲入力

必須: `profile: oss-python-extension`、`document_type`、`target_path`、`language`。
任意（確認済みの場合だけ渡す）: `audience`、`package_name`。
確認できた Sphinx 下限と根拠は、委譲入力を増やさず委譲本文に自然言語で添える。
委譲は、rst-writer を1回以上読み込み、最初のページを書く前に `adopt` ページごとの委譲要求を含む構成提案を保存し（ページごとに rst-writer を呼び出す場合は各呼び出しの入力でもよい）、ページごとに rst-writer の手順を適用したときに成立する。Skill の呼び出しはページごとでなくてよい。成立条件の定義元は [workflow.md](references/workflow.md)「Phase 3」である。

`document_type` の取り得る値と委譲入力の定義元は rst-writer の `references/profile-interface.md`・`references/document-types.md` である。単一ページの書き方は rst-writer が所有し、本スキルは複製しない。独自の文書種別・入力名・runtime API/CLI は追加しない。

## 不足情報と停止

- 必須値の不足・空値・明示値の矛盾、対象の出力先未確定、公開 API の根拠不足は、生成・委譲へ進まず不足情報として報告する。値や人間の承認を捏造しない。
- rst-writer 未導入または OSS profile 利用不可では、構成提案を保存してページ生成を `blocked` とする。旧 MaatLog profile で代用しない。

## 評価

- [evals/interface.json](evals/interface.json): 入口の振る舞い（明示値、情報不足、OSS profile 未導入、単一 RST 編集）。
- [evals/structure.json](evals/structure.json): 規模別のページ構成と採否の判断。
- [evals/sphinx.json](evals/sphinx.json): 公開インターフェースの棚卸し、Sphinx 条件、検証方針。
- [evals/integration.json](evals/integration.json): 小・中・大規模の架空 OSS で skill なし/ありを比較する統合評価。
- 実測の記録（実行条件、ケース別結果、Sphinx 検証、証跡）は [evals/validation.md](evals/validation.md)。
