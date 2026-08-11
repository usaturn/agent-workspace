---
name: main-review
description: Use when the user explicitly requests main-review, or requests a persistent Japanese review document under docs/reviews for committed local branch changes only, compared with local main
---

# Local Main Review

## 規約

- ローカル Git だけで現在ブランチの **commit 済み変更**をローカル `main` と比較する。レビュー対象は `main...HEAD` だけである。
- staged・unstaged・untracked はレビュー対象外とし、内容・patch・ファイル名をレビュー判断に使わない。存在状況だけを作業ツリー欄へ記録する。
- GitHub PR、`gh`、PR メタデータを要求・取得しない。
- プロダクトコード、テスト、設定を編集しない。レビュー結果だけを保存する。
- レビューは日本語で記述し、差分が顕在化させる場合を除く差分外の既存問題、好み、根拠のない推測は指摘しない。
- 重大で実行可能な問題を優先し、確信できない候補は無理に指摘しない。
- **境界:** staged・unstaged・untracked のレビューや、レビューを伴わない `main` への merge はこのスキルの対象外である。明示的に未コミット変更も含めるよう求められても、対象を拡張せず境界を報告する。

## ローカル Git による対象確定

開始前に次を確認する。

1. `git rev-parse --show-toplevel` で Git worktree であることを確認する。
2. `git rev-parse --verify --quiet refs/heads/main^{commit}` で**ローカル** `main` が解決できることを確認する。失敗時は停止し、fetch や別の基準 ref を推測しない。
3. `git symbolic-ref --quiet --short HEAD` で現在ブランチ名を得る。失敗は detached HEAD である。**REQUIRED: detached HEAD を明示して停止し、比較する branch/ref の選択はユーザー確認を得るまで行わない。**
4. 実行中のモデル識別子を**ランタイム情報から**確定する。識別後に既存の `docs/reviews/` があれば、その表記との綴り合わせだけに使う。**REQUIRED: ランタイム情報からモデル名を確定できない場合は停止し、過去レビュー名から推測したファイル名で保存しない。**
5. `git merge-base main HEAD` で `main...HEAD` の基点を確定する。

現在ブランチが `main` でもレビューを続ける。`main...HEAD` が空なら「commit 済み変更なし」として指摘なしのレビュー文書を作る。dirty な作業ツリーがあっても、それを代替のレビュー対象にしない。

## 差分収集

commit 済み差分だけを NUL-safe な形式を優先して収集する。

```bash
git diff --name-status -z main...HEAD
git diff --no-ext-diff --binary main...HEAD
```

- committed manifest は `main...HEAD` の path と rename 元・先だけで構成する。削除・rename・copy・mode 変更・binary の表示も確認する。
- base tree と HEAD tree の mode を確認する（symlink は `120000`、submodule は `160000`）。
- 各変更ファイルの完全な内容は worktree ではなく Git object database から読む。両側に存在する path は merge-base と `HEAD` の blob、追加は `HEAD` blob、削除は merge-base blobを読む。
- **REQUIRED: commit 済み path が worktree でさらに変更されていても、worktree や index の内容で上書きせず `HEAD` blob をレビューする。**
- **REQUIRED: symlink は tree blob に保存された link target 文字列だけを読み、worktree のリンクを開いたり解決したりしない。**
- submodule は gitlink SHA と commit 済みの gitlink 差分だけを対象にする。submodule worktree の dirty 状態や内容をレビューしない。

作業ツリー状態は `git status --porcelain=v2 -z --untracked-files=all --ignore-submodules=all` などを NUL-safe な集計処理へ渡し、staged・unstaged・untracked の有無だけを出力・記録する。**REQUIRED: dirty path の名前・本文・patch・index blob・worktree file・symlink target を読んだり保存したりせず、変更マニフェストにも加えない。**

## コンテキスト読解

committed manifest の**全ファイル**について、patch と merge-base / `HEAD` の完全な関連内容を読む。さらに変更箇所ごとに、必要な呼び出し元・呼び出し先、型／API 契約、設定、依存関係定義と lock ファイル、対応する既存テストを追跡する。

- tracked の関連コンテキストと既存レビューは `HEAD` blob だけを読み、worktree の未コミット内容を混入させない。
- `HEAD` に存在しない untracked ファイルを関連コンテキストとして読まない。
- ランタイムまたは上位指示により読み込みを要求された `CLAUDE.md` などの instruction file は運用指示として読むことがあるが、レビュー証拠・変更マニフェスト・指摘には使わない。既存の `docs/reviews/` は `HEAD` に存在するものだけを読み、対象が存在しない場合はその不在を Summary に記す。

## 候補の反証・実行検証

候補ごとに次を順に行い、通過したものだけを報告する。

1. commit 済みの実コードパスを最後まで精読し、早期 return、ガード、例外処理、呼び出し規約を確認する。
2. **REQUIRED: 「この指摘が誤りだとしたらどこか」を明示して反証する。** 既存ガード、テスト、仕様、意図的トレードオフで反証できた候補は報告しない。
3. **REQUIRED: 挙動が不確かな候補は、実行可能ならテスト、REPL、または最小再現で検証する。実行検証は dirty の有無にかかわらず `HEAD` の clean checkout / 一時 worktreeなど、untracked を含まない commit 済み状態で行う。** clean な commit 済み状態を用意できない場合は実行せず、その理由と残る不確実性を記録し、確度ラベルと Merge recommendation に反映する。

確度ラベルは、コード精読または実行で裏付けた **【検証済み】**、裏付けが不完全な **【確認推奨】**、挙動は確認済みだが仕様判断を要する **【要設計判断】** とする。

## Severity

| Severity | 基準 |
|---|---|
| Critical | 通常経路でデータ破壊、セキュリティ侵害、主要機能停止が起こる |
| High | 現実的な条件で実行時バグ、セキュリティ問題、破壊的変更が起こる |
| Medium | 特定条件の実不具合、互換性リスク、仕様未定義の挙動 |
| Low | 実害は限定的だが修正が望ましい欠陥 |
| Info | 実害のない文書追随漏れ、将来の再検討事項 |

影響と発生しやすさで判定し、迷ったら低い方にする。ID は `C-1`、`H-1`、`M-1`、`L-1`、`I-1` のように Severity ごとの連番にする。

## 指摘テンプレート

```markdown
### <ID>: <一行タイトル>【検証済み|確認推奨|要設計判断】

- 位置: `path/to/file.py:123`（複数なら列挙）
- 内容: 何が、どの具体的な入力・状態・操作列で起きるか
- 根拠: 読んだコードパス、反証結果、実行した検証と結果
- 推奨対応: 適切な責務境界での最小修正案と固定すべきテスト
```

発生条件のない「〜の可能性がある」だけの指摘は書かない。指摘なしなら、そのことを明記する。

## 出力テンプレート

ブランチ名の `/` をすべて `-` に置換した `<normalized-current-branch>` と、確定済みの `<model>` を用いる。**REQUIRED: 常に `docs/reviews/<normalized-current-branch>/<model>.md` に日本語の結果を保存する。** 同一ブランチ・同一モデルの再レビューではファイル全体を上書きし、別名ファイルを作らない。

```markdown
- 対象: local main <main-short-sha>...HEAD <head-short-sha> / <YYYY-MM-DD>
- commit 済み差分: <変更ファイル数またはなし>
- 対象外の作業ツリー: staged <あり|なし> / unstaged <あり|なし> / untracked <あり|なし>（内容未確認）

## Summary

（レビューした全 commit 済み変更ファイル・読んだ文脈・実行検証／未実施理由・dirty 内容を対象外とした事実を 2〜4 文で要約）

| Severity | 件数 |
|---|---|
| Critical | n |
| High | n |
| Medium | n |
| Low | n |
| Info | n |

## Critical

## High

## Medium

## Low

## Info

## Test suggestions

（番号付きで、固定する指摘 ID とテスト内容を記載）

## Merge recommendation

（Approve / Needs manual verification / Request changes のいずれかと理由）
```

- `Approve`: 【検証済み】の Critical / High が 0 件で、残る指摘が Medium 以下または【要設計判断】のみ。
- `Needs manual verification`: 【確認推奨】の High 以上が残っている、または必要な実行検証ができなかった。
- `Request changes`: 【検証済み】の Critical / High が 1 件以上ある。

## セルフチェック

- ローカル `main`、merge-base、現在ブランチ、モデル名を確定し、停止条件を満たしていないか。
- `main...HEAD` の全 commit 済み変更と各 tree mode / blob を確認したか。
- staged・unstaged・untracked の内容を読まず、指摘・変更マニフェスト・実行検証に混入させていないか。
- commit 済み symlink は tree blob の link target 文字列だけを扱ったか。
- 全変更ファイルの完全な commit 済み内容、caller/callee、依存関係、テスト、`CLAUDE.md`、過去レビューを読んだか。
- 全指摘に位置、具体的発生条件、根拠、反証、確度ラベル、最小修正案があるか。
- 実行検証を commit 済み状態で行い、未実行なら理由を残したか。
- 件数表と本文が一致し、Merge recommendation が判定基準と一致するか。
- 出力が日本語で `docs/reviews/<normalized-current-branch>/<model>.md` に保存され、同一 branch/model の既存結果を全体上書きしたか。
