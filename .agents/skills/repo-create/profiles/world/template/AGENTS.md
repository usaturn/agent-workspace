# {{repo}} の制作ルール

- このリポジトリは 1 作品（`{{kind}}`）の制作ソースを管理する。用途別の手順は [制作ガイド](docs/production.md) を参照する。Git・Issue・PR の操作は agent-workspace（AW）の規則に従い、Spec・Plan は AW の親 main worktree の `docs_draft/superpowers/` に置く。作品リポジトリに commit しない。
- 制作は AW の登録後、このリポジトリ専用の常設 studio worktree で行う。clone や別の worktree、別セッションの state を使わない。live 作業の前に対象の接続先・セッションと親 Slot を確認する。共有の `Root` 自体を変更・削除せず、対象作品用の Slot だけを管理する。曖昧なら live 作業を始めない。
- `resoloop diff`・`resoloop apply` は直接実行しない。同梱 `resonite-build` の該当手順と `resoloop init` の案内は、AW の `studio_worktree.py run` に読み替える。state の初回の登録と復旧は AW の規則に従う。既存の制作物を再 init しない。
- 同梱スキルは編集せず、選んだ CLI と同じ版を AW の `.agents/projects/resoloop.md`「同梱スキル」の方法でセッションごとに読み込む。同期の衝突を上書き・削除で解消しない。
- ローカルの検証入口は `{{verify}}`。静的・オフライン検証の成功を実機の見た目・操作・保存再利用の確認としない。
