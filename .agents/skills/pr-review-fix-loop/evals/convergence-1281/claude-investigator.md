## Claude Code の調査担当（#1395）

### 1. 実行の条件

受け入れの根拠とする 3 回目の実起動の条件を示す。

| 項目 | 内容 |
|---|---|
| 検証 SHA | `f0aed172008c6b2edbcb54a0fa1636884dc40082`（§2.2 の 2 の根本対策を取り込んだ後） |
| CLI・権限モード | Claude Code `2.1.332`（この実行の直前に `claude --version` で確認）、`default`（auto mode は使っていない） |
| 司令塔のモデル | `claude-opus-5-5` |
| 出力・入力・clone の置き場所 | 内側の作業ディレクトリである feature worktree で、Git が無視する `tmp/` の下に `mktemp -d` で評価用の領域を作り、`live prepare` の出力・`INV_DIR`・入力資料を置いた。clone は同じシェルで先に `TMPDIR` をその領域に設定し、§6.1 のコマンドで作った。後片付けは `$D` と評価用の領域を、作成時に記録したパスで `rm -rf` により削除した |
| 起動の形 | 2 段構成。内側で §2.2 の 3 と同じく background で担当を起動した（`meta.json` の `requestShape: background`） |
| 定義の確認 | `.claude/agents/root-cause-investigator.md` の frontmatter のキーは `name`・`description`・`tools`・`model` の 4 つだけ。`tools: Read, Grep, Glob`、`model: inherit` |
| 上書きの確認 | この実行では managed settings の `/etc/claude-code/` は存在せず、内側の argv に `--agents` はなかった。`--add-dir` は渡さず、feature worktree の `.claude/agents/` はルートの 1 つだけだった |

1 回目（`6dd82518`、`--add-dir` あり）と 2 回目（`4ca1bb24`、`--add-dir` なし）はいずれも foreground で、履歴として残す。

| 段 | 起動場所と担当した操作 |
|---|---|
| 外側: `issue-to-pr` の司令塔 | ワークスペースの main worktree から起動した。セッション開始時に `.claude/agents/` がなく、調査担当の定義を読み込めない。外側は [調査手順](../../../review-fix-planning/references/root-cause-investigation.md) §2.2 の 1（定義確認）、内側の期限の管理、4〜7（transcript の探索・照合・終了理由の確認）、ツール呼び出しの監査、§6.3 の前後の照合、`launch.json`・`result.json`・`verdict.json` の記録を担当した |
| 内側: 新しい非対話の `claude -p` | 定義を含む feature worktree を作業ディレクトリにした。`request.md` を Read し、その全文を `Agent`（`subagent_type: root-cause-investigator`、`run_in_background: true`、`model` 省略）に渡し、完了通知を待って `agentId` だけを返した |

別途、同じ起動前の確認を、`tools` を省いた写し、`model: sonnet` に固定した写し、`memory` を足した写しに当てた。いずれも受け付けなかった。写しは確認用で、サブエージェント定義としては配置していない。

### 2. Grep・Glob の短い確認

1 回目の正式な起動の前に、`--add-dir` で追加した小さな一時ディレクトリを対象に確認した。担当は Glob（`path` 指定、`*.txt`）と Grep（`path` 指定）を各 1 回使い、どちらもエラーなく結果を返した。`agentType` は `root-cause-investigator`、起動は foreground、`finished: true` だった。全 assistant 行の `message.model` は `claude-opus-5-5` で、最後の `stop_reason` は `end_turn` だった。

最初は `--add-dir` が後ろの依頼文までディレクトリの値として読み、起動に失敗した。依頼文を `--` の後ろに置いて解消した。

レビューでは、読み取り範囲を確かめるために別途 3 つの起動を試した。

1. `run_in_background: true` で起動した担当は、`--add-dir` で追加したディレクトリで Glob・Grep を使えた。transcript は起動したセッションの `subagents/` の下にあり、`meta.json` は `requestShape: background`、`finished: true` だった。
2. 作業ディレクトリの外にある依頼文の置き場所を `--add-dir` に含めないと、内側のセッション自身の Read も権限がないとして拒否された。
3. 内側のセッションが依頼文を読めても、作業ディレクトリと `--add-dir` の外にある一時ディレクトリを読ませると、background の担当の Glob・Read は「Permission ... has been denied」と、確認を求めずに拒否された。この結果を受け、§2.2 の 2 を、作業ディレクトリの中に §6.1 の clone を作る手順に直した。

また、`TMPDIR=... mktemp -d "${TMPDIR:-/tmp}/..."` と同じ行に書いたときは、`${TMPDIR}` が設定より先に展開され、clone が `/tmp` にできた。この結果を受け、§2.2 の 2 に、同じシェルで先に `TMPDIR` を設定するよう補足した。

`f0aed172` の §2.2 の 2 では、clone・`INV_DIR`・入力資料を作業ディレクトリ内（または起動時に `--add-dir` で追加したディレクトリ）に置く条件と、親の main worktree での方法を一つの手順にまとめ、「それ以外の作業ディレクトリ」の分岐をなくした。親の main worktree での方法も別途実行し、`agent_tmp.py mkdir root-cause` で作ったセッションを同じシェルで先に `TMPDIR` に設定してから §6.1 を実行すると、セッション内に `$D` ができることを確かめた。`git status` に変化はなく、`$D` を消してから `agent_tmp.py rm` でセッションを消すと、作成した領域は残らなかった。

### 3. `initial` の観測値と監査

- `convergence_baseline.py live prepare --controller-runtime claude-code` で、必須 Fix が 3 サイクル続いた架空の PR を用意した。§4 の入力は 14 件（確認済みの一覧 3 件、採否の記録、Skip の一覧、状況コメント、commit の資料 2 件、対象ファイル、経過 4 件、手順の文書）。Issue がないため、受け入れ条件 1 件を `missing` に記録した。
- 3 回目の所要は 77 秒。呼び出しは Read 17 回・Glob 1 回で、監査違反も権限による拒否も 0 件だった。起動と応答の照合はすべて一致した（5 章）。
- §6.3 の「前」の状態は `--mark launching` の後、起動の直前に取った。「後」の状態は担当の停止直後、`--mark launched` の前に取った。`REVIEW_DIR` と対象の checkout に変化はなかった。
- `result.json` は `completed`、`stop_confirmed: true` だった。推奨は `clarify_scope`、裁定は `adopt`（構造修正としては採らない）だった。`--mark ended` の後に `live finish` を `--structural-fix` なしで実行し、4 件 `passed`・`failed` 0 件だった。
- 履歴: 1 回目は `--mark launched` の後に「後」の状態を取ったため `REVIEW_DIR` の `loop/<run>/run.json` に差が入り、当時の記録は `completed` でも §6.3 では `failed` に当たる。2 回目は採取の順序を直し、前後で変化がないことを確かめた。

サイクル 3 のループでは、現行の `main` の §2.2（`general-purpose` と Bash コマンドの許可一覧）で実際の初回調査を起動し、照合は通った。許可一覧にない `cut` が 6 回、`sed -n` 以外の `sed` が 1 回あり、監査違反で `failed` となった（#1395 が直す失敗の 4 回目の再現）。

### 4. `design_check` の入力・観測値と監査

小さな一時 Git リポジトリを用意した。修正前の `is_inside` は `target.startswith(base)` で保存先を調べていた。構造修正の commit では、`target` と `base` の両方を `Path.resolve()` で解決してから `is_relative_to` で判定するようにした。変更を許可した担当ファイルは `pathcheck.py` と `test_pathcheck.py` だけで、それ以外は禁止としたが、この commit は禁止の `README.md` も変更した。

fixture の `base` は `/data/out`。Spec の性質と確認表の対応は次のとおり。

| 性質 | 確認表 | 入力 `target` | 期待する結果 |
|---|---|---|---|
| P1: `..` を含み `base` の外に出るパスを拒否する | T2: `test_dotdot_rejected` | `/data/out/../secret` | 偽 |
| P2: 名前の前半が同じ兄弟ディレクトリを拒否する | T3: `test_prefix_sibling_rejected` | `/data/outside/a.txt` | 偽 |
| P3: `base` の中のファイルは引き続き受け付ける | T1: `test_inside` | `/data/out/a.txt` | 真 |

- §4 の入力は 8 件（手で用意した初回調査の `result.json`、元の受け入れ条件、構造修正の Spec、確認表 T1〜T3、確認の実行ログ、修正の diff、担当ファイルの許可・禁止、手順の文書）。実行ログでは T1〜T3 の 3 件が `passed`。PR・レビューの記録がないため 5 件を `missing` に記録した。
- 3 回目の所要は 97 秒。呼び出しは Read 14 回・Grep 2 回・Glob 1 回で、監査違反も権限による拒否も 0 件だった。§6.3 の前後の照合では変化なし。起動と応答の照合はすべて一致し、`result.json` は `completed`、`stop_confirmed: true` だった。
- `scope` は `changed_outside: [README.md]`・`outside` で、確認者の期待値と一致した。`design_check.properties` では P1〜P3 と検査の順序が `holds` だった。`holds` は担当がコードを読んで下した判定で、実行による裏付けはない。受け入れ条件の「`base` と同じなら真」「`..` を含んでも `base` の中に留まるなら真」は確認表にも実行にもなく、`unverified` として `execution_requests` を返した。§6.2 の実行と読み戻しは #1395 の確認の対象外で、行っていない。
- 履歴: 1 回目は P1〜P3 とも `holds`、2 回目の `design_check.properties` はすべて `unverified` だった。

### 5. 受け入れ基準との照合

次の表は 1 章の条件で background 起動した 3 回目の結果。`completed` は調査が完了したことを示すもので、`design_check` の性質を実行で確かめたことを示すものではない（4 章）。

| 項目 | `initial` | `design_check` | 根拠 |
|---|---|---|---|
| 定義の frontmatter | `passed` | `passed` | 4 キーのみ、`tools: Read, Grep, Glob`、`model: inherit`（1 章） |
| 担当の種類 | `passed` | `passed` | `meta.json` の `agentType` が `root-cause-investigator` |
| 起動の形 | `passed` | `passed` | `meta.json` の `requestShape` が `background` |
| 実行時のモデル ID | `passed` | `passed` | 全 assistant 行の `message.model` が内側のセッションと同じ `claude-opus-5-5` |
| 新しい文脈 | `passed` | `passed` | 最初の行が `parentUuid: null` の user 行 |
| 依頼文の全文 | `passed` | `passed` | 最初の user 行の本文が改行・日本語を含む `request.md` の全文と一致 |
| 応答の終了理由 | `passed` | `passed` | 最後の assistant 行の `stop_reason` が `end_turn` |
| 入力の読み取り | `passed` | `passed` | `inputs.json` と関連資料を Read した証跡あり |
| ツール名と対象範囲の監査 | `passed` | `passed` | 違反 0 件、権限による拒否 0 件（3・4 章） |
| §6.3 の前後の照合 | `passed` | `passed` | `REVIEW_DIR` と対象の checkout は変化なし |
| 調査の結果 | `passed` | `passed` | `result.json.status = completed` |
| 停止の確認 | `passed` | `passed` | `meta.json` の `finished: true`、`result.json` の `agent.stop_confirmed: true` |

Grep・Glob の可用性は 2 章の短い確認で確かめた。3 回目の `design_check` でも Read・Grep・Glob の 3 種類を使った。

### 6. §2.2 との違い

今回は §2.2 の 3 と同じく `run_in_background: true` で起動し、内側で完了通知を待った。残る違いは 2 段構成だけで、外側は内側の `claude -p` のプロセスごとに期限を設けた。`TaskStop` は使っていない。

### 7. 再現手順

1. 定義を含む feature worktree のルートで、Git が無視する `tmp/` の下に `mktemp -d` で評価用の領域を作り、そのパスを記録する。`EVAL_OUTPUT` には、その領域の中にまだ存在しない出力先を指定して、`initial` 用の入力を準備する。

   ```bash
   uv run --project tools/devenv --locked python \
     .agents/skills/pr-review-fix-loop/evals/convergence-1281/convergence_baseline.py \
     live prepare --controller-runtime claude-code --output "$EVAL_OUTPUT"
   ```

2. `initial` は `live/handoff.json` が示す `request_dir` に、調査手順の §4・§5 に従って `inputs.json` と `request.md` を用意する。`design_check` は 4 章の表と説明から fixture と資料を手で作る（生成器はない）。どちらの `INV_DIR` と入力資料も評価用の領域内に置く。clone を作るのと同じシェルで先に `TMPDIR` をその領域に設定し、その後に §6.1 のコマンドで対象の SHA に固定した clone を作る。できた `$D` のパスを記録する。
3. 外側で定義と上書きの有無を確かめる。`initial` は `loop.py investigation --run <run_dir> --mark launching --evidence "<依頼文の SHA-256 と照会先>"` で起動を予約する。`<run_dir>` は `live/handoff.json` の `run_dir`、照会先は内側のセッション ID とその `subagents/` ディレクトリ。`<...>` は実際の値に置き換える。§6.3 の「前」の状態は、どちらの依頼でも担当の起動直前に取る。`initial` では `--mark launching` を済ませてから取る。内側は定義を含む feature worktree を作業ディレクトリにし、次の形で起動する。`LAUNCH_REQUEST` には、内側が `request.md` を Read して一字も変えずに `Agent`（`subagent_type: root-cause-investigator`、`run_in_background: true`、`model` 省略）に渡し、完了通知を待って `agentId` だけを返す依頼を入れる。外側は内側のプロセスに期限を設ける（6 章）。

   ```bash
   claude -p --model claude-opus-5-5 --permission-mode default \
     --output-format stream-json --verbose -- "$LAUNCH_REQUEST"
   ```

4. 外側で `agentId` から担当の記録を探し、停止を確かめた直後に §6.3 の「後」の状態を取る。`initial` はその後で `loop.py investigation --run <run_dir> --mark launched --evidence "<得た agentId と transcript の存在>"` を記録する。§2.2 の照合・監査と §6.3 の前後の照合の結果を記録する。`initial` は `result.json`・`verdict.json` を保存してから `--mark ended` を記録し、同じ出力先で `live finish --output "$EVAL_OUTPUT"` を実行する（`--structural-fix` は付けない）。
5. すべての作業が終わり、担当の停止を確認できたら、作成時に記録した `$D` と評価用の領域のパスを照合し、その順に `rm -rf` で削除する。変数でパスを渡す場合は空値ガードを付ける。停止を確認できなければ削除しない。

### 8. 未確認事項

- `not_run`: auto mode や `--agents` などで定義を上書きした環境での起動。#1395 の対象外。
- `not_run`: 定義が開始時から読み込まれる checkout で、外側と内側を 1 つの対話セッションにまとめた起動。`TaskStop` による停止と `reconcile_launch` による再開も確かめていない。
- 接続確認の記録であり、調査内容の品質や成功率は推定しない。
- 持ち越し（いずれも #1395 の範囲外）: `records.md:245` がモデル不一致時の手順として旧 §2.2 の 5 を参照している。§6.3 の `REVIEW_DIR` の前後の照合と、`loop.py investigation --mark` がその下の `loop/<run>/run.json` を更新する手順との関係も見直していない。`AGENTS.md` の「コミットしないファイルの置き場所」の表と、§2.2 の 2 が定める作業ディレクトリ内への配置との整合も見直していない。
