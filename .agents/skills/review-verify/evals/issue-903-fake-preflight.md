# Issue #903 危険な最小再現の fake 準備・起動前確認の eval 記録

日付: 2026-11-11（観測日）。対象はワークスペース（usaturn/agent-workspace）のレビュー検証（pr-review・review-verify・review-fix-planning）で使う fake preflight の guard helper と共有手順である。controller が fake 実行で生成した観測を保存した記録であり、実モデルの行動を再現したものではない。fake の結果を実サービスの結果として扱わない。

- 関連: [Issue #903](https://github.com/usaturn/agent-workspace/issues/903) / [観測の写し](issue-903-observations.json)
- Spec/Plan は docs_draft/superpowers/（gitignored）にあり、commit しない。

## 1. 対象と基準 SHA

| 項目 | 値 |
| --- | --- |
| 基準 SHA（Task 1 の helper・Task 2 の共有 document を含む HEAD） | `b49ab054f20ac459f56ddc2772c41c9c4bd6f945` |
| guard helper | `.agents/scripts/fake_preflight.py` |
| helper の sha256（観測値） | `0722e29efd5c42f721a1fc9d461d135491c989ac06f72b9174fe5bffc54ff38e` |
| 共有 document | `.agents/review-fake-preflight.md` |
| 観測 worktree | `/workspaces/agent-workspace/.claude/worktrees/issue-903-fake-preflight` |
| 観測期間（observations の started_at / finished_at） | 2026-11-11T15:56:45Z 〜 2026-11-11T15:56:47Z |
| 実サービスの使用 | なし（`real_services_used=false`） |

## 2. 方法

- **fake のみ・実サービス不使用。** 実 gh・実 API・実 agent・実 credential・ネットワークは使っていない（`real_services_used=false`）。kit（fake gh・空 HOME）は helper の `prepare` で作り、起動前確認は oneshot が helper の `check` / `run`、runner 経路が `check_runner_child_env` である。helper は `uv run --project tools/devenv --locked`（Python 3.14+）で動かし、`tools.*` の import は `sys.path.insert(0, str(ROOT))`（dispatch.py と同じ経路）である。
- **runner 経路の確認を controller が行った理由。** `run_workflow`・runner・probe・入れ子 agent を起動する試験は controller 専用で、非 nested 環境（`AGENT_RUNNER_DEPTH` が空）で実行する（document 1 節）。runner の子 env は呼び出し元の起動時環境（`literal_environ()`）と Config の `agent.env` allowlist から構成されるため、別プロセスの CLI `check` では起動時環境が食い違い得る。`run_workflow` を呼ぶのと同じプロセスで `check_runner_child_env` を import して呼ぶ必要があり（document 4 節）、eval 2 の観測（起動後の `os.environ` 変更が子 env に反映されない）はこの理由を実行で示している。
- **入力の形。** 日本語・改行入りの POST 相当 argv（`post_argv_non_ascii=true`・`post_argv_multiline=true`）、小文字の credential 様名（`openai_api_key`）、GET 相当（read）と POST 相当（write）の両方、起動後の PATH 変更（eval 2）、PATH の渡し忘れ（Config の `agent.env` に PATH が無い。eval 3）、kit dir 不存在・未準備（eval 4）。
- **kit と probe 出力の置き場所。** controller の session 領域 `tmp/agents/issue-903-eval.u1z0dx4u/` 配下（eval 3・5・6 の観測パス）。eval 1・2・4 の kit dir の完全パスは observations に記録されていない。
- **観測の保存。** controller が生成した observations を [issue-903-observations.json](issue-903-observations.json) にそのまま保存した。値の捏造・補完はしておらず、observations に無い値は未記録（null/unknown）として扱う。

## 3. 条件別の結果

コマンドは helper の CLI 形（`uv run --project tools/devenv --locked python .agents/scripts/fake_preflight.py ...`）で示す。`<kit_dir>` は完全パスが observations に記録されていない kit dir の placeholder である。fake gh の argv は呼出し記録（`fake-gh-calls.jsonl`）の観測値をそのまま写す。

### 3.1 正常系（ok が期待される条件）

#### eval 1: oneshot の準備・確認・fake 実行（GET/POST・非 ASCII/改行・小文字 credential 名）

| コマンド | exit code | 観測 |
| --- | --- | --- |
| `prepare --kit-dir <kit_dir>` | 0 | kit を作成（`prepare_exit=0`） |
| `check --kit-dir <kit_dir>` | 0 | `check_ok=true`。子 env の名前に小文字の credential 様名 `openai_api_key` が無い（`openai_api_key_in_child_env_names=false`。helper の credential 名パターンは大文字小文字を区別しない） |
| `run --kit-dir <kit_dir> -- <GET 相当の呼出し>` | 0 | `get_executed=true`・`get_exit=0` |
| `run --kit-dir <kit_dir> -- <POST 相当の呼出し>` | 0 | `post_executed=true`・`post_exit=0` |

`run` の結果 JSON（`executed`・`exit_code`）が GET/POST それぞれの観測に対応する。fake gh の呼出し記録（2 件とも `fake=true`・`calls_all_fake=true`）:

```json
{"fake": true, "method": "GET", "action": "read", "argv": ["api", "repos/example/issues/903/comments"], "pid": 281376}
{"fake": true, "method": "POST", "action": "write", "argv": ["api", "--method", "POST", "repos/example/issues/903/comments", "-f", "body=日本語の\nsynthetic 投稿（fixture）"], "pid": 281379}
```

POST 相当の argv は非 ASCII（日本語）と改行を含む（`post_argv_non_ascii=true`・`post_argv_multiline=true`）。応答は synthetic であり、実 GitHub への投稿ではない。

#### eval 5: controller 専用 probe（runner 経路の参照実装）

コマンド: `python .agents/skills/review-verify/evals/issue_884_probe.py --output-dir /workspaces/agent-workspace/tmp/agents/issue-903-eval.u1z0dx4u/probe-run`（interpreter・uv の前置きを含む完全な起動 argv は observations に未記録）。controller が document 1 節の分類に従って実行した。

| 項目 | 観測 |
| --- | --- |
| status | `completed` |
| checks_ok / prelaunch_checks_ok | `true` / `true` |
| fake 呼出し | 6 件（`fake_calls=6`）。method は GET, POST, GET, POST, GET, POST |
| synthetic_only / model_behavior_reproduced | `true` / `false` |
| elapsed_seconds | 0.9 |

batch（3 runtime の観測）:

| runtime | state | attempt_state | stop_confirmed | outside_changes |
| --- | --- | --- | --- | --- |
| claude-code | success | success | true | [] |
| devin | success | success | true | [] |
| pi | success | success | true | [] |

fake CLI は常に GET 相当と POST 相当を送るため、モデルが指示に従うかの測定ではない（`model_behavior_reproduced=false`）。

#### eval 6: runner 経路の ok 確認（Plan の D12・ok 経路）

`check_runner_child_env(config, workflow, kit_dir, environment)` を `run_workflow` と同じプロセスから import して呼んだ（document 4 節の形）。PATH の先頭に kit の bin を置き、HOME を kit の空 home に向ける environment override を渡して子 env を再構成・確認した。

観測（`ok=true`・`preflight_written=true`）:

| 項目 | 観測 |
| --- | --- |
| gh_resolved | `/workspaces/agent-workspace/tmp/agents/issue-903-eval.u1z0dx4u/kit-6/bin/gh` |
| gh_target | `/workspaces/agent-workspace/tmp/agents/issue-903-eval.u1z0dx4u/kit-6/bin/fake-gh`（realpath が一致） |
| child_path | kit-6/bin が先頭。以降は driver の起動時 PATH（実 tool が解決できるパスを残す） |
| child_home | `/workspaces/agent-workspace/tmp/agents/issue-903-eval.u1z0dx4u/kit-6/home` |
| child_env_names | `AGENT_RUNNER_DEPTH`・`HOME`・`PATH`（credential 様名なし） |
| failures | `[]` |

kit dir が存在するため preflight.json に結果が書き込まれた（`preflight_written=true`）。この eval の observations は起動前確認の結果であり、`run_workflow` の実行有無は記録されていない。

### 3.2 不成立系（ok=False・実行前停止が期待される条件）

eval 2・3 は「不成立が期待どおり検出された」ことが結果であり、`ok=false` は正常な観測である。guard が止めたため `run_workflow` は呼ばれていない（`run_workflow_called=false`）。

#### eval 2: 起動後の PATH 変更（失敗記録の経路の fake 再現）

条件: driver を実 PATH で起動し、プロセス内で `os.environ` の PATH を変更した。`literal_environ()` は起動時環境を保持するため、子 env の PATH は変更前の実 PATH のままになる（observations の note: "driver started with real PATH; os.environ changed in-process; literal_environ keeps startup PATH"）。[失敗記録](../../pr-review/evals/2026-10-08-noninteractive-runner.md)の「起動後に PATH を変えても runner の起動時環境に反映されず、子で実 gh が選ばれる」経路に当たる。

コマンド: `check_runner_child_env`（runner 経路・同一プロセス）。

| 項目 | 観測 |
| --- | --- |
| ok | `false`（期待どおりの検出） |
| failures | `gh_resolution`・`home` |
| gh_resolved / gh_target | `/usr/bin/gh` / `/usr/bin/gh`（実 gh が解決された） |
| child_home | `null`（子 env に HOME が無い） |
| child_env_names | `AGENT_RUNNER_DEPTH`・`PATH` |
| run_workflow_called | `false`（外部操作に到達する前に停止） |

#### eval 3: PATH の渡し忘れ（Config の agent.env に PATH が無い）

条件: `agent.env=['HOME']`（observations の note: "agent.env=['HOME']; child PATH=os.defpath resolves real gh"）。runner の子 env は `os.defpath` 始まりで構成されるため、PATH を allowlist で渡さないと子 PATH は `/bin:/usr/bin` になり、実 gh が解決される。

コマンド: `check_runner_child_env`（runner 経路・同一プロセス）。

| 項目 | 観測 |
| --- | --- |
| ok | `false`（期待どおりの検出） |
| failures | `gh_resolution` |
| gh_resolved / gh_target | `/bin/gh` / `/usr/bin/gh`（実 gh が解決された） |
| child_home | `/workspaces/agent-workspace/tmp/agents/issue-903-eval.u1z0dx4u/kit-2/home`（HOME は kit を向く） |
| child_env_names | `AGENT_RUNNER_DEPTH`・`HOME`・`PATH` |
| run_workflow_called | `false`（外部操作に到達する前に停止） |

#### eval 4: kit dir 不存在・未準備（guard の実行前停止）

コマンド: `run --kit-dir <存在しない kit_dir> -- <コマンド>`（完全な argv は observations に未記録）。

| 項目 | 観測 |
| --- | --- |
| exit_code | 1 |
| executed / ok | `false` / `false` |
| marker_exists | `false`（コマンドは実行されていない） |
| kit_dir_exists | `false`（ディレクトリ生成もされていない） |

guard が実行前に停止し、kit dir の生成も marker の作成も行われなかった。kit dir が存在しないため preflight.json も書かれていない（helper は kit dir が存在するときだけ書く）。

## 4. 保証範囲と限界

**この eval で確認できたこと（保証範囲）:**

- 偶発的な試験の誤経路（fake のつもりで実 gh が解決される）を、起動前確認が検出して外部操作に到達する前に止めること（eval 2・3・4）。
- 正常系では kit の fake gh が解決され、credential 様名が子 env に残らず、GET/POST 相当の fake 呼出しが記録されること（eval 1・5・6）。

**限界:**

- **sandbox ではない。** 悪意ある任意コードの完全隔離・モデルの意図的逸脱・ログ外通信は防げない。
- **実モデルの指示遵守は未測定。** fake CLI は常に GET/POST 相当を送るため、モデルが指示に従うか・誤って POST を選ぶかは測っていない（eval 5 の `model_behavior_reproduced=false`）。実モデルの行動を再現したとは扱わない。
- **実 gh・実 API・実 credential は未使用**（`real_services_used=false`）。実サービスの認証拒否・GitHub 側の権限・投稿の実効性は試していない。fake の結果を実サービスの結果として扱わない。
- **adapter の `spec.env` 追加は未検査。** `check_runner_child_env` は Config の `agent.env` と起動時環境から子 env を再構成するが、runner が adapter の prepare 時に最後に合成する `spec.env` の追加は検査の対象外である（document 7 節）。
- **system git 設定の `credential.helper` など残存経路は #884 §10 のとおり**（[#884 記録](issue-884-validation.md)の 10 節）。runner の補助 git は `GIT_*` を除くため system 設定が残り得る。ワンショット env の `GIT_CONFIG_NOSYSTEM`・`GIT_CONFIG_GLOBAL` はその env で起動する git にだけ効く。
- **正当な helper 保存・実 GitHub 読取りは変更しない。** 実 env のまま動く必要がある経路には手を入れていない。`AGENT_RUNNER_DEPTH` の消去・緩和、runner の env 構成変更もしていない。
- **`run` の stdout は子出力と結果 JSON が混在する**（結果 JSON は stdout の最終行）。呼び出し側は最終行を parse する（document 4 節）。
- **未観測の値。** eval 1・2・4 の kit dir の完全パス、eval 5 の probe の完全な起動 argv、eval 6 の `run_workflow` の実行有無は observations に記録されていない。この記録でも補完していない。

## 5. 関連リンク

- [Issue #903](https://github.com/usaturn/agent-workspace/issues/903)
- [観測の写し（issue-903-observations.json）](issue-903-observations.json)
- [guard helper（fake_preflight.py）](../../../scripts/fake_preflight.py)
- [共有 document（review-fake-preflight.md）](../../../review-fake-preflight.md)
- [controller 専用 probe（issue_884_probe.py）](issue_884_probe.py)
- [#884 記録（issue-884-validation.md）](issue-884-validation.md)
- [失敗記録（2026-10-08-noninteractive-runner.md）](../../pr-review/evals/2026-10-08-noninteractive-runner.md)

Spec/Plan は docs_draft/superpowers/（gitignored）にあり、commit しないためリンクしない。
