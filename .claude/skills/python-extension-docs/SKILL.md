---
name: python-extension-docs
description: Use when creating or reorganizing a Sphinx documentation set for an OSS Python extension — a multi-page structure chosen by reader purpose and project scale, delegating each page to rst-writer. 単一の .rst ページの作成・編集は rst-writer を使う。
---

# Python 拡張向け Sphinx 文書群

OSS の Python 拡張・プラグイン向けに、対象プロジェクトの調査からページ一覧・執筆依頼・検証結果へ進む。
ワークフロー・ページ記録・委譲要求の正本は [references/workflow.md](references/workflow.md)。

## 使う場面 / 使わない場面

- Sphinx 文書群の新規作成・再構成: 本スキル。
- 単一 `.rst` ページの作成・編集: OSS 対象なら `profile: oss-python-extension` を明示して rst-writer へ案内し、本スキルのワークフローは実行しない。

## 進め方

[references/workflow.md](references/workflow.md) の Phase 0〜4 に従う。

1. 対象プロジェクトを調査し、確認できた事実と不足情報を出す（存在しないファイルは要求しない）。
2. 読者の目的と規模に合わせてページ記録（`target_path`・`document_type`・`language`・`audience`・`purpose`・`rationale`・`decision`）を作り、検証計画を出す。
3. `adopt` ページごとに rst-writer へ委譲要求を組み立てる。
4. ページ別の状態（`generated` / `blocked` / `unverified`）と警告・残作業を集約して報告する。

## 委譲入力

必須: `profile: oss-python-extension`、`document_type`、`target_path`、`language`。
任意（確認済みの場合だけ渡す）: `audience`、`package_name`。
確認できた Sphinx 下限と根拠は、委譲入力を増やさず委譲本文に自然言語で添える。

`document_type` の取り得る値と単一ページの書き方の正本は rst-writer の `references/profile-interface.md`・`references/document-types.md` である。独自の文書種別・入力名・runtime API/CLI は追加しない。

## 不足情報と停止

- 必須値の不足・空値・明示値の矛盾、対象の出力先未確定、公開 API の根拠不足は、生成・委譲へ進まず不足情報として報告する。値や人間の承認を捏造しない。
- rst-writer 未導入または OSS profile 利用不可では、構成提案を保存してページ生成を `blocked` とする。旧 MaatLog profile で代用しない。

## 評価

振る舞い評価の入力は `evals/interface.json`。明示的な出力先と言語、情報不足、OSS profile 未導入、単一 RST 編集の4シナリオを定義し、入力の勝手な書き換えと未対応 profile の使用を検出する。
