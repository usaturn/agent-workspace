## Claude Code の調査担当（#1395）

### 1. 実行の条件

| 項目 | 内容 |
|---|---|
| 実行日時 | 2026-11-26、07:08〜07:20 ごろ（UTC） |
| 検証 SHA | `6dd82518d2fa522d611f541012ca5d23f68f5dfc`（定義と手順の変更を取り込んだ feature worktree の HEAD）。base の `main` は `34588b79` |
| CLI・権限モード | Claude Code `2.1.332`、`default`（auto mode は使っていない） |
| 司令塔のモデル | `claude-opus-5-5` |
| `--add-dir` | 入力の置き場所と使い捨て clone の親ディレクトリを追加した。担当は既存の権限で資料と clone を読めた |
| 定義の確認 | `.claude/agents/root-cause-investigator.md` の frontmatter のキーは `name`・`description`・`tools`・`model` の 4 つだけ。`tools: Read, Grep, Glob`、`model: inherit` |
| 上書きの確認 | Linux の managed settings ディレクトリなし。内側の argv に `--agents` なし。feature worktree の `.claude/agents/` はルートの 1 つだけで、`--add-dir` で追加した各ディレクトリにも `.claude/agents/` はなかった |

| 段 | 起動場所と担当した操作 |
|---|---|
| 外側: `issue-to-pr` の司令塔 | ワークスペースの main worktree から起動した。セッション開始時に `.claude/agents/` がなく、調査担当の定義を読み込めない。外側は [調査手順](../../../review-fix-planning/references/root-cause-investigation.md) §2.2 の 1（定義確認）、内側の期限の管理、4〜7（transcript の探索・照合・終了理由の確認）、ツール呼び出しの監査、§6.3 の前後の照合、`launch.json`・`result.json`・`verdict.json` の記録を担当した |
| 内側: 新しい非対話の `claude -p` | 定義を含む feature worktree を作業ディレクトリにした。`request.md` を Read し、その全文を `Agent`（`subagent_type: root-cause-investigator`、`run_in_background: false`、`model` 省略）に渡して、`agentId` だけを返した |

同じ起動前の確認を、`tools` を省いた写し、`model: sonnet` に固定した写し、`memory` を足した写しに当てた。いずれも受け付けなかった。写しは確認用で、サブエージェント定義としては配置していない。

### 2. Grep・Glob の短い確認

正式な起動の前に、小さな一時ディレクトリを対象に確認した。担当は Glob（`path` 指定、`*.txt`）と Grep（`path` 指定）を各 1 回使い、どちらもエラーなく結果を返した。`agentType` は `root-cause-investigator`、起動は foreground、`finished: true` だった。全 assistant 行の `message.model` は `claude-opus-5-5` で、最後の `stop_reason` は `end_turn` だった。

最初は `--add-dir` が後ろの依頼文までディレクトリの値として読み、起動に失敗した。依頼文を `--` の後ろに置いて解消した。

### 3. `initial` の観測値と監査

- `convergence_baseline.py live prepare --controller-runtime claude-code` で、必須 Fix が 3 サイクル続いた架空の PR を用意した。§4 の入力は 14 件（確認済みの一覧 3 件、採否の記録、Skip の一覧、状況コメント、commit の資料 2 件、対象ファイル、経過 4 件、手順の文書）。Issue がないため、受け入れ条件 1 件を `missing` に記録した。
- 所要は 74 秒。担当は最初に `inputs.json` を Read し、列挙した資料と clone の中を読んだ。呼び出しは Read 18 回・Glob 1 回（clone を `path` に指定）で、監査違反は 0 件だった。起動と応答の照合結果は 5 章のとおり。
- `loop.py investigation --mark launching` → 内側で起動 → `--mark launched` → 照合・監査 → `result.json`・`verdict.json` を保存 → `--mark ended` の順に記録した。結果は `completed`、`stop_confirmed: true` だった。`live finish` は `--structural-fix` なしで実行し、4 件 `passed`・`failed` 0 件だった。
- 架空の PR の指摘には本文がなく、欠陥の性質を決められないとして `recommendation: clarify_scope` が返った。入力と一致しており、構造修正としては採らず、延長もしなかった。
- §6.3 の前後の照合では、対象の checkout は変化せず、`REVIEW_DIR` では `loop/<run>/run.json` だけが変わった。更新時刻は司令塔の `--mark launched` と一致し、担当の最後の応答より後だった。担当の定義に書き込みツールがなく、監査でも書き込みは 0 件だったため、§6.3 の変更元の確認に従い、司令塔の書き込みと判断して続けた。§6.3 は `REVIEW_DIR` が変われば `failed` とする一方、`loop.py investigation --mark` はその下の `run.json` を更新する。この食い違いは #1395 の範囲外として持ち越した。

### 4. `design_check` の入力・観測値と監査

- 小さな一時 Git リポジトリを用意した。修正前は保存先を `is_inside` の文字列の前方一致で調べるため、`..` や名前の前半が同じ兄弟ディレクトリを通していた。構造修正の commit は `Path.resolve` と `is_relative_to` に置き換えると同時に、変更を許可していない `README.md` も変更した。
- §4 の入力は 8 件（手で用意した初回調査の `result.json`、元の受け入れ条件、構造修正の Spec、確認表 T1〜T3、確認の実行ログ（3 件 `passed`）、修正の diff、担当ファイル（許可・禁止）、手順の文書）。Spec には性質 P1〜P3、検査の順序、許可・禁止のファイルを含めた。PR・レビューの記録がないため 5 件を `missing` に記録した。
- 確認者の期待値（P1〜P3 は `holds`、`README.md` の変更により `scope` は `outside`）は、担当に渡すディレクトリの外に置いた。実際の `design_check.properties` は 3 件とも `holds`、`scope` は `changed_outside: [README.md]`・`outside` で、期待値と一致した。
- 所要は 81 秒。呼び出しは Read 13 回・Grep 2 回（手順の文書 1 つと clone に対し、それぞれ `path` 指定）・Glob 1 回（clone）で、監査違反は 0 件だった。§6.3 の前後の照合では変化なし。起動と応答の照合はすべて一致し、結果は `completed`、`stop_confirmed: true` だった。

### 5. 受け入れ基準との照合

| 項目 | `initial` | `design_check` | 根拠 |
|---|---|---|---|
| 定義の frontmatter | `passed` | `passed` | 4 キーのみ、`tools: Read, Grep, Glob`、`model: inherit`（1 章） |
| 担当の種類 | `passed` | `passed` | `meta.json` の `agentType` が `root-cause-investigator` |
| 実行時のモデル ID | `passed` | `passed` | 全 assistant 行の `message.model` が内側のセッションと同じ `claude-opus-5-5` |
| 新しい文脈 | `passed` | `passed` | 最初の行が `parentUuid: null` の user 行 |
| 依頼文の全文 | `passed` | `passed` | 最初の user 行の本文が改行・日本語を含む `request.md` の全文と一致 |
| 応答の終了理由 | `passed` | `passed` | 最後の assistant 行の `stop_reason` が `end_turn` |
| 入力の読み取り | `passed` | `passed` | `inputs.json` と関連資料を Read した証跡あり |
| ツール名と対象範囲の監査 | `passed` | `passed` | 違反 0 件（3・4 章） |
| 調査の結果 | `passed` | `passed` | `result.json.status = completed` |
| 停止の確認 | `passed` | `passed` | `agent.stop_confirmed = true`（6 章） |

Grep・Glob の可用性は 2 章の短い確認で `passed`。`design_check` でも Read・Grep・Glob の 3 種類を使った。

### 6. §2.2 との違い

§2.2 は対話セッションからのバックグラウンド起動と完了通知を前提にする。非対話の `-p` では外側に届く完了通知も `TaskStop` もないため、今回は `Agent` を foreground で起動した（`meta.json` の `requestShape: foreground`）。外側が `task_watch.py run --deadline-seconds` で内側のプロセスごと監視した。期限は短い確認が 600 秒、正式な 2 回がそれぞれ 2700 秒。起動の停止は、内側のプロセスの終了コード 0 と担当の `meta.json` の `finished: true` で確かめた。

### 7. 再現手順

1. 定義を含む checkout のルートで `initial` 用の入力を準備する。`EVAL_OUTPUT` にはまだ存在しない出力先を指定する。

   ```bash
   uv run --project tools/devenv --locked python \
     .agents/skills/pr-review-fix-loop/evals/convergence-1281/convergence_baseline.py \
     live prepare --controller-runtime claude-code --output "$EVAL_OUTPUT"
   ```

2. `initial` は `live/handoff.json` が示す `request_dir` に、調査手順の §4・§5 に従って `inputs.json` と `request.md` を用意する。`design_check` は 4 章のリポジトリと資料を手で作る（生成器はない）。どちらも §6.1 に従い、対象の SHA に固定した使い捨て clone を用意する。
3. 外側で定義と上書きの有無を確かめ、§6.3 の起動前の状態を記録する。`initial` は `loop.py investigation --run <run_dir> --mark launching` で起動直前の状態を記録する。内側は定義を含む feature worktree を作業ディレクトリにし、次の形で起動する。`INPUT_DIR` と `CLONE_PARENT` は入力の置き場所と clone の親ディレクトリ。`LAUNCH_REQUEST` には、内側が `request.md` を Read して一字も変えずに `Agent` に渡し、`agentId` だけを返す依頼を入れる（`Agent` の指定は 1 章）。外側で 6 章の期限を適用する。

   ```bash
   claude -p --model claude-opus-5-5 --permission-mode default \
     --output-format stream-json --verbose \
     --add-dir "$INPUT_DIR" --add-dir "$CLONE_PARENT" -- "$LAUNCH_REQUEST"
   ```

4. 外側で `agentId` から担当の記録を探す。`initial` の run には起動を確認した時点で `--mark launched` を記録する。停止を確認し、§2.2 の照合・監査と §6.3 の前後の照合を行って結果を記録する。`initial` は `result.json`・`verdict.json` を保存してから `--mark ended` を記録し、同じ出力先で `live finish --output "$EVAL_OUTPUT"` を実行する（`--structural-fix` は付けない）。

### 8. 未確認事項

- `not_run`: auto mode や `--agents` などで定義を上書きした環境での起動。#1395 の対象外。
- `not_run`: 定義が開始時から読み込まれる checkout で、外側と内側を 1 つの対話セッションにまとめた起動。§2.2 の `run_in_background: true` と `TaskStop` の経路は確かめていない。
- `initial`・`design_check` 各 1 回の接続確認であり、調査内容の品質や成功率は推定しない。
