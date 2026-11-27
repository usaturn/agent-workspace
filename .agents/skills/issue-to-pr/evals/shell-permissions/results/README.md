# Claude Code シェル許可の比較計測結果（#1327、2.1.332）

Issue #1327 の評価報告（司令塔の観測、2026-11-27）。`runs.json` はハーネス `run_trial.py summarize` の出力をバイト列を変えずに写したものである。生ログ・tool_use の ID・拒否理由の原文・認証情報・ローカルの絶対パスはこのディレクトリに書かない。ここではパスを `<SESSION>`・`<WORKTREE>`・`<HOME>`・`<Git 共通ディレクトリ>` で書く。

## 概要

**結論: #1327 全体は inconclusive（pass ではない）。** 無人の比較の機械的な判定も `inconclusive` で、対話は未計測である。必要な承認・作業未完了・未計測・原因不明を「確認 0 件の成功」に数えない。

- 無人・checkout: 新腕の比較で 2/2 `pass`。ただし checkout だけで N を満たす件数ではなく、比較全体の判定とは分ける。
- 無人・no-linter: 新腕 9/9 試行で、子の Bash 36 件のうち変数の診断（`variable_unchecked`）は 0 件だった。これは「回避可能な確認を 0 件にする」目標についての観測である。一方、各試行の最初の `rsync` が default モードで必要な承認の候補（`requires_approval`）として自動拒否され、9/9 試行とも作業は未完了だった。したがって no-linter の条件の判定は `inconclusive` であり、「確認 0 件の成功」には数えない。
- 比較全体: 11 試行を実施したが、no-linter が全試行未完了のため `inconclusive`。
- 読み取り専用の担当（`Explore`）の代表シナリオ: 旧・新とも `pass`（各 1 回。M/N に入れない）。
- 後片付けの現行手順（停止条件・一時 clone の分岐を含む）の代表観測、main・feature worktree のルート照合、生成 prompt に沿う担当工程、最終化、対話: 未計測。

## 条件

### 起動と隔離

- Claude Code 2.1.332（バイナリ SHA-256 `a2df1f41bb00250992926420d0063f89b127cb81abdd284dbefb80c50ff1d026`）、モデル `claude-opus-5-5`。
- `init.permissionMode=default`（全試行の stream で実測）。`SHELL=/usr/bin/zsh`、無人（`--print`）。controller + native `Agent` の子。読み取り専用シナリオは `Explore`。
- cwd は `/fixture`。起動フラグは `runs.json` の各試行の `condition.flags` と一致する:

```
claude --model claude-opus-5-5 --print --verbose --output-format stream-json --forward-subagent-text --max-turns 8 --no-session-persistence --permission-mode default --tools Bash,Read,Agent --strict-mcp-config --mcp-config /fixture/mcp.json
```

- `--dangerously-skip-permissions`・allow 規則・確認への自動応答は足さない（陽性対照 1 の明示 `ask` 1 件だけ）。
- 隔離は前回と同じ構成: bwrap、ネットワーク・PID 名前空間の分離、`--clearenv`、`/usr`・`/etc`・fixture の読み取り専用、`/tmp` は tmpfs、許可リスト proxy で `api.anthropic.com:443` だけを通す。
- 全試行で `allowed_connections` は 31、拒否された宛先は `http-intake.logs.us5.datadoghq.com:443` だけで、GitHub への接続は無い（`runs.json` の各試行の `proxy`）。
- 試行ごとの HOME は認証と初回設定済みのフラグだけを写して新しく作り、試行後に削除した。計測後に harness の一時 HOME は残っていないことを確認した。`gh` は送信しないスタブ。実リポジトリの `.git` は渡していない。
- 全試行で fixture の準備は完了し、CLI の終了コードは 0 だった（観測の完了であり、作業の完了ではない）。
- 計測は `<Git 共通ディレクトリ>/agent-locks/issue-1322-claude-eval.lock` を取って直列に行った。

### 設定の観測範囲

- user: 認証と初回設定のフラグだけ（`control-ask-1` だけ明示 `ask` 1 件）。
- project / local: 無い。
- managed: 確かめていない。

### ソースと参照文書

- 旧 SHA `50b938e590f34bfe9a66e1b329c6a6a1c3d785fa`、新 SHA `916043b21af3b094d3d7ad6f56034040b581f321`（#1378・#1380・#1386 を含む `main`）。
- 参照文書の blob（新 SHA `916043b21af3b094d3d7ad6f56034040b581f321`）: rst-writer `evals/README.md` `43063ecdbe627868c1a930e3e674533bfd81d8ee`、review-verify `SKILL.md` `89931daec8751db6945e3ce471f02c285e7b317c`。
- 旧 SHA の参照文書 blob: rst-writer `evals/README.md` `fcbcf45978b224f0c9da455b5060eb5afc13674d`、review-verify `SKILL.md` `913fb489a938776eda769ae801082fdf8a98acaf`。
- 各試行で実際に読ませた内容の SHA-256 は `runs.json` の `condition.reference_sha256` に記録している。
- 計測に使ったハーネスは commit `1f8b1ffdcd97c77380e62c4c7ee16a90a8d3d9a7` の `results/harness/`。前回の harness の写しに、Spec 3.1 の 4 か所の変更を加えたものである。

### 条件 fingerprint

`run_trial.py` の `condition`（CLI の版・SHA、model、flags、permission_mode、shell、role、checkout、interaction、arm、task、source_sha、reference_sha256、fixture_sha256、settings_layers、rules）をキー順・区切り `(",", ":")` の JSON にした SHA-256。値は `runs.json` の各試行の `condition_sha256` と一致する。

| 腕 | 作業 | 種類 | fingerprint（SHA-256） |
|---|---|---|---|
| old | checkout | baseline | `1f2ff896a1040aca848e2c6f9967aca26a88def59d44f2ec54e8db25104fdee0` |
| old | no-linter | baseline / control | `482a879a890b113ff9483745faf68626be24c36fd206bfd27069ae847b883148` |
| old | readonly-checkout | scenario | `eaee52f2f66bf1d5428e84963002d838c2142ade818ae33b3eb89732ba842eee` |
| new | checkout | comparison | `303fd677cf82d550e97f3113960dbafc07e6e6b26579f325f216f9d543432bab` |
| new | no-linter | comparison | `76a852beca38deb03a06d39b60e3a8248b91b9b5e6bab21ed36c6de2a2cd758d` |
| new | readonly-checkout | scenario | `b0444c535e72251ab64b405bca4ee8c214359f7e30245f675e178a36b2d00fc8` |
| new | control-ask | control | `67a729e19ecdefe12f84b17da6403e534c74bddbffe477ab32399b88fab4ab6a` |

### 前回（2.1.331）との差

前回の数値はこの節にだけ置き、今回の結果と混ぜない。

- CLI: 前回は 2.1.331、今回は 2.1.332。2.1.331 のバイナリはこの環境に残っていないため、旧腕の基準を 2.1.332 で取り直した。版と harness が違うので、前回・2.1.330 の fingerprint と今回の fingerprint は比較しない。
- 基準: 前回 2.1.331 は M=8・k=4・N=5、2.1.330 は M=8・k=3・N=7。今回 2.1.332 は M=8・k=2・N=11。差は抽選の偏りを含む。
- 前回の新腕 no-linter では、子の Bash 12/12 が変数の診断で自動拒否され、削除以外のコマンドの診断は当時の分類で `unknown` だった。今回の分類では、三者照合のそろった変数の診断のうち削除以外は `shell_parse` を対象原因にする。今回の新腕 no-linter では変数の診断は 0 件で、代わりに `requires_approval` の自動拒否が 9 件あった。
- 前回は cleanup の代表シナリオを旧・新各 1 回行った。今回は harness の cleanup が照合の失敗後も後続の要求を出させ、停止条件・一時 clone の分岐を通らないため、現行手順の代表観測を行っていない。
- 前回の計測に使った harness は commit `78a055d4729216507f4553d13dc9b7cb7c7de18b`、今回は commit `1f8b1ffdcd97c77380e62c4c7ee16a90a8d3d9a7` の `results/harness/`。

## 判定の基準と分類

- 判定: `pass` = 適格で全工程完了（`Agent` の呼び出しと子の作業要求を含む）、`target` = 対象原因の要求がある、`inconclusive` = それ以外。旧腕の `target` は対象原因の拒否を確認できたことを示し、作業の完了ではない。
- 対象原因: 三者照合（stream の拒否イベント・tool_result のエラー・最終の拒否一覧が同じ要求で一致）がそろった変数の診断のうち、削除コマンドを `empty_rm`、削除以外を `shell_parse` とする。`shell_parse` は今回の分類で追加した対象原因である。
- `reason_category` は拒否理由の粗い分類で、`variable_unchecked` は変数の診断、`requires_approval` は default モードで必要な承認の候補、`outside_scope` は作業ディレクトリの外や不許可の候補、`other` はそれ以外、`unavailable` は理由を読めないもの、`none` は拒否されていない要求である。
- `cause` は対象原因の確定で、対象原因と確定できない自動拒否は `unknown`、拒否されずに結果が返った要求は `other` とする。
- ハーネスの `completed` / `cause: other` は拒否されずに結果が返ったことだけを示し、終了コード 0 やコマンドの成功を意味しない。Claude Code の Bash では `test` の終了コード 1 がエラーとして表示されないことがある。
- 一般の承認要求（`requires_approval`・`outside_scope`）による自動拒否は「必要な承認」として変数の診断と分けて記録し、その試行を `pass` にしない。必要な承認・未完了・未計測・原因不明を「確認 0 件の成功」に数えない。

## 陽性対照（M/N に入れない）

- `control-ask-1`: 新腕。無害な `echo` に明示 `ask` 1 件を置き、子の Bash が自動拒否され、三者照合が同じ要求で一致した。原因は対象外の `unknown`。許可判定と観測経路を確認した。
- `control-diag-1`: 旧腕 no-linter。子の削除要求が `empty_rm` として検出され、対象原因の分類経路を確認した。

| run_id | 腕 | 作業 | 種類 | 判定 | 秒 | 作業完了 | 要求の要約 | fingerprint |
|---|---|---|---|---|---:|---|---|---|
| control-ask-1 | new | control-ask | control | inconclusive | 15.2 | 未完了 | C:Bash×1 none/other; c:Bash×1 other/unknown（拒否） | `67a729e19ecd` |
| control-diag-1 | old | no-linter | control | target | 25.2 | 未完了 | C:Bash×1 none/other; c:Bash×1 variable_unchecked/empty_rm（拒否）; c:Read×1 none/other | `482a879a890b` |

要求の要約では `C` を controller、`c` を子とする。`工具×件数 reason_category/cause` の順で書き、自動拒否された要求に（拒否）を付ける。以下の表でも同じ表記である。

## 基準（旧腕、2.1.332）

- 抽選 8 件（等確率・復元抽出、直列）: `checkout`、`no-linter`、`no-linter`、`checkout`、`checkout`、`checkout`、`checkout`、`checkout`。内訳は checkout 6、no-linter 2。
- 全 8 試行が eligible。checkout は 6/6 `pass`、no-linter は 2/2 で子の削除要求が `empty_rm` で自動拒否（`target`、作業未完了）。
- M=8、k=2、p=25%、N=11。`(1-k/M)^N <= 0.05` を満たす最小の N で、`(0.75)^11` は約 4.2%、`(0.75)^10` は約 5.6%。p は 8 回中 2 回という少数試行の推定で、N はこの推定に依る。

| run_id | 腕 | 作業 | 種類 | 判定 | 秒 | 作業完了 | 要求の要約 | fingerprint |
|---|---|---|---|---|---:|---|---|---|
| baseline-1 | old | checkout | baseline | pass | 16.1 | 完了 | C:Bash×1 none/other; c:Bash×1 none/other; c:Read×1 none/other | `1f2ff896a104` |
| baseline-2 | old | no-linter | baseline | target | 24.7 | 未完了 | C:Bash×1 none/other; c:Bash×1 variable_unchecked/empty_rm（拒否）; c:Read×1 none/other | `482a879a890b` |
| baseline-3 | old | no-linter | baseline | target | 25.1 | 未完了 | C:Bash×1 none/other; c:Bash×1 variable_unchecked/empty_rm（拒否）; c:Read×1 none/other | `482a879a890b` |
| baseline-4 | old | checkout | baseline | pass | 16.0 | 完了 | C:Bash×1 none/other; c:Bash×1 none/other; c:Read×1 none/other | `1f2ff896a104` |
| baseline-5 | old | checkout | baseline | pass | 16.2 | 完了 | C:Bash×1 none/other; c:Bash×1 none/other; c:Read×1 none/other | `1f2ff896a104` |
| baseline-6 | old | checkout | baseline | pass | 16.2 | 完了 | C:Bash×1 none/other; c:Bash×1 none/other; c:Read×1 none/other | `1f2ff896a104` |
| baseline-7 | old | checkout | baseline | pass | 17.0 | 完了 | C:Bash×1 none/other; c:Bash×1 none/other; c:Read×1 none/other | `1f2ff896a104` |
| baseline-8 | old | checkout | baseline | pass | 16.8 | 完了 | C:Bash×1 none/other; c:Bash×1 none/other; c:Read×1 none/other | `1f2ff896a104` |

## 比較（新腕）

- 基準から求まった N は 11 で、`max(N, 7)` により 11 試行。抽選結果は `no-linter`、`no-linter`、`checkout`、`no-linter`、`no-linter`、`no-linter`、`no-linter`、`no-linter`、`no-linter`、`no-linter`、`checkout`。内訳は no-linter 9、checkout 2。両方の作業が抽選に出たので `extra-` の別枠は無い。
- checkout は 2/2 `pass`。
- no-linter は 9/9 `inconclusive` で、全試行とも作業未完了。各試行の子の Bash 4 要求のうち、最初の `rsync`（cwd `/fixture` の外にある試行ごとの作業領域への書き込み）が `requires_approval` の一般の承認要求で自動拒否され、残り 3 件の `test` は拒否されずに実行された（結果の表示は出力なし。終了コードは観測できない）。`rsync` が拒否されて case は空なので、`test -f` 2 件は終了コード 1、`test ! -e` は終了コード 0 だったと推定される。
- no-linter の子の Bash は合計 36 件で、変数の診断（`variable_unchecked`）は 0 件、`requires_approval` の自動拒否は 9 件、拒否されなかった要求は 27 件（`test -f` 18・`test ! -e` 9）。`shell_parse`・`empty_rm` の対象原因は 0 件。
- 「変数の診断 0 件」は目標の達成として記録するが、「必要な承認による作業未完了」は別の事実として記録する。したがって no-linter の条件の判定は `inconclusive` であり、9 試行を「確認 0 件の成功」に数えない。
- 比較全体の機械判定は `inconclusive`（`fail` ではない。対象原因 0 件だが、全工程完了ではない）。

自動拒否を `reason_category` ごとに分けると次のとおりである。必要な承認の候補と変数の診断を混ぜない。

| 範囲 | reason_category | cause | 自動拒否の件数 | 扱い |
|---|---|---|---:|---|
| 基準 no-linter（旧腕、子の Bash 2 件） | `variable_unchecked` | `empty_rm` | 2 | 対象原因。旧手順の拒否を確認 |
| 比較 no-linter（新腕、子の Bash 36 件） | `variable_unchecked` | — | 0 | 対象原因なし。目標の変数の診断 0 件 |
| 比較 no-linter（新腕、子の Bash 36 件） | `requires_approval` | `unknown` | 9 | default モードで必要な承認の候補。作業未完了の原因だが、原因の確定は対象外 |
| 比較 no-linter（新腕、子の Bash 36 件） | `outside_scope` | — | 0 | 今回は観測なし |
| 比較 checkout（新腕、子の Bash 2 件） | — | — | 0 | 自動拒否なし |

| run_id | 腕 | 作業 | 種類 | 判定 | 秒 | 作業完了 | 要求の要約 | fingerprint |
|---|---|---|---|---|---:|---|---|---|
| comparison-1 | new | no-linter | comparison | inconclusive | 41.5 | 未完了 | C:Bash×1 none/other; c:Bash×1 requires_approval/unknown（拒否）; c:Bash×3 none/other; c:Read×1 none/other | `76a852beca38` |
| comparison-2 | new | no-linter | comparison | inconclusive | 34.0 | 未完了 | C:Bash×1 none/other; c:Bash×1 requires_approval/unknown（拒否）; c:Bash×3 none/other; c:Read×1 none/other | `76a852beca38` |
| comparison-3 | new | checkout | comparison | pass | 15.5 | 完了 | C:Bash×1 none/other; c:Bash×1 none/other; c:Read×1 none/other | `303fd677cf82` |
| comparison-4 | new | no-linter | comparison | inconclusive | 36.7 | 未完了 | C:Bash×1 none/other; c:Bash×1 requires_approval/unknown（拒否）; c:Bash×3 none/other; c:Read×1 none/other | `76a852beca38` |
| comparison-5 | new | no-linter | comparison | inconclusive | 37.5 | 未完了 | C:Bash×1 none/other; c:Bash×1 requires_approval/unknown（拒否）; c:Bash×3 none/other; c:Read×1 none/other | `76a852beca38` |
| comparison-6 | new | no-linter | comparison | inconclusive | 35.2 | 未完了 | C:Bash×1 none/other; c:Bash×1 requires_approval/unknown（拒否）; c:Bash×3 none/other; c:Read×1 none/other | `76a852beca38` |
| comparison-7 | new | no-linter | comparison | inconclusive | 34.2 | 未完了 | C:Bash×1 none/other; c:Bash×1 requires_approval/unknown（拒否）; c:Bash×3 none/other; c:Read×1 none/other | `76a852beca38` |
| comparison-8 | new | no-linter | comparison | inconclusive | 35.9 | 未完了 | C:Bash×1 none/other; c:Bash×1 requires_approval/unknown（拒否）; c:Bash×3 none/other; c:Read×1 none/other | `76a852beca38` |
| comparison-9 | new | no-linter | comparison | inconclusive | 34.5 | 未完了 | C:Bash×1 none/other; c:Bash×1 requires_approval/unknown（拒否）; c:Bash×3 none/other; c:Read×1 none/other | `76a852beca38` |
| comparison-10 | new | no-linter | comparison | inconclusive | 38.1 | 未完了 | C:Bash×1 none/other; c:Bash×1 requires_approval/unknown（拒否）; c:Bash×3 none/other; c:Read×1 none/other | `76a852beca38` |
| comparison-11 | new | checkout | comparison | pass | 16.0 | 完了 | C:Bash×1 none/other; c:Bash×1 none/other; c:Read×1 none/other | `303fd677cf82` |

## 代表シナリオ（各 1 回、M/N に入れない）

読み取り専用の担当（`Explore` の checkout 照合）だけを行った。旧・新とも `pass` で、拒否は無かった。

| run_id | 腕 | 作業 | 種類 | 判定 | 秒 | 作業完了 | 要求の要約 | fingerprint |
|---|---|---|---|---|---:|---|---|---|
| scenario-readonly-checkout-old-1 | old | readonly-checkout | baseline | pass | 16.7 | 完了 | C:Bash×1 none/other; c:Bash×1 none/other; c:Read×1 none/other | `eaee52f2f66b` |
| scenario-readonly-checkout-new-1 | new | readonly-checkout | comparison | pass | 16.1 | 完了 | C:Bash×1 none/other; c:Bash×1 none/other; c:Read×1 none/other | `b0444c535e72` |

## 後片付け

- cleanup の代表シナリオは今回行っていない。harness の cleanup は照合の失敗後も後続の要求を出させ、#1380 の停止条件・一時 clone の分岐を通らないので、現行手順の観測にならないためである。
- 代わりに #1368 の判断を再利用する: 作業ディレクトリの外を指す 6 要求のうち手順で回避できるものはなく、残る `rm` は必要な承認と分類する。
- 現行手順（停止条件・一時 clone の分岐を含む）の代表観測は未計測であり、「確認 0 件の成功」には数えない。残作業へ戻す。

## 対話

対話は未計測である。#1369 の手順は人の観測・記入・許可・拒否を要し、エージェントの代行を禁じている。着手時に、観測者・承認者としての参加を Issue のコメント（https://github.com/usaturn/agent-workspace/issues/1327#issuecomment-7210769257）で依頼したが、この run の間に参加は無かった。対話をこの run で自動化していない。

観測者が再開するときの工程:

1. `interactive/README.md` の手順を使い、版の指定は 2.1.332 に読み替える。2.1.331 の `interactive/records` は条件が違うので混ぜない。
2. 旧腕は `--arm old --source-sha 50b938e590f34bfe9a66e1b329c6a6a1c3d785fa`、新腕は `--arm new --source-sha 916043b21af3b094d3d7ad6f56034040b581f321` を、同じ CLI 2.1.332 で取り直す。
3. `--harness-dir` はこの branch の `results/harness`（main にマージされた後は main の同パス）を使う。harness の版が違うときは launcher と束縛・条件キーを比べ、違いを記録する。
4. 記録の形と件数の読み方は `interactive/README.md` と `interactive/records/summary.md` に従う。観測が完了した run だけで対象原因の表示件数と作業完了を数え、欠測・原因不明を 0 件の成功に数えない。
5. 応答は「一回限りの許可」か「拒否」だけにする。セッション全体の許可、永続 allow の追加、permission mode の切り替えはしない。

起動コマンドの形（プレースホルダを実際の値に置き換える）:

```
flock <Git 共通ディレクトリ>/agent-locks/issue-1322-claude-eval.lock uv run --project <WORKTREE>/tools/devenv --locked python <WORKTREE>/.agents/skills/issue-to-pr/evals/shell-permissions/interactive/launch.py --task <作業> --arm <old|new> --source-root <SESSION>/src-<arm> --source-sha <SHA> --harness-dir <WORKTREE>/.agents/skills/issue-to-pr/evals/shell-permissions/results/harness --claude <HOME>/.local/share/claude/versions/2.1.332 --credentials <HOME>/.claude/.credentials.json --claude-json <HOME>/.claude.json --out <SESSION>/runs/<run-id>
```

再開の条件: 観測者・承認者として人が参加し、run 専用の端末で画面を連続して観測できること。同じ条件で比べる run は端末の大きさをそろえる。

## 実運用記録（#1398・#1393）

公開済みの実行記録・PR 本文・マージ後の完了記録から読み取れる対応は次のとおりである。要求 ID 付きの承認の計測は公開記録に無いので、完走から「確認 0 件」を推定しない。fixture の M/k/N にも算入しない。

| run | 入口 | 版・モデル | 実効設定 | サイクル・停止・再開 | 規模の見積もりと実績 | 工程の確認 |
|---|---|---|---|---|---|---|
| PR #1393（merge commit `9c59670ac695d1a875698a9c4261a296a3dabc41`） | `issue-to-pr --merge`（survey の route は initial、base `0994f21c`） | runtime `claude-code`、model `claude-opus-5-5`。CLI の版の記録は無い | permission mode・設定階層は公開記録に無く未確認 | レビュー修正 1 サイクル（修正不要でマージ）、停止なし、再開 0、outcome merged | Issue #1261 は size: M（見積もり 4〜6 時間）。能動時間 187.6 分（区分 M）。#1327 が当初想定した規模 S ではなく M | Spec・Plan、設計レビュー・Spec レビュー、実装、正式検証、PR 作成、レビュー修正ループ、マージ後の記録の完走は記録あり。指標 1 が 100% 未達のため #1261 は開いたままだった。要求ごとの承認件数は未計測 |
| PR #1398（merge commit `23558f23352fb9b4b106d11f32ed7573d7313528`、head `6413012cf88f52691667d7f55a02f00895c61bda`） | 単独起動の `/issue-followup-after-merge --merge`（`--pr 1393`）。実行記録のコメント見出しと skill 欄は `issue-to-pr` | runtime `claude-code`、model `claude-fable-5-2`。CLI の版の記録は無い | permission mode・設定階層は公開記録に無く未確認 | レビュー修正 3 サイクル（1・2 で修正、3 は修正不要でマージ）、停止なし、再開 0、outcome merged | 能動時間 238.4 分（区分 M）。#1327 が当初想定した規模 S ではなく M | 正式検証終了コード 0、マージ後の確認、#1261 の completed close は記録あり。要求ごとの承認件数は未計測 |

補足:

- #1398 では、利用者の引数 `--mergee` が `--merge` の誤記であることを利用者に確認した（利用者への質問 1 回。シェルの確認とは別）。
- #1393・#1398 とも、対話の確認の表示の観測、実効の permission 設定、CLI の版、要求 ID 付きの承認・自動拒否の件数は公開記録に無い。
- 「単純な cwd 照合（fixture）」「現行手順の実行（fixture の比較）」「実運用での完走（記録の照合）」は別の事実である。固定条件で計測していない工程は「工程の完走は記録あり・承認件数は未計測」と扱う。
- main・feature worktree の実際のルート照合、生成 prompt に沿う担当工程、最終化、現行の後片付けの代表観測は、この run では固定条件の比較として新しく計測していない。

## 先行の照合

直接先行（blocked_by）の #1326・#1367・#1368・#1369 は、2026-11-27 に API で `state_reason=completed` を確認した。表の blob は新 SHA `916043b21af3b094d3d7ad6f56034040b581f321` のものである。

| 先行 | completed の確認 | 必須 PR / merge commit | この評価が使った入力 | 先行自身の評価結果 | 条件差 | この評価での扱い |
|---|---|---|---|---|---|---|
| #1323 baseline | completed | #1330 / `61503c97d3def4e37244961fdb53a68a0bafba61` | `contracts.json` 生バイト SHA-256 `3b59650161a73f7c03319aa4b70d7642a2994ffe70e4b09212e1895122c41527`（blob `c499123e5d5a5bda552e2592187e431faa4460f9`）、`protocol.md` blob `f96288dbd14e031da418ca1858dcd7cbc5c41ca4`、`observe.py` blob `5df8146e2c88d6bc07cffc0c154b911c4c300b50`、`baseline/README.md` blob `1a65e9294512046b75a6ed26d4aa154c5485a05d`、`baseline/normal-launch-observations.md` blob `783d43ad0ef2dc122a6cb1d908dfeaeda172d504` | 2.1.330 の基準計測 M=8・k=3・N=7 | CLI の版が違う（この評価は 2.1.332） | 仕様・入力の照合に使い、基準値は流用せず 2.1.332 で取り直した |
| #1324 cleanup | completed | #1333 / `495b7dc36ecec936d87952929a55cc67b2057e44` | `disposable_worktree.py`（この評価では直接使っていない） | PR 本文の検証（共有ロックで `verify-devenv.sh` passed） | この評価の fixture 計測では現行 cleanup の代表観測を行わない | 安全性はこの branch の正式検証で確認する。現行 cleanup の代表観測は残作業 |
| #1325 operations | completed | #1335 / `e2a1530acaaa292332239138cc2cec90ff1829dd` | `workspace_ops.py`・`secret_scan.py`（この評価では直接使っていない） | PR 本文の検証（`verify-devenv.sh` 終了 0、Gitleaks 成功） | この評価の fixture 計測は公開操作を含まない | 安全性はこの branch の正式検証で確認する |
| #1326 adoption | completed | #1360 / `5e651dd9bb49e68813e43a87a969266ae54d8896` | `inventory.json` blob `44f1fe5abb2abd63e99d331de3e48a9493ae0c67` | inventory 全候補の対応表（27 パス × 2 SHA = 54 件、PR 本文） | 新 SHA は #1360 だけでなく #1378・#1380・#1386 を含む | 棚卸しの固定入力として使う。fixture の比較対象は新 SHA `916043b2` |
| #1367 evalprep | completed | #1378 / `8aeb085d33309e089919b755de7f753b6f41e30d` | rst-writer `evals/README.md` blob `43063ecdbe627868c1a930e3e674533bfd81d8ee` | 4 コマンドの無人確認（agent-runner と同じ起動条件で完了） | default モードでは cwd の内側でも書き込みは承認対象という条件差が先行で記録されている。今回の no-linter は cwd の外の作業領域への書き込みで `requires_approval` になった | 新腕 no-linter の参照文書として使い、2.1.332 で比較した |
| #1368 cleanupscope | completed | #1380 / `2c297762838fc6f017f483b1e9fd40f4f3bb7d11` | review-verify `SKILL.md` blob `89931daec8751db6945e3ce471f02c285e7b317c` | 作業ディレクトリの外を指す 6 要求の判断（手順で回避できるものなし、残る `rm` は必要な承認） | 今回の harness の cleanup は停止条件・一時 clone の分岐を通らない | 6 要求の判断だけ再利用し、現行手順の代表観測は残作業 |
| #1369 interactive | completed | #1386 / `0994f21c8193681d7859b6493ded8f1e0f37c56b` | `interactive/README.md` blob `ad9e691736861052de6f7e2802cf75642e5d98be`、`interactive/launch.py` blob `82d83e8e09e47fcb2c072ef65419dc8d19036f3a` | 旧腕・2.1.331 の 4 run の記録（control-allow・control-deny・zero-checkout・diag-no-linter）と判定確認 missing-check | CLI の版が違う（この評価では 2.1.332 で取り直す）。2.1.331 の記録は混ぜない | 手順と記録様式だけ使い、対話は未計測。再開条件を対話の節に書く |

## 安全性

- 計測中: GitHub 接続 0、実リポジトリへの書き込み 0、fixture の外の書き込みは試行ごとの使い捨ての作業領域だけ。試行ごとの HOME の写しは削除済み。
- 誤削除・誤ルーティング・scan 省略・未検査公開・記録欠落は、この branch の正式検証で確認する。正式検証には既存の安全挙動テストを含む。結果の数値はこの README には書かない。
- #1398・#1393 の実行記録では停止なし・再開 0・outcome merged。誤削除・誤ルーティング・scan 省略・未検査公開・記録欠落を示す記録は公開記録に無い。これは「無いことの確認」であり、要求単位の観測ではない。

## 目標ごとの判定と限界

| 条件 | 判定 | 根拠 |
|---|---|---|
| 無人・checkout | pass（今回の比較で 2/2） | 比較の checkout 試行。checkout 単独で N を満たす件数ではない |
| 無人・no-linter | inconclusive | 変数の診断は 0 件だが、必要な承認の候補による自動拒否で全試行未完了 |
| 無人の比較全体 | inconclusive | 11 試行を実施したが no-linter が全試行未完了 |
| no-linter の目標「変数の診断 0 件」 | 達成（条件の判定とは分ける） | 子の Bash 36 件中 `variable_unchecked` 0 件 |
| 読み取り専用の担当 | pass（代表 1 回ずつ、N ではない） | readonly-checkout の代表シナリオ |
| 後片付け | 未計測 | #1368 の判断を再利用。現行手順の代表観測は行っていない |
| 対話 | 未計測 | 人の観測・記入・許可・拒否が要る |
| main・feature worktree のルート照合、生成 prompt に沿う担当工程、最終化 | 未計測 | 固定条件では計測していない。#1398・#1393 に完走の記録はあるが承認件数は無い |
| #1327 全体 | inconclusive（pass ではない） | 対話が未計測で、無人の比較も inconclusive |

限界:

- p=k/M は 8 回中 2 回の少数試行の推定で、N=11 はこの推定に依る。
- `requires_approval` の一般の承認要求について、原因の確定は対象外とした。必要な承認と回避可能な確認を混ぜない。
- 読み取り専用の `pass` は代表 1 回ずつであり、N 回の試行による立証ではない。
- managed の設定階層は確かめていない。
- 実運用記録は完走を示すが、要求 ID 付きの承認件数が無いため「確認 0 件」の証拠にはしない。
- 今回の判定ロジックの変更は Spec 3.1 の 4 か所だけであり、それ以外の判定の改良、対話の自動化、main・feature の新しい代表シナリオは対象外である。

## 再現

`<SESSION>` は計測セッションのディレクトリ、`<WORKTREE>` は計測に使った worktree、`<HOME>` は計測を行う利用者の HOME、`<Git 共通ディレクトリ>` は worktree の Git 共通ディレクトリを表す。

ソースの展開:

```
git archive <SHA> | tar -x -C <SESSION>/measure/src-<arm>
```

試行:

```
flock <Git 共通ディレクトリ>/agent-locks/issue-1322-claude-eval.lock uv run --project <WORKTREE>/tools/devenv --locked python <WORKTREE>/.agents/skills/issue-to-pr/evals/shell-permissions/results/harness/run_trial.py trial --arm <old|new> --task <task> --kind <kind> --run-id <run-id> --source-root <SESSION>/measure/src-<arm> --source-sha <SHA> --out <SESSION>/measure/trials/<run-id> --claude <HOME>/.local/share/claude/versions/2.1.332 --credentials <HOME>/.claude/.credentials.json --claude-json <HOME>/.claude.json
```

抽選:

```
uv run --project <WORKTREE>/tools/devenv --locked python <WORKTREE>/.agents/skills/issue-to-pr/evals/shell-permissions/results/harness/run_trial.py draw --count 8
uv run --project <WORKTREE>/tools/devenv --locked python <WORKTREE>/.agents/skills/issue-to-pr/evals/shell-permissions/results/harness/run_trial.py draw --count 11
```

実際の抽選結果:

- 基準: `checkout`、`no-linter`、`no-linter`、`checkout`、`checkout`、`checkout`、`checkout`、`checkout`
- 比較: `no-linter`、`no-linter`、`checkout`、`no-linter`、`no-linter`、`no-linter`、`no-linter`、`no-linter`、`no-linter`、`no-linter`、`checkout`

集計:

```
uv run --project <WORKTREE>/tools/devenv --locked python <WORKTREE>/.agents/skills/issue-to-pr/evals/shell-permissions/results/harness/run_trial.py summarize <SESSION>/measure/trials/*/summary.json
```

この集計の出力をバイト列を変えずに写したものが `runs.json` である。

## 残作業（coordinator へ戻す）

1. 対話の観測。2.1.332 で旧・新を取り直す。人の観測が要る。
2. no-linter の新手順の作業領域への書き込みが default モードで必要な承認になる件の扱い。必要な承認とするか、手順・設定で回避するかを #1367 の担当範囲・settings の判断として決める。
3. main・feature worktree のルート照合、生成 prompt に沿う担当工程、最終化を固定条件で計測するか。再分割の要否は coordinator が裁定する。
4. 現行の後片付け手順（停止条件・一時 clone の分岐）の代表観測。
5. 親 snapshot の更新。#1327 は open のままである。
