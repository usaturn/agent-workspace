# Claude Code シェル許可の比較計測結果（#1327、2.1.332）

Issue #1327 の評価報告（司令塔の観測、2026-11-27）。`runs.json` はハーネス `run_trial.py summarize` の出力をバイト列を変えずに写したものである。生ログ・tool_use の ID・拒否理由の原文・認証情報・ローカルの絶対パスはこのディレクトリに書かない。ここではパスを `<SESSION>`・`<WORKTREE>`・`<HOME>`・`<Git 共通ディレクトリ>` で書く。

## 概要

**結論（2026-11-30 の追補）: #1327 全体は pass。** 判定の規則（下の「目標ごとの判定と限界」の 1〜8）をすべて満たす。実運用の run（#1425 の run）で実行されていなかった feature worktree のルート照合は、この評価の run（#1327 の issue-to-pr の run）の記録で補った（下の「評価条件の決定」の最後の項目）。必要な承認・作業未完了・未計測・原因不明を「確認 0 件の成功」に数えていない。

- 無人・比較（2026-11-27、2.1.332）: 新腕 11 試行で対象原因 0 件。no-linter は 9/9 試行で、最初の `rsync` が default モードの必要な承認で自動拒否され作業未完了（履歴として残す。下の「評価条件の決定」）。
- 対話（2026-11-30、2.1.332、利用者が観測者・承認者）: 陽性対照 2 run（明示 `ask` の許可、旧腕の `empty_rm` の手動拒否）と新腕 2 run（no-linter・checkout）。新腕は対象原因の表示 0 件で作業も完了した。no-linter の `rsync` の表示は必要な承認として一回限り許可し、同じ run でコピーまで完了した。記録は `interactive/`。
- 実運用の run（#1425 の run、PR #1428、2.1.332、`bypassPermissions`）: セッション記録の要求 401 件の権限の判定を数え（`field/`）、対象原因・原因不明・欠測は 0 件。main のルート照合・生成 prompt の担当・最終化・後片付けは同じ run の中で確かめた。feature worktree のルート照合はその run で実行されていないので、この評価の run（2.1.332、`bypassPermissions`）の記録で確かめた（自動の許可、照合は成功）。
- 陽性対照の記録（#1308 の run、2026-11-23、2.1.330）: 同じ数え方で削除の安全検査 4 件を検出し、4 件とも `shell_c_rm`（対象原因）。
- 後片付け: #1368 の現行手順の代表試行（c12〜c14）を再利用（手順の版は今の main と同じ）。
- 読み取り専用の担当（`Explore`）: 旧・新とも `pass`（各 1 回、2026-11-27）。

## 評価条件の決定（2026-11-30）

- **no-linter の `rsync` の拒否は必要な承認**: default モードの一般の書き込み承認で、対象 3 種（空になり得る変数を使う削除・`shell -c` 内の削除・展開の解析差）の原因ではない。#1367 の実測で、作業領域を子の cwd の内側に置いても回避できない。#1322 の防御範囲は必要な承認を変更しない。
- **工程完了の評価条件（利用者の判断）**: 無人の 11 試行は「対象原因 0 件」の確認として使い、no-linter の工程完了は、対話の新腕で必要な承認（`rsync`）に利用者が一回限りの許可を返した同じ run で確かめる（#1327 の記録 issuecomment-7260301847、訂正 issuecomment-7262013096）。計測の規則（測定に必要な人の承認を自動付与しない）により、無人の固定条件で allow 規則や自動応答を足して書き込みを許すことはしない。
- **未計測工程の証拠**: 実運用の 1 run の中で、工程ごとに要求・判定・結果を照合する。run は条件だけで選んだ（`issue-to-pr --merge` で `outcome: merged`・`resumes: 0`、base が新腕 `916043b2` を含む、記録が手元にある、権限モードが `bypassPermissions` だけ、JSON として読めない行が無い。今の main に最も近いもの）。外した候補: #1393 の run（base が新腕より古い）、#1434 の run（NUL だけの行・クラッシュ後の再開・`auto` への切り替え）、#1424 の run（#1425 の run より古い）。#1393・#1398 の完走の記録（下の「実運用記録（#1398・#1393）」）は実運用の完走の証拠として残す。選定の根拠は親 #1322 の「エージェントに任せる事項」の「評価用 fixture と認可済み実 run の選定」。
- **判定の規則は計測の前に決めた**（Issue #1327 の issue-to-pr の Spec。設計レビュー・Spec レビュー・Plan レビューを経た）。確かめられない工程は未確認とし、新しい観測は足さない。
- **feature worktree のルート照合の補い（2026-11-30、利用者が判断を任せ、司令塔が判断）**: 上の規則では、#1425 の run で実行されていなかったこの 1 工程は未確認になる。この評価の run（#1327 の issue-to-pr の run）では、正式検証の前に司令塔が feature worktree に対してこの照合（`git rev-parse --show-toplevel`・`workspace_ops.py route … which`・`workspace_ops.py assert-working-root`）を実行しており、その記録を、この 1 工程の証拠として加えた。「1 つの run の中で 5 工程」の規則からの変更であり、次を根拠に、条件を混ぜずに補えると判断した。
  - 条件が #1425 の run と同じ: Claude Code 2.1.332、`bypassPermissions`（現場の起動経路 `ccd`）、入口 `cli`、同じ環境。記録に JSON として読めない行は無く、安全検査・確認は 0 件（`field/field-1327-run.json`）
  - 照合の helper が同じ: `.agents/scripts/workspace_ops.py` と `tools/workspace/` は、#1425 の run の base `7c2c35a6` から今の main まで変わっていない。`repository-ownership/SKILL.md` の差はプロジェクトの worktree の base の説明だけで、ルート照合の手順は変わっていない
  - 要求ごとの証拠がある: その要求の判定は自動の許可（`accept`・`config`・`mode`。確認は表示されていない）で、結果は照合の成功（`kind: workspace`、`checkout` が feature worktree と一致、`assert-working-root` の終了コード 0）。その後の正式検証はその worktree で行い、通った
  - 限界: この評価の run は記録を数えた時点で進行中で、`outcome: merged` の条件（#1425 の run の採用の条件 (1)）は満たしていない。工程の完了は、その要求の結果と、その後の正式検証で確かめた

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

- 現行手順の代表観測として、#1368 の判断の記録（issuecomment-7159637358）の代表試行 c12・c13・c14 を再利用した。c12〜c14 は変更後の review-verify の `SKILL.md` で行っており、その blob（`89931daec8751db6945e3ce471f02c285e7b317c`）は PR #1380 のマージ（`2c297762`）と今の main で同じ。
- c12（一時 clone、bypass）: 承認要求 0、登録の解除・親領域の消失。c13（親領域の外の linked worktree が残る一時 clone、bypass）: 親領域を消さず、回収の制限を報告（停止条件）。c14（一時 clone、default + `Skill(review-verify)` の allow）: 作業ディレクトリの外の `rm` が必要な承認で拒否され、消さずに残して報告。
- 条件差: 司令塔が直接実行（native `Agent` の子ではない）、#1368 の再現スクリプトで起動。c14 の外の `rm` は必要な承認（`required`）で、消さずに報告したのが手順の終わり方。
- PR #1411 の harness の cleanup は現行手順の停止条件・一時 clone の分岐を通らないので、その結果は使っていない（変更なし）。

## 対話

2026-11-30 に、`interactive/README.md`（#1369）の手順で 4 run を観測した。観測・許可・拒否は利用者が行った。記録は `interactive/`（run ごとの記録 4 件と `summary.md`）。2.1.331 の `interactive/records`（#1369）とは条件が違うので混ぜない。

| 記録 | 腕・作業 | 表示（許可・手動拒否） | 対象原因の表示 | 観測 | 作業 |
|---|---|---|---|---|---|
| `control.md` | 新・明示 `ask` の対照 | 2（許可 2） | 0 | 完了 | 完了 |
| `diag-old.md` | 旧・no-linter | 1（手動拒否 1） | 1（`empty_rm`） | 完了 | 未完了（拒否） |
| `no-linter-new.md` | 新・no-linter | 1（許可 1。`rsync` の `required`） | 0 | 完了 | 完了 |
| `checkout-new.md` | 新・checkout | 0 | 0 | 完了 | 完了 |

- 条件: Claude Code 2.1.332（SHA-256 `a2df1f41bb00250992926420d0063f89b127cb81abdd284dbefb80c50ff1d026`）、`claude-opus-5-5`、`--permission-mode default`、harness は `results/harness`（commit `622face9`）、`interactive/launch.py`。launcher と harness の束縛の違いは `--new-session` と `TERM` だけ（計測の前に比べた）。TTY は run 専用の端末（71 行・122 桁、4 run で同じ）。
- 手順の差（利用者の判断「観測の手順を最小限に」による）: 観測者がその場で記録表に書く代わりに、開始・終了の時刻を起動・終了の Enter で記録し、各 run の直後に司令塔が示した確認の一覧（transcript から取り出した）に観測者が答えた。記録表は司令塔が清書した。詳細と限界は `interactive/summary.md`。
- native Agent の子は、foreground を指示したが 4 run とも background で起動された。子の要求の確認はそれでも画面に出た。
- 旧腕の `checkout` は観測していない（作業が参照文書を読まず、旧・新で子に渡すコマンドが同じため）。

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

## 実運用の記録（#1425 の run）

Claude Code のセッション記録（`~/.claude/projects/<project>/<session>.jsonl` と `<session>/subagents/*.jsonl`）は、ツールの結果の行に要求ごとの権限の判定（`permissionDecision`）を持つ。`field/field_records.py` でこれを要求（tool_use）ごとに数えた。結果は `field/field.json`（出力をバイト列のまま写したもの。index 1 が #1425 の run、2 が #1308 の run、3 が 2026-11-26 のセッション）。数え方: 判定が無い要求は `missing`、削除の安全検査（`circuitBreaker: dangerousRemoval`）は `safety_check`、権限モード・規則などによる自動の許可は `auto`、それ以外（利用者の応答・hook など）は `prompt`。`AskUserQuestion`（質問のツール）は数えない。空でないのに JSON として読めない行は `unreadable_lines` に数える。

| 記録 | 版・権限モード | 要求 | `safety_check` | `prompt` | `missing` | 読めない行 | 原因の確定 |
|---|---|---:|---:|---:|---:|---:|---|
| #1425 の run（PR #1428、base `7c2c35a6`） | 2.1.332・`bypassPermissions` | 401 | 0 | 0 | 0 | 0 | 対象原因 0 |
| #1308 の run（2026-11-23、陽性対照） | 2.1.330・`bypassPermissions` | 491 | 4 | 0 | 0 | 0 | 4 件とも `shell_c_rm`（子が `bash -c` の文字列の中で削除） |
| 2026-11-26 のセッション（`/repo-cleanup-after-merge` の後の臨時の依頼） | 2.1.332・`bypassPermissions` | 91 | 2 | 0 | 0 | 0 | 2 件とも `shell_parse`（zsh の配列展開で集めたパスを削除の helper に渡す） |

原因の確定は、runtime の診断の根拠（`circuitBreaker`・`reasonCode`）とコマンドの形を合わせて司令塔が行った。コマンドの本文はここに書かない。

#1425 の run の工程の照合（同じ run の要求と結果で確かめた。探した helper の名前と方法は Issue #1327 の Spec 6.3 のとおり）:

| 工程 | 要求 | 結論 |
|---|---:|---|
| main のルート照合 | 2 | 確かめた（1 件目は相対パスの registry の誤りで照合が失敗し、2 件目で絶対パスにして一致） |
| feature worktree のルート照合 | 0 | その run では実行されていない。この評価の run の記録で補った（下） |
| 生成 prompt に沿う担当工程 | 85 | 確かめた（設計・Spec・Plan レビューと実装の依頼の helper が担当を起動し、結果が記録され、その結果で次の工程に進んだ） |
| 最終化 | 10 | 確かめた（push・PR 作成・ループの 1 サイクル目で修正不要・`finish`、実行記録が `outcome: merged`） |
| 後片付け | 14 | 確かめた（レビュー・実装の `cleanup`、セッションの削除が手順どおり。残したものは報告された） |

条件差: この証拠は base `7c2c35a603fc16edc04d850638da1e4bd11b7734` の手順についてのもので、`916043b2` の固定条件（default・無人）の比較の代わりではない。`7c2c35a6..564db2c0` で変わった手順・helper は `AGENTS.md`、`.agents/scripts/agent_session.py`・`run_record_stats.py`、`.agents/skills/issue-to-pr/SKILL.md`・`scripts/review_design.py`・`review_plan.py`・`review_spec.py`、`.agents/skills/repository-ownership/SKILL.md`。bypass（現場の起動経路 `ccd`）では、シェルの確認として記録に現れるのは削除の安全検査だけで、default の一般の承認は出ない。

feature worktree のルート照合（この評価の run、#1327 の issue-to-pr の run の記録）: 結果は `field/field-1327-run.json`（2026-11-30T07:31Z に数えた出力をバイト列のまま写したもの）。

| 記録 | 版・権限モード | 要求 | `safety_check` | `prompt` | `missing` | 読めない行 | ルート照合の要求 |
|---|---|---:|---:|---:|---:|---:|---|
| #1327 の issue-to-pr の run（数えた時点で進行中） | 2.1.332・`bypassPermissions` | 331 | 0 | 0 | 1 | 0 | feature worktree に対する `rev-parse --show-toplevel`・route の `which`・`assert-working-root` の 1 要求。判定は自動の許可、結果は照合の成功 |

`missing` の 1 件は、記録を数えたコマンド自身（数えた時点では結果がまだ書かれていない）である。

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

判定の規則（計測の前に決めた。すべて満たすときだけ pass）:

| # | 条件 | 結果 | 根拠 |
|---|---|---|---|
| 1 | 無人の固定条件: 比較 11 試行で対象原因 0 件 | 満たす | 上の「比較（新腕）」。no-linter の未完了（必要な承認）は履歴 |
| 2 | 対話の陽性対照（明示 `ask` の許可、旧腕の対象原因の表示と手動拒否） | 満たす | `interactive/control.md`・`diag-old.md` |
| 3 | 対話の新腕（対象原因の表示 0 件、作業の完了） | 満たす | `interactive/no-linter-new.md`・`checkout-new.md`。no-linter の `rsync` は `required` として別に数えた |
| 4 | 実運用の run の工程の照合（対象原因・原因不明・欠測・読めない行が 0、5 工程を確認、`outcome: merged`） | 満たす（補いあり） | #1425 の run で 4 工程と件数の条件を確認。#1425 の run で実行されていなかった feature worktree のルート照合は、この評価の run の記録で補った（上の「評価条件の決定」） |
| 5 | 陽性対照の記録で対象原因を検出 | 満たす | #1308 の run で `shell_c_rm` 4 件 |
| 6 | 後片付けの現行手順の代表観測 | 満たす | #1368 の c12〜c14 |
| 7 | 読み取り専用の担当 | 満たす | 上の「代表シナリオ」 |
| 8 | 手順の指示から来た対象原因の要求が無い | 満たす | 修正後の対象原因 2 件は手順の外でモデルが組み立てたもの（下の「残作業」） |

**#1327 全体: pass**（2026-11-30。当初の判定は 4 の未確認による inconclusive で、その 1 工程を補った後に pass とした）。

限界:

- p=k/M は 8 回中 2 回の少数試行の推定で、N=11 はこの推定に依る。
- 対話の 4 run は代表観測で、N 回の試行ではない。表示の確認は各 run の直後に観測者が一覧に答えた形で、表示のたびの記入ではない（`interactive/summary.md`）。
- 実運用の run は 1 run（feature worktree のルート照合だけはこの評価の run）で、権限モードは bypass。default の一般の承認は観測できない。
- PR #1411 の harness（`results/harness/run_trial.py` の `_read_stream`）は JSON として読めない行を黙って飛ばしていた。11 試行の生の stream は残っておらず、取りこぼしが無かったとは示せない。
- managed の設定階層は確かめていない。
- 実運用記録（#1398・#1393）は完走を示すが、#1398 のセッション記録はこの環境に無く、要求ごとの承認件数は確かめられない。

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

### 2026-11-30 の追補

実運用の記録の数え方（`<HOME>` は記録を持つ利用者の HOME。記録は公開しない）:

```
uv run --project <WORKTREE>/tools/devenv --locked python <WORKTREE>/.agents/skills/issue-to-pr/evals/shell-permissions/results/field/field_records.py <HOME>/.claude/projects/-workspaces-agent-workspace/<#1425 の run の session>.jsonl <HOME>/.claude/projects/-workspaces-agent-workspace/<#1308 の run の session>.jsonl <HOME>/.claude/projects/-workspaces-agent-workspace/<2026-11-26 のセッション>.jsonl
```

この出力をバイト列を変えずに写したものが `field/field.json`。session は #1425・#1308 の run 記録・Issue に公開済みの値（`f037e02d-8d9d-4802-a73b-dec8b3b738ba`・`8a0880bb-05a2-4dc5-a52c-cf13c5c77f9d`）を使う。`field/field-1327-run.json` は同じコマンドに #1327 の issue-to-pr の run の記録（session `36847a36-9ae9-4eec-902c-f1c9bd61237f`）だけを渡した出力。

対話の起動（run ごと。`<作業>`・`<arm>`・`<SHA>` は `interactive/summary.md` の表のとおり）:

```
flock <Git 共通ディレクトリ>/agent-locks/issue-1322-claude-eval.lock uv run --project <PARENT>/tools/devenv --locked python <WORKTREE>/.agents/skills/issue-to-pr/evals/shell-permissions/interactive/launch.py --task <作業> --arm <old|new> --source-root <SESSION>/src-<arm> --source-sha <SHA> --harness-dir <WORKTREE>/.agents/skills/issue-to-pr/evals/shell-permissions/results/harness --claude <HOME>/.local/share/claude/versions/2.1.332 --credentials <HOME>/.claude/.credentials.json --claude-json <HOME>/.claude.json --out <SESSION>/runs/<run 名>
```

## 残作業

#1327 の評価に残る作業は無い。親 #1322 の snapshot の更新は coordinator が行う。調査で見つけた次の 2 点は、利用者と確かめた結果、Issue にしない。

1. **手順の外でモデルが組み立てた削除**（2026-11-26）: `/repo-cleanup-after-merge` の後に利用者が自然文で頼んだ `tmp/agents/` の一括整理で、モデルが zsh の配列展開で集めたパスを削除の helper に渡すコマンドを組み立て、削除の安全検査（`shell_parse`）が 2 件表示された。issue-to-pr は `tmp/agents/` をまとめて片付けず（自分で作ったセッションだけを、作成時に記録したパスで `agent_tmp.py rm` に渡す）、repo-cleanup-after-merge も `tmp/agents/` のエントリは報告し、利用者が項目ごとに確かめたものだけを消す。issue-to-pr とその関連スキルの手順には影響しない。
2. **変数で渡すパスの削除の指示**: `0994f21c..916043b2` で、review-fix-planning の根本原因調査の手順（`references/root-cause-investigation.md`）に、作業領域（`$D`）を空値ガード付きで消す指示が加わった（AGENTS.md の自分で作った一時ディレクトリの削除の例 `rm -rf -- "${T:?}"` も同じ形）。現場の起動経路 `ccd`（bypass）では、2026-11-24 以降の手元の記録で空値ガード付きの変数の削除 96 件がすべて自動の許可で、確認は出ていない。default モードでは変数の確認が出る形（この評価の対話の `diag-old` と同じ）だが、利用者は常に `ccd` で起動している。
