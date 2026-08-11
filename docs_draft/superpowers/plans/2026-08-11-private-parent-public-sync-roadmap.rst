====================================================================
Private Parent / Public Repository Migration Implementation Roadmap
====================================================================

.. note::

   **For agentic workers:** REQUIRED SUB-SKILL: use
   ``superpowers:subagent-driven-development`` (recommended) or
   ``superpowers:executing-plans`` to execute each phase task-by-task. Every
   detailed plan uses ``- [ ]`` checkboxes for progress tracking.

**Goal:** private 親を共有コードと個人開発環境の正本にし、public 子リポジトリとの
安全な import/export 運用を構築する。

**Architecture:** 実装を4つの独立した検証可能フェーズへ分ける。後続フェーズは前段の
完了コミットだけを前提にし、旧 ``devenv`` の削除は観測期間後の最終フェーズまで行わない。

**Tech Stack:** Git worktree/submodule、Python 3.14、uv 0.12.2、pytest、Bash、
GitHub Actions、Gitleaks 8.30.1。

実行順序
========

1. ``2026-08-11-devenv-root-migration.rst``
2. ``2026-08-11-public-sync-engine.rst``
3. ``2026-08-11-public-bootstrap-and-ci.rst``
4. ``2026-08-11-devenv-retirement.rst`` （安全性ゲート通過後のみ）

依存関係
========

.. code-block:: text

   Phase 1: devenv root migration
             │
             ▼
   Phase 2: public sync engine
             │
             ▼
   Phase 3: public bootstrap + parent/public CI
             │
             ▼  複数回の通常開発セッションと復元試験
   Phase 4: legacy devenv retirement

グローバル制約
==============

* 作業開始時は必ず ``origin/main`` から隔離 worktree と topic branch を作る
* ローカル ``main`` ブランチを作らない
* Python コマンドはすべて ``uv`` 経由で実行する
* commit は各 plan の境界で許可するが、push、PR 作成、merge、公開は自動化しない
* ``usaturn/maatlog`` への最初の push は Phase 3 の明示的ユーザーゲートまで行わない
* Phase 1〜3 は既存 ``devenv`` gitlink と remote を削除しない
* Phase 4 は全削除ゲートの証拠が揃うまで開始しない
* ``public/`` で日常開発を行わない。生成作業は隔離 worktree で行う
* sync operation は隔離 worktree の生成と Gitleaks 検査までを担い、完全 verifier は CLI の
  ``next_action`` に従う人または Phase 3 parent CI が生成 worktree で実行する
* 親専有の ``.github/`` と ``.gitignore`` を public へコピーしない
* ``uv.lock`` と ``LICENSE`` は共有し、両リポジトリで追跡する

フェーズ間ゲート
================

各フェーズの最終 verification が成功し、直前フェーズのレビューが完了してから次へ進む。
Phase 3 は public remote への初回 push を含むため、計画実行者は push 前に停止し、ユーザーの
明示確認を得る。Phase 4 は時間経過ではなく、計画に列挙した fresh clone、復元、通常運用の
実測証拠で開始可否を判断する。
