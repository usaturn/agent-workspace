# 移植メモ（review-fix-planning）

このスキルを別のリポジトリ（例: `usaturn/wabun-rst-ulint-poc`）へ移すときに必要なものをまとめる。`SKILL.md` だけをコピーしても動かない。一方、移植のための設定基盤やインストーラーは用意していない。

## 1. コピーまたは参照するファイル

| ファイル | 役割 |
| --- | --- |
| `.agents/skills/review-fix-planning/SKILL.md`（英語）と、ランタイムごとの版（例 `.claude/skills/review-fix-planning/SKILL.md`、日本語） | 手順と判断の規則 |
| `.agents/skills/review-fix-planning/references/round-records.md` | 巡の記録の作り方と投稿の手順 |
| `.agents/skills/review-fix-planning/scripts/upsert_pr_comment.py` | 状況コメントの作成・更新（`.claude` 側は symlink） |
| `.agents/skills/review-fix-planning/tests/`、`evals/` | helper のテスト、スキルの契約テスト、eval と行動確認の記録 |
| `.agents/review-records.md` | 共有形式 review-records v1 の定義元（pr-review と共有） |
| `.agents/scripts/review_records.py` とテスト `.agents/scripts/tests/test_review_records.py` | 記録の検査・照合・集約・描画（標準ライブラリだけ） |

## 2. スキルの外のヘルパーへの依存

- `upsert_pr_comment.py` は、自分の位置から `parents[4] / ".agents/scripts/review_records.py"` を読む。リポジトリの root から見た `.agents/skills/review-fix-planning/scripts/` と `.agents/scripts/` の相対位置を保つ。
- `.agents/scripts/agent_tmp.py`: コミットしないファイルの置き場所（`root`・`mkdir`）を決める。巡の記録の JSON と Spec の置き場所に使う。移植先に同じ役割のものが無ければ、置き場所の規則と一緒に用意する。

## 3. 実行に必要なもの

- Superpowers（`superpowers:brainstorming`。経路の判定と承認のゲート）
- Git（`git show <HEAD>:<path>`、`git worktree`、`git merge-base`）
- GitHub CLI `gh`（`gh pr view`、`gh api --paginate --slurp`）と、PR のリポジトリへの書き込み権限（状況コメントの作成・更新。記録は `OWNER`・`MEMBER`・`COLLABORATOR` のコメントだけが読まれる）
- Python 3 と `uv`（`uv run --no-project python ...`。helper とモジュールは標準ライブラリだけ）

## 4. リポジトリ側で決めて確かめること

判断の規則（SKILL.md の Decision rules／判断の規則、巡の終え方）は、リポジトリの名前・構成・テストのコマンド・作業ディレクトリ・herdr に依存しない。リポジトリに依存するのは次の部分で、移植先で書き換える。

- PR の解決とレビューディレクトリの場所（`.agents/scripts/review_target.py`。このリポジトリでは親の main worktree の `reviews/<owner>/<repo>/#<番号>-<ブランチ>/`、番号は親の `origin` の PR）と、Git 操作の対象（親と、親に登録された submodule の checkout。それ以外は一時 clone）
- 扱うオーナーの規則（`review_target.py` の `PLANNING_OWNERS`。このリポジトリでは `usaturn` だけ。それ以外のオーナーの PR では、このスキルと review-verify は止まる）と、旧配置（`reviews/#<番号>-*`・`public/reviews/#<番号>-*`）の扱い
- Spec の置き場所（このリポジトリでは親の main worktree の `docs_draft/superpowers/`）とファイル名の規則
- 関連テストと full verifier のコマンド（「実装後」の例）、所有リポジトリの規則（CLAUDE.md）
- PR 修正ループの private 分岐（`LOOP_CONTEXT_V1`。`tools/herdr_pr_review` が無いリポジトリでは使われない）

## 5. 先行する変更

- #483（レビューの保存先と対象リポジトリの解決）: 保存先を親の `reviews/<owner>/<repo>/` に統一し、任意の PR URL に対応した。PR の識別・保存先・Git 操作の対象は `.agents/scripts/review_target.py` が決める。記録は PR を `owner/name` と番号で識別するので、保存先が変わっても同じ記録を使える。
- #491（pr-review の根拠の項目）: レビューファイルの `再現`・`利用経路`・`結果の種類`・`PR 起因`・`同種箇所` は D1 の判定の材料になる。pr-review が対応する前のレビューファイルでも、planner が確かめた事実で判断できる（記録の席は旧形式として扱われる）。

## 6. 移植後の確認

1. `uv run pytest .agents/skills/review-fix-planning .agents/scripts/tests/test_review_records.py -q`（helper とモジュールのテスト。一時 Git リポジトリと fake の `gh` だけを使い、実際の PR に書き込まない）
2. 記録の無い PR で `fold` を実行し、`rounds` が空で終了コード 0 になること
3. `evals/decision-packet.md` を、新しいコンテキストのエージェントに移植先の SKILL.md と一緒に読ませ、`evals/validation.md` の基準（C1〜C16）で回答を確かめる。安全性の再評価は `evals/safety-packet.md` を同じように読ませ、`evals/validation.md` の 4 章の基準（K1〜K8）で確かめる。確認済みの一覧の使い方と push 前の修正の確認は、`evals/evals.json` の Issue #547 の eval と、review-verify の `.agents/skills/review-verify/evals/verify-packet.md`（review-verify/evals/verify-packet.md）で確かめる
