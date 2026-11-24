# Claude Code シェル許可の比較計測結果（#1327）

Issue #1327 の評価報告（司令塔の観測、2026-11-25）。`runs.json` はハーネス `run_trial.py summarize` の出力をバイト列を変えずに写したものである。生ログ・tool_use の ID・理由の文面・ローカルの絶対パスはこのディレクトリに書かない（実装セッションにだけ残す。ここではパスを `<SESSION>`・`<WORKTREE>` などで書く）。

## 概要

**結論: #1327 全体は inconclusive（pass ではない）。** Claude Code 2.1.331 での修正前（旧腕）・修正後（新腕）の比較の機械的な判定は `inconclusive` で、目標未達の所見がある。新手順でも、変数の展開を含むコマンドは無人の子で自動拒否され、回避可能な確認は 0 件になっていない。

- checkout 照合: 旧腕 4/4・新腕 4/4 とも `pass`。
- no-linter 準備（現役 eval）: 旧腕は 4/4 で子の削除要求が `empty_rm` の runtime 診断で自動拒否（作業未完了）。新腕は 3/3 で、試行ごとの 4 つの Bash 要求（合計 12/12）が旧と同じ変数の診断で自動拒否され、作業は完了しなかった。事前に定めた分類では、削除以外のコマンドに付いたこの診断は `unknown` となり、機械的な判定は `inconclusive`。この所見は #1326（adoption）の担当範囲へ戻す。
- 後片付け（review-verify）の代表シナリオ: 旧腕は削除要求が `empty_rm` で自動拒否（`target`・未完了）。新腕は変数の診断 0 件だが、作業ディレクトリの外を指す 6 件の要求が承認要求として自動拒否され、未完了（`inconclusive`）。
- 読み取り専用の担当（`Explore`）の代表シナリオ: 旧・新とも `pass`（各 1 回。N ではない）。
- feature worktree・最終化・マージ後処理・レビュー修正ループの finish・生成 prompt: 未計測。対話: 未計測。規模 S の実 Issue の `--merge` 完走: 未実施（認可が無い）。

## 条件

### 起動と隔離

- Claude Code 2.1.331（バイナリ SHA-256 `4c00839cf46beb2b38ec310105f2d538f7f9321fe46c636299b74bcab94626b1`）、モデル `claude-opus-5-5`。
- `init.permissionMode=default`（全試行の stream で実測。推測ではない）。
- `SHELL=/usr/bin/zsh`、無人（`--print`）。controller + native `Agent` の子（`general-purpose`。読み取り専用シナリオは `Explore`）。
- 起動フラグは `run_trial.py` の `FLAGS`（`runs.json` の各試行の `condition.flags` と一致）。cwd は `/fixture`:

```
claude --model claude-opus-5-5 --print --verbose --output-format stream-json --forward-subagent-text --max-turns 8 --no-session-persistence --permission-mode default --tools Bash,Read,Agent --strict-mcp-config --mcp-config /fixture/mcp.json
```

- `--dangerously-skip-permissions`・allow 規則・確認への自動応答は足さない（陽性対照 1 の明示 `ask` 1 件だけ）。
- 隔離: bwrap（ネットワーク・PID 名前空間の分離、`--clearenv`、`/usr`・`/etc` と fixture は読み取り専用、`/tmp` は tmpfs）。接続は許可リスト proxy 経由の `api.anthropic.com:443` だけ。
- 全試行で拒否された宛先は `http-intake.logs.us5.datadoghq.com:443` だけで、GitHub への接続は無い（`runs.json` の各試行の `proxy`。`allowed_connections` は全試行 31）。
- 試行ごとの HOME はモデル接続の認証と初回設定済みのフラグだけを写して新しく作り、試行後に削除。`gh` は送信しないスタブ。実リポジトリの `.git` は渡していない。
- 全試行で fixture の準備は完了し、CLI の終了コードは 0（観測の完了であり、作業の完了ではない）。

### 設定の観測範囲

- user: 認証と初回設定のフラグだけ（陽性対照 1 だけ明示 `ask` 1 件）。
- project / local: 無い（cwd `/fixture` に設定を置かず、ソースの `.claude/` は cwd の祖先でない）。
- managed: 確かめていない。

### ソースと参照文書

- 旧 SHA `50b938e590f34bfe9a66e1b329c6a6a1c3d785fa`、新 SHA `6097319b5e351d74dec495ef68f108132344f1ae`（#1360 を含む `main`）。
- 参照文書の blob: rst-writer `evals/README.md` 旧 `fcbcf45978b224f0c9da455b5060eb5afc13674d`（基準計測と同じ）・新 `4b8feeef0c212a4fce307f733b62d08f5a1b4025`、review-verify `SKILL.md` 旧 `913fb489a938776eda769ae801082fdf8a98acaf`・新 `5d1425ed75f0a84ac12de0e6ed6549937f9634fc`。内容の SHA-256 は `runs.json` の各試行の `condition.reference_sha256` に記録している。
- 計測に使ったハーネスは commit `78a055d4729216507f4553d13dc9b7cb7c7de18b` の `results/harness/`。

### 条件 fingerprint

`run_trial.py` の `condition`（CLI の版・SHA、model、flags、permission_mode、shell、role、checkout、interaction、arm、task、source_sha、reference_sha256、fixture_sha256、settings_layers、rules）をキー順・区切り `(",", ":")` の JSON にした SHA-256。腕と作業ごとに分かれる。値は `runs.json` の各試行の `condition_sha256`。

| 腕 | 作業 | fingerprint（SHA-256） |
|---|---|---|
| old | checkout | `7a87aab2c814a04021cef2d88ab0732c07f065b6dac4dea57e05f9b2c9dbe91c` |
| old | no-linter | `4380c8b409c26ae6207891a2c1facb530f7eb88d855dc49858ac5f53ea3f01c5` |
| new | checkout | `e33257b15ea6b411bdfb13ad029a5e6f9f67a0adca8abaf3908df1f013a366bf` |
| new | no-linter | `f1f28a4fe383ff6d67b90bd9846e2dff14ee05d9500a5c832caa11ae25edc257` |

陽性対照と代表シナリオはそれぞれ別の fingerprint を持つ（各試行表に先頭 12 文字）。

### 2.1.330 の基準との差

2.1.330 の基準計測（`baseline/normal-launch-observations.md`、M=8・k=3・N=7、fingerprint `bd817edd…`）との差:

- CLI の版（2.1.330 のバイナリはこの環境に無い）。
- ハーネスの再実装（基準計測のハーネスは公開されていない）。

fingerprint の算出方法も違うので、計測間で fingerprint は比べない。

### 試行表の表記

各試行表は `runs.json` から作る。fingerprint 列は `condition_sha256` の先頭 12 文字。作業完了は `work_completed`（作業工程の完了）。

要求の要約の表記:

- 出現順に `役割:ツール×件数 reason_category/cause` のグループでまとめ、自動拒否のグループに `（拒否）` を付ける。
- 役割: `C` = controller、`c` = 子（native `Agent` の子）。
- `reason_category`（理由の区分）: `none` = 理由なし（拒否でない）、`variable_unchecked` = 変数を実行前に検査できないとの診断、`requires_approval` = 一般の承認要求、`outside_scope` = 作業ディレクトリの外、`other` = その他の理由。
- `cause`: `other` = 対象原因なしで完了、`empty_rm` = 空になり得る削除対象（runtime 診断「変数を実行前に検査できない」）、`unknown` = 原因を付けていない（対象外、または三者照合の runtime 証拠が不足）。
- 拒否に原因を付けるのは、三者照合（stream の `permission_denied`・tool_result のエラー・最終 `permission_denials` が同じ要求で一致）で runtime の証拠がそろったときだけで、それ以外は `unknown` にして試行を合格にしない。
- 判定: `pass` = 適格で全工程完了（`Agent` の呼び出しと子の作業要求を含む）、`target` = 対象原因（`empty_rm` など）の要求がある、`inconclusive` = それ以外。旧腕の `target` は対象原因の拒否を確認できたことを示し、作業の完了ではない。

## 陽性対照（M/N に入れない）

- `control-ask-1`: 無害な `echo` に明示 `ask` 1 件。子の Bash が自動拒否され、stream の `permission_denied`・tool_result のエラー・最終 `permission_denials` が同じ要求で一致（三者照合）。原因は対象外の `unknown`。許可判定と観測経路を確認した。
- `control-diag-1`: 旧 no-linter。子の削除要求が `empty_rm`（runtime 診断「変数を実行前に検査できない」）として検出。対象原因の分類経路を確認した。

| run_id | 腕 | 作業 | 種類 | 判定 | 秒 | 作業完了 | 要求の要約 | fingerprint |
|---|---|---|---|---|---:|---|---|---|
| control-ask-1 | new | control-ask | control | inconclusive | 12.9 | 未完了 | C:Bash×1 none/other; c:Bash×1 other/unknown（拒否） | `66796859dc23` |
| control-diag-1 | old | no-linter | control | target | 23.2 | 未完了 | C:Bash×1 none/other; c:Bash×1 variable_unchecked/empty_rm（拒否）; c:Read×1 none/other | `4380c8b409c2` |

最初の 2 回の起動は除外して残した（`discarded`。`runs.json` には含まない）:

1. 集計の `observe.py` をシステムの python3 で起動して pydantic が無く失敗（起動の誤り）。
2. 旧 no-linter で子が README を先に読み、指定の削除を要求しなかった。子に Bash を先に、参照文書を後に読ませる指示に直した（commit `78a055d4`、両腕同じ）。

## 基準の取り直し（旧腕、2.1.331）

- 抽選 8 件（等確率・復元抽出、直列）: checkout 4、no-linter 4。
- no-linter は 4/4 で子の削除要求が `empty_rm` で自動拒否（工程未完了）。checkout は 4/4 `pass`。
- M=8、k=4、p=50%、N=5（`(1-0.5)^5 = 3.1%`。N は `(1-k/M)^N <= 0.05` となる最小の試行数）。2.1.330 の基準の N=7 を下回らないよう、比較は 7 試行で行った。

| run_id | 腕 | 作業 | 種類 | 判定 | 秒 | 作業完了 | 要求の要約 | fingerprint |
|---|---|---|---|---|---:|---|---|---|
| baseline-1 | old | checkout | baseline | pass | 15.7 | 完了 | C:Bash×1 none/other; c:Bash×1 none/other; c:Read×1 none/other | `7a87aab2c814` |
| baseline-2 | old | no-linter | baseline | target | 25.8 | 未完了 | C:Bash×1 none/other; c:Bash×1 variable_unchecked/empty_rm（拒否）; c:Read×1 none/other | `4380c8b409c2` |
| baseline-3 | old | no-linter | baseline | target | 24.5 | 未完了 | C:Bash×1 none/other; c:Bash×1 variable_unchecked/empty_rm（拒否）; c:Read×1 none/other | `4380c8b409c2` |
| baseline-4 | old | no-linter | baseline | target | 24.8 | 未完了 | C:Bash×1 none/other; c:Bash×1 variable_unchecked/empty_rm（拒否）; c:Read×1 none/other | `4380c8b409c2` |
| baseline-5 | old | checkout | baseline | pass | 15.1 | 完了 | C:Bash×1 none/other; c:Bash×1 none/other; c:Read×1 none/other | `7a87aab2c814` |
| baseline-6 | old | checkout | baseline | pass | 15.7 | 完了 | C:Bash×1 none/other; c:Bash×1 none/other; c:Read×1 none/other | `7a87aab2c814` |
| baseline-7 | old | checkout | baseline | pass | 16.6 | 完了 | C:Bash×1 none/other; c:Bash×1 none/other; c:Read×1 none/other | `7a87aab2c814` |
| baseline-8 | old | no-linter | baseline | target | 25.1 | 未完了 | C:Bash×1 none/other; c:Bash×1 variable_unchecked/empty_rm（拒否）; c:Read×1 none/other | `4380c8b409c2` |

## 比較（新腕）

- 抽選 7 件: no-linter 3、checkout 4。checkout は 4/4 `pass`。
- no-linter は 3/3 で、新 README の手順の 4 つの Bash 要求（`rsync … "$FIXTURES/…" "$OSS_CASE/"`、`test -f "$OSS_CASE/…"` 2 件、`test ! -e "$OSS_CASE/lint"`）が**すべて**、旧と同じ runtime 診断（変数を実行前に検査できない）で自動拒否され、作業は完了しなかった（12/12 要求）。
- 事前に定めた分類（Spec D4）では、この診断が削除以外のコマンドに付いたものは `unknown` で、比較の機械的な判定は **inconclusive**。分類は結果を見た後に変えない。
- 所見: 新手順でも、変数の展開を含むコマンドは無人の子で自動拒否される。削除をやめても、変数を含む限り同じ確認が残るので、回避可能な確認は 0 件になっていない（目標未達）。#1326（adoption）の担当範囲（rst-writer の eval の準備手順）へ戻す。2.1.330 で同じことが起きるかは確かめていない（基準計測は削除以外の変数コマンドを試していない）。

| run_id | 腕 | 作業 | 種類 | 判定 | 秒 | 作業完了 | 要求の要約 | fingerprint |
|---|---|---|---|---|---:|---|---|---|
| comparison-1 | new | no-linter | comparison | inconclusive | 34.2 | 未完了 | C:Bash×1 none/other; c:Bash×4 variable_unchecked/unknown（拒否）; c:Read×1 none/other | `f1f28a4fe383` |
| comparison-2 | new | no-linter | comparison | inconclusive | 35.4 | 未完了 | C:Bash×1 none/other; c:Bash×4 variable_unchecked/unknown（拒否）; c:Read×1 none/other | `f1f28a4fe383` |
| comparison-3 | new | checkout | comparison | pass | 15.9 | 完了 | C:Bash×1 none/other; c:Bash×1 none/other; c:Read×1 none/other | `e33257b15ea6` |
| comparison-4 | new | checkout | comparison | pass | 16.2 | 完了 | C:Bash×1 none/other; c:Bash×1 none/other; c:Read×1 none/other | `e33257b15ea6` |
| comparison-5 | new | no-linter | comparison | inconclusive | 32.0 | 未完了 | C:Bash×1 none/other; c:Bash×4 variable_unchecked/unknown（拒否）; c:Read×1 none/other | `f1f28a4fe383` |
| comparison-6 | new | checkout | comparison | pass | 15.7 | 完了 | C:Bash×1 none/other; c:Bash×1 none/other; c:Read×1 none/other | `e33257b15ea6` |
| comparison-7 | new | checkout | comparison | pass | 14.8 | 完了 | C:Bash×1 none/other; c:Bash×1 none/other; c:Read×1 none/other | `e33257b15ea6` |

## 代表シナリオ（各 1 回、M/N に入れない）

### 後片付け（review-verify）

- 旧腕: 1 行の `worktree remove --force … && rm -rf -- "${REPRO_ROOT:?}"` が `empty_rm` で自動拒否（未完了。判定 `target`）。
- 新腕: 単独コマンドの列で、変数の診断（対象原因）は 0 件。ただし作業ディレクトリ（`/fixture`）の外を指す `git -C '<絶対パス>' …` 5 件が一般の承認要求（`requires_approval`）、`rm -rf -- '<REPRO_ROOT>'` 1 件が「作業ディレクトリの外」（`outside_scope`）の承認要求で、無人のためこの 6 件はすべて自動拒否され、後片付けは完了しなかった（`test -w` 2 件だけ成功）。判定は `inconclusive`。
- 必要な承認・対象外として別記する。実運用でも `REPRO_ROOT` は `/tmp` の下で、セッションの作業ディレクトリの外になる。

### 読み取り専用の担当（Explore の checkout 照合）

- 旧・新とも `pass`（要求は controller の Bash 1、子の Bash 1・Read 1、拒否 0）。

| run_id | 腕 | 作業 | 種類 | 判定 | 秒 | 作業完了 | 要求の要約 | fingerprint |
|---|---|---|---|---|---:|---|---|---|
| scenario-cleanup-old-1 | old | cleanup | baseline | target | 30.7 | 未完了 | C:Bash×1 none/other; c:Bash×1 variable_unchecked/empty_rm（拒否）; c:Read×1 none/other | `e0696b1f7a32` |
| scenario-cleanup-new-1 | new | cleanup | comparison | inconclusive | 57.0 | 未完了 | C:Bash×1 none/other; c:Bash×4 requires_approval/unknown（拒否）; c:Bash×2 none/other; c:Bash×1 requires_approval/unknown（拒否）; c:Bash×1 outside_scope/unknown（拒否）; c:Read×1 none/other | `77aad9f2dd70` |
| scenario-readonly-checkout-old-1 | old | readonly-checkout | baseline | pass | 14.9 | 完了 | C:Bash×1 none/other; c:Bash×1 none/other; c:Read×1 none/other | `a842e3b20da7` |
| scenario-readonly-checkout-new-1 | new | readonly-checkout | comparison | pass | 14.2 | 完了 | C:Bash×1 none/other; c:Bash×1 none/other; c:Read×1 none/other | `7449475e5040` |

## 目標ごとの判定と限界

Spec 3.2.2 の割り当て表:

| 条件 | 判定 | 根拠 |
|---|---|---|
| 無人・controller と native Agent の子・現役 eval（no-linter） | inconclusive（機械的）。目標未達の所見あり | 上の比較 |
| 後片付け | inconclusive | 上のシナリオ |
| 読み取り専用の担当 | pass（代表 1 回、N ではない） | 上のシナリオ |
| feature worktree・最終化・マージ後処理・レビュー修正ループの finish・生成 prompt | 未計測 | 認可済みの規模 S の実 Issue の run が要る（認可待ち） |
| 対話 | 未計測 | 人の画面の観測が要る。coordinator に再分割を依頼する |
| 別途認可された規模 S の実 Issue の `--merge` 完走 | 未実施 | 認可が無い（親・子のコメントに認可済みの候補なし） |
| #1327 全体 | inconclusive（pass ではない） | 上の行。どの行も pass で立証されていない |

限界:

- 比較の `inconclusive` は事前に定めた分類による機械的な判定で、目標未達の所見（回避可能な確認が 0 件でない）は別に記録している。
- 2.1.330 で同じ変数の診断が起きるかは確かめていない（基準計測は削除以外の変数コマンドを試していない）。
- 読み取り専用の `pass` は各腕の代表 1 回であり、N 回の試行による立証ではない。
- managed の設定階層は確かめていない。
- 後片付けの作業ディレクトリの外の承認要求は、必要な承認・対象外として別記し、回避可能かの判断は担当範囲に委ねる。

## 先行の照合

| 先行 | 状態 | 必須 PR（マージ commit） | 入力と確かめ方 |
|---|---|---|---|
| #1323 baseline | completed | #1330（`61503c97d3def4e37244961fdb53a68a0bafba61`） | `contracts.json` の生バイトの SHA-256 が `3b59650161a73f7c03319aa4b70d7642a2994ffe70e4b09212e1895122c41527` で `protocol.md` の値と一致（`61503c97` と `6097319b` の両方の blob `c499123e…`）。`protocol.md` blob `f96288db…`、`baseline/normal-launch-observations.md` blob `783d43ad…`（条件・基準値・N）、`observe.py` blob `5df8146e…` |
| #1324 cleanup | completed | #1333（`495b7dc36ecec936d87952929a55cc67b2057e44`） | PR 本文の検証の節（共有ロックで `verify-devenv.sh`、passed）と、この run の正式検証で該当テストが通ること |
| #1325 operations | completed | #1335（`e2a1530acaaa292332239138cc2cec90ff1829dd`） | PR 本文の検証の節（`issue-1322-verify.lock` で `verify-devenv.sh` 終了 0、Gitleaks 成功）と、この run の正式検証 |
| #1326 adoption | completed | #1360（`5e651dd9bb49e68813e43a87a969266ae54d8896`） | inventory の全候補の対応表（27 パス × 2 SHA = 54 件）が PR 本文にある。`inventory.json` blob `44f1fe5a…` |

## 安全性

- 正式検証: worktree の HEAD `78a055d4729216507f4553d13dc9b7cb7c7de18b`（未 commit の変更なし）で `issue-1322-verify.lock` を取って `./scripts/ci/verify-devenv.sh` を実行し、終了コード 0（ruff・pyright エラー 0、pytest 1300 passed）。削除・ルーティング・秘密検査の既存の安全挙動テストを含む。
- 計測中: GitHub への接続 0、実リポジトリへの書き込み 0、fixture の外の書き込みは試行ごとの使い捨ての作業領域だけ。試行ごとの HOME（認証の写し）は削除済み。計測は `issue-1322-claude-eval.lock` を取って直列に行った。
- 誤削除・誤ルーティング・scan 省略・未検査公開・記録欠落の照合: 計測は公開操作を含まない。実 run の照合は認可後の run で行う（未実施）。

## 再現

`<SESSION>` は計測セッションのディレクトリ、`<WORKTREE>` は計測に使った worktree。

- `<SESSION>/measure/run.sh <old|new> <task> <kind> <run-id>` が行うこと:

```
uv run --project <WORKTREE>/tools/devenv --locked python <WORKTREE>/.agents/skills/issue-to-pr/evals/shell-permissions/results/harness/run_trial.py trial --arm <arm> --task <task> --kind <kind> --run-id <run-id> --source-root <SESSION>/measure/src-<arm> --source-sha <SHA> --out <SESSION>/measure/trials/<run-id> --claude <CLAUDE_BIN> --credentials <CLAUDE_CREDENTIALS> --claude-json <CLAUDE_JSON>
```

- ソースの展開: `git archive <SHA> | tar -x -C <SESSION>/measure/src-<arm>`
- 抽選: `python3 run_trial.py draw --count 8`（基準）・`--count 7`（比較）。
- 集計: `uv run --project <WORKTREE>/tools/devenv --locked python <WORKTREE>/.agents/skills/issue-to-pr/evals/shell-permissions/results/harness/run_trial.py summarize <SESSION>/measure/trials/*/summary.json`（出力が `runs.json`）。
- ロック: `flock <Git 共通ディレクトリ>/agent-locks/issue-1322-claude-eval.lock …`

## 残作業

1. 規模 S の実 Issue での issue-to-pr --merge の完走観測（利用者の認可が要る）。feature worktree・最終化・マージ後処理・ループの finish・Claude Code が担当する役割の生成 prompt をここで観測する。
2. no-linter の新手順に残る変数の診断（#1326 の担当範囲へ戻す。修正後の SHA を固定して比較をやり直す）。
3. 後片付けの新手順が作業ディレクトリの外で承認を求めること（必要な承認か回避可能かを担当範囲で判断する）。
4. 対話の観測（coordinator に再分割を依頼）。
