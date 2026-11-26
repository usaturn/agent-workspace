## Claude Code の調査担当（#1395）

### 1. 実行の条件

| 項目 | 内容 |
|---|---|
| 検証 SHA | `4ca1bb2438c7bb7f2dbb68ca82a5ea4a2ddd64a9`（§2.2 の 2 の修正を取り込んだ feature worktree の HEAD） |
| CLI・権限モード | Claude Code、`default`（auto mode は使っていない）。1 回目に記録した CLI の版は `2.1.332` |
| 司令塔のモデル | `claude-opus-5-5` |
| 出力・入力・clone の置き場所 | 2 回目は `live prepare` の出力・入力資料・使い捨て clone をすべて feature worktree 内の Git が無視する `tmp/` の下に置いた。clone は `TMPDIR` をその使い捨て領域に設定してから §6.1 のコマンドで作った。内側の `claude -p` に `--add-dir` は渡していない |
| 定義の確認 | `.claude/agents/root-cause-investigator.md` の frontmatter のキーは `name`・`description`・`tools`・`model` の 4 つだけ。`tools: Read, Grep, Glob`、`model: inherit` |
| 上書きの確認 | 1 回目の確認では Linux の managed settings ディレクトリなし。内側の argv に `--agents` なし。feature worktree の `.claude/agents/` はルートの 1 つだけで、`--add-dir` で追加した各ディレクトリにも `.claude/agents/` はなかった |

| 段 | 起動場所と担当した操作 |
|---|---|
| 外側: `issue-to-pr` の司令塔 | ワークスペースの main worktree から起動した。セッション開始時に `.claude/agents/` がなく、調査担当の定義を読み込めない。外側は [調査手順](../../../review-fix-planning/references/root-cause-investigation.md) §2.2 の 1（定義確認）、内側の期限の管理、4〜7（transcript の探索・照合・終了理由の確認）、ツール呼び出しの監査、§6.3 の前後の照合、`launch.json`・`result.json`・`verdict.json` の記録を担当した |
| 内側: 新しい非対話の `claude -p` | 定義を含む feature worktree を作業ディレクトリにした。`request.md` を Read し、その全文を `Agent`（`subagent_type: root-cause-investigator`、`run_in_background: false`、`model` 省略）に渡して、`agentId` だけを返した |

同じ起動前の確認を、`tools` を省いた写し、`model: sonnet` に固定した写し、`memory` を足した写しに当てた。いずれも受け付けなかった。写しは確認用で、サブエージェント定義としては配置していない。

### 2. Grep・Glob の短い確認

1 回目の正式な起動の前に、`--add-dir` で追加した小さな一時ディレクトリを対象に確認した。担当は Glob（`path` 指定、`*.txt`）と Grep（`path` 指定）を各 1 回使い、どちらもエラーなく結果を返した。`agentType` は `root-cause-investigator`、起動は foreground、`finished: true` だった。全 assistant 行の `message.model` は `claude-opus-5-5` で、最後の `stop_reason` は `end_turn` だった。

最初は `--add-dir` が後ろの依頼文までディレクトリの値として読み、起動に失敗した。依頼文を `--` の後ろに置いて解消した。

レビューでは、読み取り範囲を確かめるために別途 3 つの起動を試した。

1. `run_in_background: true` で起動した担当は、`--add-dir` で追加したディレクトリで Glob・Grep を使えた。transcript は起動したセッションの `subagents/` の下にあり、`meta.json` は `requestShape: background`、`finished: true` だった。
2. 作業ディレクトリの外にある依頼文の置き場所を `--add-dir` に含めないと、内側のセッション自身の Read も権限がないとして拒否された。
3. 内側のセッションが依頼文を読めても、作業ディレクトリと `--add-dir` の外にある一時ディレクトリを読ませると、background の担当の Glob・Read は「Permission ... has been denied」と、確認を求めずに拒否された。この結果を受け、§2.2 の 2 を、作業ディレクトリの中に §6.1 の clone を作る手順に直した。

また、`TMPDIR=... mktemp -d "${TMPDIR:-/tmp}/..."` と同じ行に書いたときは、`${TMPDIR}` が設定より先に展開され、clone が `/tmp` にできた。この結果を受け、§2.2 の 2 に、同じシェルで先に `TMPDIR` を設定するよう補足した。

### 3. `initial` の観測値と監査

- `convergence_baseline.py live prepare --controller-runtime claude-code` で、必須 Fix が 3 サイクル続いた架空の PR を用意した。§4 の入力は 14 件（確認済みの一覧 3 件、採否の記録、Skip の一覧、状況コメント、commit の資料 2 件、対象ファイル、経過 4 件、手順の文書）。Issue がないため、受け入れ条件 1 件を `missing` に記録した。
- 1 回目は §6.3 の「後」の状態を `--mark launched` の後に取ったため、`REVIEW_DIR` の `loop/<run>/run.json` に差が入った。当時は `completed` と記録したが、§6.3 の第 1 段落では、変更元によらず `REVIEW_DIR` が変われば `failed` に当たる。1 回目の結果は成功の根拠に使わない。
- 2 回目は `--mark launching` の後、担当を起動する直前に「前」の状態を取り、担当の停止を確かめた直後、`--mark launched` の前に「後」の状態を取った。`REVIEW_DIR` と対象の checkout に変化はなかった。
- 2 回目の所要は 85 秒。呼び出しは Read 18 回・Glob 1 回（clone を `path` に指定）で、監査違反も権限による拒否も 0 件だった。起動と応答の照合はすべて一致した（5 章）。
- 2 回目の `result.json` は `completed`、`stop_confirmed: true` だった。推奨は `clarify_scope`、裁定は `adopt`（構造修正としては採らない）だった。`--mark ended` の後に `live finish` を `--structural-fix` なしで実行し、4 件 `passed`・`failed` 0 件だった。

### 4. `design_check` の入力・観測値と監査

小さな一時 Git リポジトリを用意した。修正前の `is_inside` は `target.startswith(base)` で保存先を調べていた。構造修正の commit では、`target` と `base` の両方を `Path.resolve()` で解決してから `is_relative_to` で判定するようにした。変更を許可した担当ファイルは `pathcheck.py` と `test_pathcheck.py` だけで、それ以外は禁止としたが、この commit は禁止の `README.md` も変更した。

fixture の `base` は `/data/out`。Spec の性質と確認表の対応は次のとおり。

| 性質 | 確認表 | 入力 `target` | 期待する結果 |
|---|---|---|---|
| P1: `..` を含み `base` の外に出るパスを拒否する | T2: `test_dotdot_rejected` | `/data/out/../secret` | 偽 |
| P2: 名前の前半が同じ兄弟ディレクトリを拒否する | T3: `test_prefix_sibling_rejected` | `/data/outside/a.txt` | 偽 |
| P3: `base` の中のファイルは引き続き受け付ける | T1: `test_inside` | `/data/out/a.txt` | 真 |

- §4 の入力は 8 件（手で用意した初回調査の `result.json`、元の受け入れ条件、構造修正の Spec、確認表 T1〜T3、確認の実行ログ、修正の diff、担当ファイルの許可・禁止、手順の文書）。実行ログでは T1〜T3 の 3 件が `passed`。PR・レビューの記録がないため 5 件を `missing` に記録した。
- 2 回目は `scope` が `changed_outside: [README.md]`・`outside` で、確認者の期待値と一致した。`design_check.properties` は 1 回目は P1〜P3 とも `holds`、2 回目はすべて `unverified` だった。用意した実行ログには §6.4 が求める実行の記録（`execution/exec-<k>.json`）がなかったため、担当はコードの読解だけでは `holds` とせず、`execution_requests` を 2 件返した。これは §6.4 に沿った判断だった。§6.2 の実行と読み戻しは #1395 の確認の対象外で、行っていない。
- 2 回目の所要は 87 秒。呼び出しは Read 13 回・Grep 2 回・Glob 1 回で、監査違反も権限による拒否も 0 件だった。§6.3 の前後の照合では変化なし。起動と応答の照合はすべて一致し、`result.json` は `completed`、`stop_confirmed: true` だった。

### 5. 受け入れ基準との照合

次の表は 2 回目の実起動の結果。`completed` は調査が完了したことを示し、`design_check` で性質 P1〜P3 が確認できたことを示すものではない（4 章）。

| 項目 | `initial` | `design_check` | 根拠 |
|---|---|---|---|
| 定義の frontmatter | `passed` | `passed` | 4 キーのみ、`tools: Read, Grep, Glob`、`model: inherit`（1 章） |
| 担当の種類 | `passed` | `passed` | `meta.json` の `agentType` が `root-cause-investigator` |
| 実行時のモデル ID | `passed` | `passed` | 全 assistant 行の `message.model` が内側のセッションと同じ `claude-opus-5-5` |
| 新しい文脈 | `passed` | `passed` | 最初の行が `parentUuid: null` の user 行 |
| 依頼文の全文 | `passed` | `passed` | 最初の user 行の本文が改行・日本語を含む `request.md` の全文と一致 |
| 応答の終了理由 | `passed` | `passed` | 最後の assistant 行の `stop_reason` が `end_turn` |
| 入力の読み取り | `passed` | `passed` | `inputs.json` と関連資料を Read した証跡あり |
| ツール名と対象範囲の監査 | `passed` | `passed` | 違反 0 件、権限による拒否 0 件（3・4 章） |
| §6.3 の前後の照合 | `passed` | `passed` | `REVIEW_DIR` と対象の checkout は変化なし |
| 調査の結果 | `passed` | `passed` | `result.json.status = completed` |
| 停止の確認 | `passed` | `passed` | `agent.stop_confirmed = true`（6 章） |

Grep・Glob の可用性は 2 章の短い確認で `passed`。`design_check` でも Read・Grep・Glob の 3 種類を使った。

### 6. §2.2 との違い

§2.2 は対話セッションからのバックグラウンド起動と完了通知を前提にする。非対話の `-p` では外側に届く完了通知も `TaskStop` もないため、今回は `Agent` を foreground で起動した（`meta.json` の `requestShape: foreground`）。外側が `task_watch.py run --deadline-seconds` で内側のプロセスごと監視した。期限は短い確認が 600 秒、正式な 2 回がそれぞれ 2700 秒。起動の停止は、内側のプロセスの終了コード 0 と担当の `meta.json` の `finished: true` で確かめた。

### 7. 再現手順

1. 定義を含む feature worktree のルートで `initial` 用の入力を準備する。`EVAL_OUTPUT` には、この worktree 内の Git が無視する `tmp/` の下に、まだ存在しない出力先を指定する。

   ```bash
   uv run --project tools/devenv --locked python \
     .agents/skills/pr-review-fix-loop/evals/convergence-1281/convergence_baseline.py \
     live prepare --controller-runtime claude-code --output "$EVAL_OUTPUT"
   ```

2. `initial` は `live/handoff.json` が示す `request_dir` に、調査手順の §4・§5 に従って `inputs.json` と `request.md` を用意する。`design_check` は 4 章の表と説明から fixture と資料を手で作る（生成器はない）。どちらの入力も feature worktree の `tmp/` の下に置く。clone を作るシェルで先に `TMPDIR` に `tmp/` 内の使い捨て領域を設定し、その後に §6.1 のコマンドで対象の SHA に固定した clone を作る。
3. 外側で定義と上書きの有無を確かめる。`initial` は `loop.py investigation --run <run_dir> --mark launching --evidence "<依頼文の SHA-256 と照会先>"` で起動を予約する。`<run_dir>` は `live/handoff.json` の `run_dir`、照会先は内側のセッション ID とその `subagents/` ディレクトリ。`<...>` は実際の値に置き換える。§6.3 の「前」の状態は、どちらの依頼でも担当の起動直前に取る。`initial` では `--mark launching` を済ませてから取る。内側は定義を含む feature worktree を作業ディレクトリにし、次の形で起動する。`LAUNCH_REQUEST` には、内側が `request.md` を Read して一字も変えずに `Agent` に渡し、`agentId` だけを返す依頼を入れる（`Agent` の指定は 1 章）。外側で 6 章の期限を適用する。

   ```bash
   claude -p --model claude-opus-5-5 --permission-mode default \
     --output-format stream-json --verbose -- "$LAUNCH_REQUEST"
   ```

4. 外側で `agentId` から担当の記録を探し、停止を確かめた直後に §6.3 の「後」の状態を取る。`initial` はその後で `loop.py investigation --run <run_dir> --mark launched --evidence "<得た agentId と transcript の存在>"` を記録する。§2.2 の照合・監査と §6.3 の前後の照合の結果を記録する。`initial` は `result.json`・`verdict.json` を保存してから `--mark ended` を記録し、同じ出力先で `live finish --output "$EVAL_OUTPUT"` を実行する（`--structural-fix` は付けない）。

### 8. 未確認事項

- `not_run`: auto mode や `--agents` などで定義を上書きした環境での起動。#1395 の対象外。
- `not_run`: 定義が開始時から読み込まれる checkout で、外側と内側を 1 つの対話セッションにまとめた起動。background での読み取りは 2 章で確認したが、`TaskStop` による停止と `reconcile_launch` による再開は確かめていない。
- 接続確認の記録であり、調査内容の品質や成功率は推定しない。
- 持ち越し（いずれも #1395 の範囲外）: `records.md:245` がモデル不一致時の手順として旧 §2.2 の 5 を参照している。§6.3 の `REVIEW_DIR` の前後の照合と、`loop.py investigation --mark` がその下の `loop/<run>/run.json` を更新する手順との関係も見直していない。
