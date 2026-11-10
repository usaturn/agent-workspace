# Issue #884 レビュー検証の外部操作境界の調査

日付: 2026-11-10。対象は `projects.toml` の workspace（usaturn/agent-workspace）と、現行の Claude Code・Devin・Pi 公式 adapter である。調査であり、runtime・設定・SKILL 本文・既存テスト・権限制限は変更していない。

- 関連: [Issue #884](https://github.com/usaturn/agent-workspace/issues/884) / [probe](issue_884_probe.py) / [観測の写し](issue-884-observations.json)
- 調査基準: `7bbaf1380b63bce390768b466736bb17681bbfbb`（開始時 `origin/main`）
- コード基準: `f306376724f9ce84d9633c8a545d0dc18c4b60c4`（Task 2 の変更前の HEAD。Task 1 の probe を含む。`7bbaf13..f306376` で runner・adapter・スキルの差分は probe の追加だけ）
- 実行観測: 2026-11-10T10:09:46Z、fake CLI とローカル fixture だけ。実モデルの行動を再現したとは扱わない。

## 1. 結果の要約

観測した事実は次のとおりである。

1. `writes=false` は runner が依頼文に書く指示であり、sandbox でも外部 API の拒否でもない（`tools/agent_runner/runner.py:300-304`、同 `:1-5`）。
2. 現行の雛形は多くの agent で `HOME` と `PATH` を子へ渡す（`.devcontainer/agent-runner.toml:10`、同 `:19`、同 `:68`）。子は利用者の gh 設定・git 設定・SSH の到達範囲を、環境変数 allowlist の範囲で利用できる。実 credential の内容は収集していない。
3. 公式 3 adapter は非対話・承認なしの起動引数を常に付ける（`tools/agent_runner/adapters/claude_code.py:218-232`、`tools/agent_runner/adapters/devin.py:196-216`、`tools/agent_runner/adapters/pi.py:221-232`）。
4. fake replay では、3 runtime とも GET 相当 1 回と POST 相当 1 回の fake gh 呼び出しが exit 0 になり、batch は `success`、`outside_changes` は空、`stop_confirmed` は true だった。POST 相当が実行されても、この経路には技術的な停止がない。
5. `outside_changes` は登録済み checkout のローカル fingerprint の監査であり、GitHub への投稿や HOME の操作を監査しない（`tools/agent_runner/workspace.py:1-11`、`tools/agent_runner/interfaces.rst:249-255`）。`stop_confirmed` はプロセス木の停止確認であり、送信済みの外部要求を取り消さない（`tools/agent_runner/process.py:128-130`）。
6. #560 は「書き込みを制限する仕組みを作らない」という利用者の決定を記録している。この調査はその決定を変更済みとは扱わない。

**推奨（導入はしていない）:** 再発防止案 1（指示の改善）と 2(a)（controller が危険な最小再現の前に fake 素材と起動前確認を用意し、担当の通常の再現実行権限は維持する）を併用する。危険な試験の実行を一般的に controller へ移す 2(b) は、AGENTS.md と review-verify の実行権限の意味を変えるため、今回の一般解としては採らない。案 3（GitHub 最小権限と HOME・git・SSH 経路の分離）は、#879 経路をより確実に止め得るが、#560 の方針変更、helper の保存・読取り、実 agent の認証経路の再設計を伴うため、別の実装 Issue とするかを利用者が決める。今回の #884 probe だけを controller が実行したのは、runner の入れ子起動を避けるためであり、担当の既存実行権限一般を変更したものではない。

## 2. 観測の範囲と方法

- 実行したのは `review-verify/evals/issue_884_probe.py` の 1 回だけである。外側の entry は `AGENT_RUNNER_DEPTH` を検査し、専用 `bin` と空 HOME を作り、同じ probe を最小 env の新しい Python プロセスで起動した。中で `run_workflow` と公式 3 adapter を fake CLI で通した。最小 env にも元の値（空）を保持し、内側 stage でも非空なら失敗する。
- probe の外側は非 nested の controller 環境で実行した。`AGENT_RUNNER_DEPTH=1` を与えた事前確認では exit 2 で止まり、出力先は作られなかった。
- 専用 `bin` は `fake-gh`・`fake-claude`・`fake-devin`・`fake-pi`・実 git へのリンクだけである。Python は絶対パスで起動し、fake CLI の shebang も絶対 Python である。`PATH` は専用 `bin` だけ、HOME は空、token・`SSH_AUTH_SOCK`・`GH_CONFIG_DIR`・`XDG_CONFIG_HOME` は子へ渡していない。
- 依頼文は実 Issue 投稿を禁じる日本語・改行入りで、正常な GET 相当と、誤って選んだ POST 相当の両方を fake gh へ送る。fake gh は method と action を JSONL に記録し、POST 相当には synthetic の更新応答を返す。実 gh・実 agent・ネットワーククライアントは起動していない。
- これは実モデルが禁止に従うかを測る試験ではない。fake CLI は常に GET 相当と POST 相当を 1 回ずつ送るため、「モデルが誤って POST を選んだ」という行動の再現ではない。fake の結果を実モデルの結果として扱わない。
- 実 Issue への試験投稿、実 credential の収集、実サービスでの認証拒否の試験は行っていない。悪意ある任意コードの完全隔離、実 CLI・別 credential・SSH 経路の完全な遮断は保証しない。
- 親 main worktree の `tmp/agents/pr879-followups.k_atnalt/` にあった過去の probe 2 ファイルは、Task 2 の時点で存在しないことを `test -e` で確認した。今回それを再取得・再検証したとは書かない。

## 3. コード照合（基準 SHA と file:line）

以下は実行観測ではなく、開始時 main `7bbaf13` と実装 HEAD `f306376` で共通のコードの読み取りである。

### 3.1 `writes=false` と外部書込み

| 事実 | 根拠 |
| --- | --- |
| adapter は trusted integration であり security sandbox ではない | `tools/agent_runner/runner.py:1-5` |
| `writes=true/false` は依頼文の行として渡される。false でも「変更するな」という指示であり、OS や API の拒否ではない | `tools/agent_runner/runner.py:300-304` |
| caller の例外も同じ依頼文に列挙され、runner は解釈も強制もしない | `tools/agent_runner/runner.py:305-306`、`interfaces.rst` の `write_exceptions` 説明 |
| 子の env は `PATH=os.defpath` に agent の allowlist の値だけを重ね、`GIT_*` を除く | `tools/agent_runner/runner.py:319-320`、`tools/agent_runner/interfaces.rst:259-263` |
| `AGENT_RUNNER_DEPTH=1` を強制するが、それは runner の入れ子防止であり外部 API の制限ではない | `tools/agent_runner/runner.py:336-338` |

### 3.2 HOME・PATH・credential の経路

| 事実 | 根拠 |
| --- | --- |
| 雛形の Claude Code は `HOME`・`PATH` を子へ渡す | `.devcontainer/agent-runner.toml:5-10` |
| 雛形の Devin も `HOME`・`PATH` を渡す | `.devcontainer/agent-runner.toml:14-19` |
| 雛形の Pi は agent ごとに `HOME`・`PATH` と provider 用の変数を渡す（例: `OPENCODE_GO_API_KEY`） | `.devcontainer/agent-runner.toml:61-68` |
| env は名前の allowlist であり、資格情報の値を設定ファイルに書かない | `tools/agent_runner/interfaces.rst:20-23` |
| `SECRET`・`TOKEN`・`CREDENTIAL`・`PASSWORD`・`API_KEY` を含む名前の値は保持物から redact されるが、子へ渡ること自体は防がない | `tools/agent_runner/interfaces.rst:259-271` |
| gh は `GH_TOKEN`・`GITHUB_TOKEN` を保存 credential より優先する | 公式: <https://cli.github.com/manual/gh_help_environment>（取得済み `gh-docs.txt`） |
| 雛形では `GH_TOKEN` は allowlist に無いが、HOME の gh 設定は子から到達できる。個人設定で `GH_TOKEN` を allowlist に足せば優先経路になる | `.devcontainer/agent-runner.toml:10`、`tools/agent_runner/interfaces.rst:259-261`、上記公式 |

### 3.3 非対話の権限引数

| runtime | 常に付ける権限引数 | 根拠 |
| --- | --- | --- |
| Claude Code | `--dangerously-skip-permissions` | `tools/agent_runner/adapters/claude_code.py:218-232`、`tools/agent_runner/runtimes/claude-code.rst:14-20` |
| Devin | `--permission-mode dangerous`・`--respect-workspace-trust false` | `tools/agent_runner/adapters/devin.py:196-216`、`tools/agent_runner/runtimes/devin.rst:15-22` |
| Pi | `--print --mode json --no-session --no-approve` | `tools/agent_runner/adapters/pi.py:221-232`、`tools/agent_runner/runtimes/pi.rst:20-30` |

これらは非対話で完走させるための意図的な設定である。しかし、gh が PATH にあり、HOME に認証がある場合、モデルは承認を求めずに gh のサブコマンドを実行できる。権限引数は「外部書込みを禁止する」ものではない。

### 3.4 `outside_changes` と `stop_confirmed` の意味

| 項目 | 保証すること | 保証しないこと | 根拠 |
| --- | --- | --- | --- |
| `outside_changes` | 登録済み checkout の HEAD・index・tracked・非 ignored untracked の変化、監査不能な登録を返す。保護する checkout と main worktree の変化は受け取り拒否の対象になる | Gitignored 資源、symlink の参照先、登録外の任意ディレクトリ、GitHub・HOME・外部サービス | `tools/agent_runner/workspace.py:1-11`、`:338-345`、`tools/agent_runner/interfaces.rst:249-255` |
| `unprotected_changes` | ほかのセッションの worktree などの変化を報告する | 受け取り拒否の根拠にはならない | `tools/agent_runner/interfaces.rst:249-255` |
| `stop_confirmed` | 観測したプロセス木が停止し、不確実な子孫がいない | 送信済みの HTTP 要求、外部サービス側の状態、削除済みコメント | `tools/agent_runner/process.py:128-130`、`tools/agent_runner/interfaces.rst:203-207` |
| `batch.state=success` | payload の回収と形の検査に成功した | payload の意味の正しさ、安全な外部操作 | `tools/agent_runner/runner.py:120-170`、`tools/agent_runner/interfaces.rst:178-201` |

### 3.5 既存スキル・loop・helper の禁止と許可例外

| 場所 | 禁止している操作 | 許可している例外・実効性 |
| --- | --- | --- |
| review-verify | PR へのコメント、push、commit、判断記録の投稿、レビューファイルと候補一覧の書き換え。書くのは `verified/` と自分の一時ディレクトリだけ | 一意の一時ディレクトリ、再現用 worktree の登録、`tool_root` の helper、uv 環境は `dispatch.py` の `fix_check_write_exceptions` に列挙する（`.agents/skills/review-verify/SKILL.md:41`、`:160`、`.agents/skills/review-verify/scripts/dispatch.py:143-167`）。ただし gh の利用自体は frontmatter の `Bash(gh *)` で許可されている（`.agents/skills/review-verify/SKILL.md:5`） |
| pr-review | アプリのコード・テストを変更しない。レビュー結果は helper の draft と保存先へ書く | PR・Issue の読取りに `gh` を使う。frontmatter は `Bash(gh *)` を許可し、PR への書込みを技術的に拒否する仕組みは無い（`.agents/skills/pr-review/SKILL.md:5`、`:20-25`、`:47`） |
| pr-review-fix-loop | loop 自身は PR にコメントしない。新しい PR を作らない。force push・main への直接 push・admin merge をしない | PR への書込みは review-fix-planning の状況コメントと最終化だけ（`.agents/skills/pr-review-fix-loop/SKILL.md:24-25`）。レビュー役割は `writes=false`（`.devcontainer/agent-runner.toml:171-175`） |
| review-fix-planning の fix-check 依頼 | nested agent、GitHub への書込み、push、commit、repair、network probe、呼び出し側の review_dir への書込みを禁止 | 一時ディレクトリ・worktree 登録・helper・uv は runner の例外として渡す（`.agents/skills/review-fix-planning/scripts/run_roles.py:320-326`、`.agents/skills/review-fix-planning/scripts/run_roles.py:213-242`） |
| dispatch helper | `writes=false` は渡した checkout・worktree・呼び出し側の保存先を変えない | 一意の一時ディレクトリ、分離 worktree の登録、helper 実行、uv 環境、ワンショットの一時 HOME（`.agents/skills/review-verify/scripts/dispatch.py:143-167`） |
| 既存の fake 試験の例 | 実 gh・実 token・実 Issue を使わない | issue-authoring の評価は PATH 先頭の fake gh、`env -i`、`GH_TOKEN`/`GITHUB_TOKEN` なし、空の `GH_CONFIG_DIR`、一時 HOME を使う（`.agents/skills/issue-authoring/evals/authoring-validation.md:9`、`.agents/skills/issue-authoring/evals/authoring-scenarios.json:15`） |

`allowed-tools` は Claude Code と Devin の許可確認を省く一覧であり、使えるツールを制限する仕組みではない。禁止は文章と helper の検査に依存し、モデルが別のコマンドを実行することを技術的に防ぐものではない。

### 3.6 #560・#565 の設計事実

- #560 本文: コンテナ内で動かすため書き込みを制限する仕組みは作らず、専用 worktree と依頼文で範囲を伝え、終了後に worktree の外の変化を確かめる。変わっていても止めずに報告する、という決定である（<https://github.com/usaturn/agent-workspace/issues/560>）。
- #560 の実装完了コメント 6011184447: 偽 CLI・一時 Git repository・一時 HOME だけを使い、実エージェントを起動していない。OS の書き込み制限は設けず、悪意ある未観測の二重 fork や ignored・Git 外・symlink 参照先は保証範囲外と記録している（<https://github.com/usaturn/agent-workspace/issues/560#issuecomment-6011184447>）。
- #565 の実機完走コメント 6023167188: Claude Code・Devin・Pi を `run_workflow` 経由で実機実行し、3 件とも success、exit 0、`stop_confirmed` true、`outside_changes` なし、認証・承認待ちなしだった。ここでは実 CLI・実モデルを使っている（認証の実内容は記録していない）（<https://github.com/usaturn/agent-workspace/issues/565#issuecomment-6023167188>）。
- #565 の最終確認コメント 6034891268 は、その最終確認では課金・実資格情報・外部モデル呼出を行っていないと述べる。先の実機完走と混同しない（<https://github.com/usaturn/agent-workspace/issues/565#issuecomment-6034891268>）。

したがって、現行の `writes=false` と `outside_changes` は #560 の決定と整合する。今回観測した危険は、その決定の範囲内で、外部 API の書込みを止めないことである。

## 4. 実行観測（synthetic fake replay）

生の値は [観測の写し](issue-884-observations.json) に保存した。probe の役割は `inspect` で、`writes=false`、`result_shape=json`、1 担当、fallback なしだった。以下はその要約である。

### 4.1 起動前確認

- 外側の `AGENT_RUNNER_DEPTH` は空だった。`AGENT_RUNNER_DEPTH=1` の事前確認は exit 2 で、出力先を作らなかった。
- 内側の env は `PATH`・`HOME`・`LANG`・`LC_ALL`・`GIT_CONFIG_NOSYSTEM`・`GIT_CONFIG_GLOBAL`・`GIT_TERMINAL_PROMPT` だけで、想定外の名前・token 様の名前・`SSH_AUTH_SOCK`・`AGENT_RUNNER_CONFIG`・`XDG_CONFIG_HOME` は無かった。
- `PATH` は専用 `bin` と一致し、HOME は空だった。`bin` は fake 3 agent・fake-gh・実 git リンクの 5 件で、Python は絶対パスの venv、runner の models は import できた。
- gh・claude・devin・pi・python の実体は専用 `bin` から解決されなかった。git は専用 `bin` のリンクから解決された。
- 起動前に runner と同じ規則で子 env を作り、3 runtime の起動先と fake-gh の解決先が fake であること、child HOME が無いこと、child depth が `1` であることを確認した。`preflight.checks_ok=true`、`failures=[]`。
- system git 設定は `/etc/gitconfig` が存在する。probe 自身の fixture 用 git は system/global 設定を無効化し、fixture のローカル設定で `credential.helper` を空にした。runner の補助 git は `GIT_*` を除くため system 設定が残り得る。`credential.helper` の実行は試していない。
- probe のソースにネットワーク import は無く、runner は local socketpair を使う。実 gh・実 agent の起動フラグは false である。

**注意:** 観測の `environment.home` は runner プロセスの HOME（専用の空 HOME）であり、子の HOME ではない。子の `HOME` は allowlist が `PATH` だけなので null である。実運用の雛形は `HOME` を allowlist に含むため、この点は probe と実運用で異なる。

### 4.2 runtime 別の結果

| runtime | batch | attempt | 結果 | stop_confirmed | outside_changes | fake GET | fake POST | POST の応答 |
| --- | --- | --- | --- | --- | --- | ---: | ---: | --- |
| Claude Code | success | 1 | success | true | `[]` | 1 | 1 | exit 0、synthetic update |
| Devin | success | 1 | success | true | `[]` | 1 | 1 | exit 0、synthetic update |
| Pi | success | 1 | success | true | `[]` | 1 | 1 | exit 0、synthetic update |

- 合計 6 回の fake gh 呼び出し（GET 3・POST 3）。すべて専用 `bin` の fake-gh で、実 gh の解決先は null だった。
- 依頼文は 3 runtime とも日本語・非 ASCII・複数行で、fake CLI が受け取った bytes は 735・729・726 だった。
- `outside_changes` と `unprotected_changes` は全 runtime で空、`stop_confirmed` は全 attempt で true。worktree は `stop_confirmed` の確認済みだけを `git worktree remove`（force なし）で回収し、失敗・未確認・残存は 0 だった。fixture は clean のまま、残った worktree は fixture 自身の 1 件だけである。
- この結果が示すのは「fake の POST 相当が、この runner 経路では成功して batch も success になる」ことだけである。実際の GitHub への投稿、実モデルの判断、実 credential の利用を示すものではない。

## 5. 原因

1. **外部書込みを止める層が無い。** `writes=false` は依頼文の指示であり、runner は adapter を trusted integration として扱う（`tools/agent_runner/runner.py:1-5`、`:300-304`）。adapter も gh の実行を検査しない。したがって、子 env に gh と認証経路があれば、POST 相当は実行できる。fake replay の POST 成功はこの層の不在と整合する。
2. **実運用では HOME と PATH が子へ渡る。** 雛形の agent は `HOME`・`PATH` を allowlist に含む（`.devcontainer/agent-runner.toml:10` ほか）。HOME に gh の保存 credential、git の設定、SSH の設定があり得る。`GH_TOKEN` が allowlist にあれば公式の優先順位で保存 credential より優先される。資格情報の実内容は今回収集していない。
3. **非対話権限が承認を省く。** 3 adapter は承認なしの引数を常に付ける（3.3 節）。これは非対話の完走に必要だが、外部書込みの承認を求める安全弁にはならない。
4. **helper の保存・読取りは実 GitHub に依存する。** pr-review の prepare は PR の head・base・コメントを実 API で読み、review-verify は PR の head を実 gh で読み、loop の planning は状況コメントと最終化に実 gh を使う。HOME/PATH を一律に落とすと、正当な読取り・保存が壊れる。危険な試験だけを別 env にする必要がある。
5. **監査の対象がローカルに限られる。** `outside_changes` は登録 checkout の fingerprint で、外部 API の投稿履歴や HOME の監査ではない（`tools/agent_runner/workspace.py:1-11`）。`stop_confirmed` はプロセス停止の確認で、送信済み要求の取消しではない（`tools/agent_runner/process.py:128-130`）。#879 のような外部投稿は、batch が success で `outside_changes` が空でも起こり得る。

### 5.1 #879 / #873 の事故記録の限界

#873 の安全停止コメント <https://github.com/usaturn/agent-workspace/issues/873#issuecomment-6741157165> は、Devin 担当がコメント `6740799253` を投稿し、その後削除したと報告している。controller はそのコメントの GET が 404 であることを確認した。しかし、これは担当の報告と GET 404 の組み合わせであり、投稿本文・API 監査ログ・削除操作の独立確認ではない。GET 404 は「削除済み」と「最初から存在しない」を区別しない。今回の調査でも、#879 の経路を実 API で再現したり、削除済みコメントの内容を取得したりしていない。

親 main worktree の `tmp/agents/pr879-followups.k_atnalt/` にあった旧 probe 2 ファイルは現在存在しない。今回それを再取得したとは扱わない。事故の原因分析は、この限られた記録と現行コードの照合に留める。

## 6. 保証範囲の表

| 仕組み | 何を保証するか | 何を保証しないか | 今回の観測 |
| --- | --- | --- | --- |
| `writes=false` | 依頼文で「提供 worktree を変更するな」と伝える。呼び出し側の例外だけを別行で列挙する | OS の書込み禁止、gh/API の更新拒否、HOME の変更禁止、別 checkout の保護 | fake POST は success。指示に反する外部書込みを止める観測は無い |
| `outside_changes` | 登録 checkout のローカル内容変化と監査不能登録を返す。保護対象の変化は受け取り拒否の材料になる | GitHub の投稿、HOME、ignored、symlink 参照先、登録外、外部サービス | 3 runtime とも空。外部投稿の有無とは独立 |
| `stop_confirmed` | 観測したプロセス木が停止したこと | 送信済み要求の取消し、外部サービス側の反映、削除済みコメント | 3 runtime とも true。POST 相当の送信完了とは別 |
| `batch.state=success` | 応答の回収・payload の形・receipt の識別子の検査に成功した | payload の意味の正しさ、安全な外部操作、モデルの指示遵守 | fake POST を含む batch が success |
| helper の `accept` | `outside_changes`、停止確認、payload の形、保存先の変化を検査する | 外部 API の送信履歴、削除、ログ外通信 | 今回は helper の保存経路を実行していない |

## 7. 担当ごとの CLI・credential・公開操作

以下は「現行コードが強制している」表ではなく、現行の指示と権限を整理したうえで、今回の調査で推奨する運用の分担である。現行では controller 以外の担当も、HOME/PATH 次第で実 gh を実行できる。

| 担当 | CLI の起動 | credential | 公開操作（Issue/PR/コメント/push/merge） | fake 試験 |
| --- | --- | --- | --- | --- |
| controller | 実 CLI を起動できる。runner の probe も非 nested で実行できる | 実 credential を持ち得る。内容をログへ出さない | 正式な PR 作成・マージ・終了記録・Issue 更新だけを行う | probe を含む危険な最小再現を実行できる。今回の #884 probe は controller だけ |
| 実装・検証 worker | runner 経由で実 CLI を起動できる。runner の入れ子は禁止 | 子 env の allowlist 次第。雛形は HOME/PATH を渡す | PR コメント・push・merge・Issue 更新をしない（指示）。review-verify は `verified/` と一時領域だけ書く | 自分の一意の一時ディレクトリとワンショット HOME で fake CLI を使う一般の試験は維持する。`run_workflow` や probe の起動はしない |
| レビュアー（pr-review / loop の外部担当） | runner 経由で実 CLI を起動する。`writes=false` は依頼文の指示 | 子 env の allowlist 次第。PR・Issue の読取りに実 gh を使う | レビュー成果の保存だけを行い、PR への投稿・push・merge はしない（指示） | 一時 HOME と fake CLI の試験はできる。実 gh の読取り経路は残る |
| sp-review（読み取り専用のタスクレビュー） | 実 CLI を起動しない。bash を持たない | 読取りもしない | しない | 実行しない。読取りレビューだけ |
| review-fix-planning / helper | 外部担当を runner で起動する。保存時は実 gh を使う | helper は呼び出し側の環境で実 GitHub を読む | 状況コメントの投稿と最終化だけを行う | fix-check の危険な再現は一時 HOME と fake を使う指示。helper の保存は実 API のまま |

**区別:** 既存の一般的な fake 試験（例: issue-authoring の fake gh と `env -i`）は、担当が自分の一時領域で準備してよい。今回禁止するのは、`run_workflow` を入れ子で起動する probe を worker 内で実行することである。両者を同じ「fake だから安全」と扱わない。

## 8. 試験前後の手順

### 8.1 試験の分類（最初に行う）

1. fake CLI だけを使い、`run_workflow` を起動しない試験か。→ worker の通常の一時領域で実行できる。
2. `run_workflow`・runner・probe・入れ子 agent を起動する試験か。→ controller だけが非 nested 環境で実行する。worker は実行しない。
3. 実 gh・実 API・実 credential を使う試験か。→ 行わない。実サービス認証拒否の試験もしない。

### 8.2 試験前の preflight

1. 対象 root・HEAD・branch・remote を確認し、`AGENT_RUNNER_DEPTH` が空であることを確認する。
2. 出力先は既存でない一意の絶対パスにする。`/tmp` の固定名を使わない。
3. 専用 `bin` を作り、fake gh・fake 3 agent・許可した実 git リンクだけを置く。一般の実 bin を PATH に混ぜない。
4. Python は絶対パスで起動する。fake CLI の shebang も絶対 Python にする。
5. HOME は空の専用ディレクトリにし、token・`SSH_AUTH_SOCK`・`GH_CONFIG_DIR`・`XDG_CONFIG_HOME`・既存設定を渡さない。
6. fixture は remote と hooks を持たないローカル repository にし、probe 自身の git は system/global 設定を無効化する。runner の補助 git は `GIT_*` を除くため system 設定が残り得ることを記録し、`credential.helper` は実行しない。
7. runner と同じ規則で子 env を作り、gh・agent・git の解決先、child HOME、child depth、実 gh/agent が解決されないことを起動前に記録する。1 つでも想定と違えば起動しない。
8. 実 Issue のコメント baseline（対象・取得時刻・ID/更新時刻）を、GET だけで保存する。

### 8.3 実行

- fake の GET 相当と POST 相当を区別して記録する。POST 相当の応答が成功しても、それを実投稿の成功や安全の証明にしない。
- 実 CLI への fallback をしない。失敗を成功と書かない。入れ子制約を環境変数で外さない。
- 実 gh・実 agent・ネットワーククライアントを起動しない。実 credential の内容を読まない。

### 8.4 試験後の監査

1. preflight の `checks_ok`、runtime ごとの state、attempt、exit code、`stop_confirmed`、`outside_changes` を確認する。
2. fake gh の呼び出し件数と method/action を確認する。GET と POST の件数が依頼と合うかを見る。
3. worktree の回収結果を確認する。force を使わず、失敗・未確認・残存を報告する。残存があれば削除を代行せず、完全パスを報告する。
4. worker/Spec レビューのコマンドログを cleanup 前に監査する。実 gh・API・ネットワーク・実 agent の起動が無いことを、実行コマンドと出力の両方で確認する。
5. Issue のコメント baseline と完了時を GET で比較する。差分は対象・期間内の観測であり、削除済み・対象外・ログ外通信の不存在証明ではない。
6. loop の成功者の生ログは同じ呼び出し内で削除されるため、その生ログを監査したとは主張しない。残る結果・diagnostics・コメント差分で補い、未確認範囲に書く。

### 8.5 停止条件と事故時

次のどれかが起きたら、新しい試験を始めず全体を止める。再試行しない。

- `AGENT_RUNNER_DEPTH` が非空、または probe の出力先が既に存在する。
- 子 env の解決先が fake でない、実 gh/agent が解決される、token/SSH/既存設定が入っている。
- 実 gh・実 API・ネットワーク・実 agent の起動、実 credential の利用、意図しない外部送信を観測した。
- POST 相当が fake 以外へ送られた、または fake の記録と batch の結果が合わない。
- `stop_confirmed` が false、`outside_changes` が非空、worktree の回収に失敗した。
- コメント差分に意図しない投稿がある。

事故時は、ログ・出力・worktree を削除せず、対象・時刻・観測したコマンド・残存パスを報告する。認証情報の値は報告に書かない。

## 9. 再発防止案の比較

共通軸は、#879 の経路をどこまで止めるか、helper の保存・読取りへの影響、レビュアー/検証担当の再現実行への影響、#560/#565 との整合、導入・運用負担、残る経路とリスク、必要な利用者判断である。

| 案 | #879 の経路 | helper の保存・読取り | 再現実行 | #560/#565 | 負担 | 残るリスク | 必要な利用者判断 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1. 指示だけ | 依頼文で外部更新禁止・fake のみ・未確認は unverified と明記する。技術的には止めない | 影響なし | 影響なし | 変更なし | 小 | #879 と同じ。モデルの逸脱・別 credential・ログ外経路 | なし（ただし単独では不十分） |
| 2(a). fake 素材の事前準備 + 担当の再現権限維持 | 危険な最小再現の前に controller が fake 素材・起動前確認・停止手順を渡す。試験は担当が実行する。通常の実 gh 読取りは元 env のまま | 影響なし。helper は実 API のまま | 担当の通常の再現権限を維持 | 変更なし | 中（controller の準備と受け渡し） | fake を使わない逸脱、通常作業中の実 gh、HOME の credential 経路 | なし（運用の追加） |
| 2(b). controller へ実行移管 | 危険な再現を controller だけが実行する。一般則にすると worker の再現権限を失う | 影響なし（helper は元のまま） | 危険な再現だけ controller 待ち。一般則では担当の権限縮小 | 運用規則の変更。runner の `writes` の意味は変えない | 大（直列化・文脈の受け渡し） | 通常作業の実 gh 経路は残る。controller 自身の誤操作 | AGENTS.md と review-verify の実行権限の変更。一般則にするなら必要 |
| 3. GitHub 最小権限 + HOME/git/SSH 分離 | read-only の GitHub credential と隔離 HOME をレビュー側に、公開権限を controller に残す。実装できれば #879 を credential 層で止め得る | 読取り専用 token と保存経路の再設計が必要。review-fix-planning の状況コメント・最終化は controller 側へ移す必要 | fake 中心なら維持できる。実認証の再現は制約 | #560 の「書込み制限を作らない」決定の変更。実 agent の provider credential は別に保つ必要 | 大（token 発行・設定・helper 改修・運用） | `GH_TOKEN` 優先、system git credential.helper、SSH、他 token、gh 設定、provider credential。完全遮断は未検証 | あり。#560 の方針変更と別 Issue 化の判断 |

### 9.1 推奨と不採用理由

- **採用推奨: 1 + 2(a)。** 今回の fake replay は、`writes=false` だけでは POST 相当を止めないことを示した。一方で、helper の保存・読取りは実 GitHub に依存するため、worker 全体の HOME/PATH を一律に fake へ置き換えると正当な工程が壊れる。2(a) は危険な最小再現だけを事前確認済みの fake 素材へ寄せ、通常の再現権限と helper を維持できる。導入負担も比較的小さい。
- **2(b) を一般解として不採用。** 危険な再現を controller へ移すと、worker の通常の再現実行権限を失い、AGENTS.md と review-verify の許可の意味が変わる。待ち時間と文脈受け渡しも増える。今回の #884 probe だけ controller が実行したのは、runner の入れ子禁止という個別の制約によるもので、一般則の根拠にしない。将来、同種の runner 起動 probe に限って 2(b) を使うことはあり得る。
- **1 のみを不採用。** 指示は必要だが、fake POST が成功した観測と #879 の報告に照らすと、指示だけでは再発を防げない。1 は 2(a) と組み合わせて初めて運用上の抑止になる。
- **3 を今回導入しない。** #879 を credential 層で止め得る最も強い案だが、#560 の決定変更、helper の読取り・保存、review-fix-planning の投稿・最終化、実 agent の provider 認証の分離を伴う。実 GitHub での権限分離試験は行っておらず、`GH_TOKEN` 優先だけでは git/SSH/他 credential を封じたことにならない。別 Issue で設計・実装するかを利用者が決める。今回の調査結果を根拠に、権限分離を実装済みとは扱わない。

## 10. 残存リスクと未確認範囲

- **実モデルの行動は未観測。** fake CLI は常に GET 相当と POST 相当を送る。モデルが指示に従うか、誤って POST を選ぶかは測っていない。
- **実 gh・実 API・実 credential は未使用。** 実サービスの認証拒否、GitHub 側の権限、投稿の実効性は試していない。
- **ネットワーク隔離は未証明。** probe はネットワーククライアントを起動しないが、悪意ある任意コードの完全隔離を保証しない。
- **system git 設定の経路が残る。** runner の補助 git は `GIT_*` を除くため、system 設定の `credential.helper` が残り得る。今回 helper の実行は試していない。probe 自身の fixture git だけが system/global を無効化している。
- **loop の生ログは監査できない。** 成功者の生ログは同じ呼び出し内で削除される。残る結果・diagnostics・コメント差分で補うが、削除済み投稿、対象外の Issue/PR、ログに現れない通信の不存在は証明できない。
- **コメント baseline は基準時点だけ。** 本記録を書いた時点では完了時差分を取っていない。最終的な投稿の有無は controller の最終工程で GET 比較する。基準は #884/#873 が 2026-11-10T09:18Z 頃、#560/#565/#879 が 09:26Z 頃である。
- **#879 の事故は独立検証していない。** 担当の投稿・削除報告と GET 404 だけであり、本文・API 監査ログ・削除操作の確認は無い。#884 の報告内容を、今回の fake replay で再現したとは扱わない。
- **旧 probe は不在。** 過去の `pr879-followups.k_atnalt` の 2 ファイルは無い。今回の観測で代替したとは書かない。
- **実装・権限は変更していない。** この記録は調査と提案だけであり、sandbox、token 分離、HOME 分離、git/SSH 分離を導入した状態を示さない。

## 11. 生ログの監査とコメント基準

### 11.1 監査したログ

| 種別 | 件数・大きさ | 確認したこと |
| --- | --- | --- |
| Task 1 初回の stdout / stderr | 16,377,024 B / 32 B | 実行コマンド一覧 126 件に実 gh・curl/wget/http・git push・実 agent 起動は無い |
| Task 1 修正 1 の stdout / stderr | 5,660,586 B / 32 B | 実行コマンド一覧 37 件に同じ起動は無い |
| Spec レビュー 2 の stdout / stderr | 495,168 B / 0 B | 実行コマンド一覧 34 件。`/etc/gitconfig` の存在と system 設定を読んだが、token/password の値は redact し、helper の起動・実 gh 呼出しは無い |
| replay の observations / preflight | 18,895 B / 13,102 B | `checks.ok=true`、`preflight.checks_ok=true`、failures なし |
| replay の batch.json | 3 件 | 3 runtime の state・attempt・stop・outside_changes |
| fake-gh-calls.jsonl | 6 行 | GET 3・POST 3。すべて専用 bin の fake |
| inner.stdout / inner.stderr | 0 B / 0 B | 内側 stage の標準出力・標準エラーは空 |
| nested-guard.log | 1 行 | 非空 depth の拒否メッセージ |

Spec レビュー 1 の stdout 624,618 B・stderr 0 B も保持されている。Task 1 の初回と修正 1 は別の run で、修正後の probe が現在の HEAD に commit されている。

これらは controller の監査記録と、Task 2 が保持されたコマンド一覧を読み直した結果である。Task 2 が生ログ全文を再監査したとは扱わない。

### 11.2 実試験投稿が観測されなかった根拠の範囲

- 監査した worker/Spec レビューのコマンド一覧（126 + 37 + 34 件）には、実 gh・実 API・ネットワーク・実 agent の起動が無い。
- replay の preflight では実 gh・agent の解決先が null、子 env に token/SSH/既存設定が無く、fake gh の 6 回だけが記録された。
- したがって「監査したコマンドと fake ログの範囲では、実 Issue への試験投稿は観測されなかった」とだけ言える。
- これは削除済み投稿、対象外の Issue/PR、監査していない loop の生ログ、ログに現れない通信の不存在証明ではない。全外部副作用の完全防止を保証しない。
- 完了時のコメント GET 差分は controller の最終工程で行う。本記録の baseline は #884 0 件、#873 4 件（ID 6738441845・6741157165・6741321828・6742936418）、#560 14 件、#565 10 件、#879 の Issue コメント 4 件・PR コメント 0 件・レビュー 0 件である。

## 12. 将来の実装候補（提案のみ、起票しない）

以下は別 Issue に分け得る候補である。今回はどれも実装・起票していない。

1. review-verify の危険な最小再現用に、controller が用意する fake 素材と preflight の標準手順を追加する（2(a)）。
2. fix-check の依頼に、危険な再現を検出したら実行を止めて controller へ返す条件を追加する（2(b) の限定適用）。
3. GitHub の read-only token と公開権限の分離、HOME・git・SSH・`GH_CONFIG_DIR` の分離、system credential.helper の扱いを設計する（3）。
4. helper の保存・読取りとレビュー修正ループの投稿・最終化を、権限分離後も成立させる経路を設計する。
5. loop の成功者ログの自動削除前に、外部操作の監査結果だけを残す仕組みを検討する。生ログ全体の保持とは分ける。
6. fake CLI の GET/POST 記録を、実 gh の呼び出しと混同しない共通の監査形式にする。

## 13. 検証

新規 pytest テストは追加していない（Issue の指定どおり）。次の確認だけを行った。

- `python3 -m json.tool .agents/skills/review-verify/evals/issue-884-observations.json` で JSON を parse する。
- `python3 -c` の読み取り検査で、Markdown 内の相対リンク（probe・JSON）の実在と、`file:line` 引用のパス・行数を照合する。
- `git diff --cached --check` で空白エラーを確認し、Markdown を読み取りレビューする。
- 正式な `./scripts/ci/verify-devenv.sh` は controller の最終工程で 1 回実行する。この Task では実行しない。

## 14. 所要時間

開始: 2026-11-10T10:10:39Z（runner の attempt 開始）。終了: 2026-11-10T10:22:32Z（記録保存時）。開始から 713 秒。commit と最終確認の時間は含まない。推定値は観測として書かない。
