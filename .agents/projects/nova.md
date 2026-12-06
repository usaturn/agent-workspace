# nova（usaturn/nova）の規則

`projects.toml` の `[projects.nova]` に登録したリポジトリの規則。作業の前に `repository-ownership` が読ませる。

## 概要

TRPG「トーキョーN◎VA」のシナリオ・シナリオ解説・ハウスルール解説の Sphinx 文書。文書は `docs/` の reST で、`docs/conf.py` が Sphinx の設定である。

- `requires-python = ">=3.14"`。ワークスペースの system の Python 3.14 で満たす。Python は常に `uv` 経由で実行する
- private のリポジトリで、公開もリリースもしない（`release = false`。version-export の対象外）
- 2026-10-28 に、GitLab の usaturn/documents-for-act-of-nova の `master`（`b8148dbc`）から、開発環境のファイル 49 件を除いて履歴なしで作り直した（usaturn/agent-workspace#812）。旧履歴と旧 MR は GitLab に残っている

## 公開範囲

`docs/scenarios/` などに、ソースブックの OCR から起こした本文がある（組織・人物の本文の `docs/scenarios/nama/*_Organization.rst` など）。

- リポジトリを private のまま保つ。公開範囲の変更、fork、公開リポジトリへの写しは行わない
- 本文を、公開リポジトリと、ほかのリポジトリの Issue・PR・commit message に写さない。ワークスペースの Spec・Plan・handoff・レビューの記録にも写さず、ファイルのパスと行で参照する
- PR のレビュアーは、既定の構成を使ってよい（usaturn/agent-workspace#812 の利用者の決定）
- 例外として、本文を Jev（TypeSafe System One）へ送るのは、ワークスペースの `tools.review_triage.screening_send.send_case` の秘密検査を通した場合に限ってよい（usaturn/agent-workspace#1454 の 2026-12-03 の利用者の決定）。公開リポジトリ・Issue・PR・commit message・Spec・Plan・handoff・レビューの記録に本文を写さない規則は変わらない

## 準備と作業場所

既定の clone は `projects/nova`。`prepare` の setup は `uv sync --locked --all-groups` で、`pyproject.toml` と `uv.lock` がずれていると失敗する。

clone 自身は編集せず、その最新の `origin/main` から親の `.claude/worktrees/nova-<topic>` に作った worktree で作業する（`repository-ownership` の app worktree の手順）。新しい worktree には `.venv` が無いので、「検証」節の `verify` の中の `uv` が作る。

編集・検証・commit の前に、worktree の root で `repository-ownership` の `assert_working_root nova` を実行する。Issue / PR は常に `--repo usaturn/nova`。

- `prepare` が clone するプロジェクトのうち、nova は初めての private のリポジトリである（ほかの登録先は public）。`prepare` は `https://github.com/usaturn/nova.git` を `GIT_TERMINAL_PROMPT=0` で clone するので、認証は `~/.gitconfig` の GitHub の credential helper（`gh auth git-credential`）に頼る。`~/.config/gh` は bind mount しているが、`~/.gitconfig` は bind mount しておらず、ワークスペースのスクリプトも helper を設定しない。認証が無いと、入力を待たずにすぐ失敗し（2026-10-28 に、helper を外した clone が 0 秒・終了コード 128 で失敗することを確かめた）、Dev Container の作成の最後の手順が ERROR で止まる。そのときは、`git config --global --get-all credential.https://github.com.helper` に `gh auth git-credential` があることと、`gh auth status` を確かめる。helper が無ければ、利用者が `gh auth setup-git` を実行する。その後に、main worktree の root で `uv run --project tools/devenv --locked python -m tools.workspace prepare nova </dev/null` を実行し直す

`prepare` は、未コミットの変更も未追跡のファイルも無い clone なら、そのまま使って（`present`）setup を実行し直す。clone の root に未追跡のファイルがあると skipped になり、setup も実行しない。下の「下書きの置き場所」のディレクトリは nova の `.gitignore` が無視するので、置いてよい。

## 文書の規則

- `docs/scenarios/` の reST は Sphinx の文書に組み込まない。`docs/conf.py` の `exclude_patterns += ['scenarios']` で、ディレクトリごとビルドから除外している。この除外を外さない（外すと、OCR から起こした本文が `_build/html` に出力され、プレビューで配信される）
- ソースブックの組織・人物の索引は、コーディングエージェント向けの索引で、本文を持たない。人名や異名は `docs/world_data/organizations/people.yaml`、組織名は `docs/world_data/organizations/catalog.yaml` を grep して 1 件だけ読み、本文が要るときだけ元の reST を開く。元の本文は `docs/scenarios/nama/{ATS,BTD,CTL,TNX,TOS}_Organization.rst`
  - `catalog.yaml` の項目は、開くファイルを `source_path`、範囲を `start_line`・`end_line` に持つ
  - `people.yaml` の項目は、`appearances` の `source`（ソースブックの略号。パスではない）と `line` を持つ。`docs/scenarios/nama/<source>_Organization.rst` の `line` 行目を開く
- 索引を作り直すときは、worktree の root で次を実行する。関連するテストは `uv run --locked --all-groups pytest -q scripts/tests/test_organization_index_parse.py scripts/tests/test_organization_index_catalog.py`

```bash
uv run --locked --all-groups python -m scripts.organization_index.generate_catalog
uv run --locked --all-groups python -m scripts.organization_index.generate_people
```

## 下書きの置き場所

nova の文書の下書きは、ワークスペースの `docs_draft/` ではなく、登録された clone の root（`repository-ownership` の `project_clone nova` が出すパス）の下に置く。worktree の中に置かない。worktree を消すと、下書きも一緒に消える。

これは `AGENTS.md` の「登録された clone では編集しない」の例外で、usaturn/agent-workspace#812 の利用者の決定である。clone の root の、nova の `.gitignore` が無視する下書きのディレクトリにだけ書く。clone の追跡対象のファイルは変えず、clone で commit しない。

- 置き場所を指定されずに文書を書くときは、clone の root の `tmp/docs_draft/` に置く。見直した後に、worktree で `docs/` の下に正式な文書として置く
- `tmp/docs_draft/` の下書きは誤りを含み得るので、根拠として頼りにしない
- シナリオの下書きは、clone の root の `scenario_draft/`・`scenario_experimental/` に置く
- どれも nova の `.gitignore` が無視する（`tmp`・`docs_draft/`・`scenario_draft/`・`scenario_experimental/`・`reviews/`・`@tmp/`・`docs/superpowers/`）。ワークスペースの Spec・Plan・handoff は、`AGENTS.md` のとおりワークスペースの `docs_draft/superpowers/`・`tmp/docs_draft/claude_handoffs/` に置く

## プレビュー

worktree の root で HTML をビルドし、loopback のポート 9200 で配信する。

```bash
uv run --locked --all-groups make html &&
  uv run --locked --all-groups python -m http.server --bind 127.0.0.1 --directory _build/html 9200
```

WSL mirrored と host network では Windows のブラウザーで `http://127.0.0.1:9200/` を開く。直接開けない環境でのみ VS Code の Ports 画面で転送する。

- `make serves` は全インターフェースで待ち受け、先に `fuser -k` で 9200 のリスナーを停止する。host network ではほかのコンテナや WSL 上のプロセスにも影響しうるため、通常のプレビューには上の手順を使う
- 2026-10-28 の時点で、ビルドには約 74 秒かかり、警告が 386 件出る（大半は `term not in glossary`）。警告は失敗ではない
- `_build/` は nova の `.gitignore` が無視する

## 検証

worktree の root で、登録の `verify` を `</dev/null` で 1 回実行し、終了コードで判定する。

```bash
./scripts/ci/verify.sh </dev/null
```

- 引数は受け付けない（渡した場合は終了コード 2）。スクリプト内でも標準入力を `/dev/null` に接続し、対話を待たない
- `uv sync --locked --all-groups` → pytest → Sphinx の順に実行する。pytest は `scripts/tests`・`.agents/skills/nova-body-conversion/tests`・`.agents/skills/nova-organization-conversion/tests` を明示して集める。同じ実体の `.claude/skills/` からは重複収集しない
- Sphinx は `sphinx-build -b html docs _build/html` で実行する。HTML は `_build/html`、doctree は `_build/html/.doctrees`。既存の警告は失敗にせず、`-W` と `sphinx-lint` は含めない
- 最初の失敗で止まり、その非 0 の終了コードを保つ。すべて成功した場合だけ 0。文書の変更もこの入口でビルドするので、追加の `make html` は不要
- 新しい worktree の `.venv` は、この中の `uv` が作る。生成物（`.venv/`・`.pytest_cache/`・`__pycache__/`・`_build/`）は ignore され、追跡対象のファイルは変えない。実行の前後で `git status --porcelain` が変わらないことを確かめる
- uv の Python の選択は呼び出し元の環境に従い、Dev Container（`UV_PYTHON_PREFERENCE=system`・`UV_PYTHON_DOWNLOADS=manual`）では system の Python 3.14 を使う

## スキル

nova の文書の作業には、次の 5 個を使う。表のパスは nova の root からの相対パスで、登録された clone なら `projects/nova/`、worktree ならその worktree の root に続ける（例: `projects/nova/.agents/skills/nova-body-conversion/SKILL.md`）。`.claude/skills/<name>` は同じ本体への相対シンボリックリンクで、コピーではない。

| 名前 | 用途 | SKILL.md |
| --- | --- | --- |
| `generating-rough-story-plots` | 少数の前提から粗いシナリオのプロットとハンドアウトを作る | `.agents/skills/generating-rough-story-plots/SKILL.md` |
| `nova-body-conversion` | OCR 由来の書籍の本文・散文を reST に整形する（組織カタログは対象外） | `.agents/skills/nova-body-conversion/SKILL.md` |
| `nova-organization-conversion` | OCR 由来の組織カタログを reST に整形する | `.agents/skills/nova-organization-conversion/SKILL.md` |
| `nova-scenario-completion` | 未完成の既存シナリオをプレイできる完成稿にする | `.agents/skills/nova-scenario-completion/SKILL.md` |
| `nova-scenario-writing` | 粗いプロットから新規シナリオの完成稿を書く | `.agents/skills/nova-scenario-writing/SKILL.md` |

ワークスペースの root で起動したエージェントには、nova のスキルは自動では読み込まれない。`projects/` と `.claude/worktrees/` は gitignore されており、Claude Code はその中のファイルを読んでも nested のスキルを読み込まない。pi は cwd からリポジトリの root までしか探さず、ファイルを読むだけでは追加しない。

nova の文書の作業の前に、利用可能なスキルの一覧を確かめる。無ければ、選んだ clone か worktree にある該当の `SKILL.md` を直接読み、その指示に従う。対話で使うときは、ワークスペースの root で次のように起動する。`/absolute/path/to/nova-checkout` は、登録された clone または作業する nova worktree の絶対パスに置き換える。

```bash
claude --add-dir /absolute/path/to/nova-checkout
pi --skill /absolute/path/to/nova-checkout/.agents/skills
```

- Claude Code は `/context` のスキル一覧で、pi は起動時のスキル一覧や `/skill:` の補完で確認する（非対話で確認するときは RPC の `get_commands` の `source: "skill"`）
- clone と worktree の両方を `--add-dir` で足すと、Claude Code の worktree 側は `.claude/worktrees/<topic>:<name>` の名前になる。スキル自身を直す作業では、編集対象の worktree 側を使う。pi も `--skill` には編集対象の worktree のパスを渡す
- スキルの相対パスはワークスペースの起動ディレクトリではなく、スキルが指定する nova の root を基準にする。永続下書きの保存先は「下書きの置き場所」のとおり、登録された clone の root である

## 公開前の秘密検査

commit 後・push 前に、`repository-ownership` の `scan_before_push nova <base-remote> <base-branch>` を実行する。base の `.gitleaks.toml` と、Dev Container に導入済みの approved pin の Gitleaks で、未公開の commit を検査する。base の値は `repository-ownership` の「公開前の秘密検査」の決め方に従う。関数の定義と `TOOL_ROOT` は、`repository-ownership` の route check のブロックと同じ Bash 呼び出しで設定する。

検査に成功したときだけ、検査した commit の SHA が標準出力に出る。その SHA をそのまま、自分が作った新しい feature branch に push する。検査の後に変わった HEAD を push しない。検出・設定の取得・scanner の失敗を成功扱いしない。

```bash
SCANNED_SHA="$(scan_before_push nova <base-remote> <base-branch>)" && [[ -n "$SCANNED_SHA" ]] \
  && git push -u origin "${SCANNED_SHA}:refs/heads/<branch>"
```

- `.gitleaks.toml` は、組み込みの規則に、キャラクター保管所（`character-sheets.appspot.com`）のシートの URL の key（App Engine のデータの識別子で、認証情報ではない）だけを `generic-api-key` から除く許可リストを足したもの（`bf2d14e`、usaturn/agent-workspace#812）。シナリオに書いたシートの URL を直しても、検査は止まらない。設定を変えるときは、別の Issue にする
- nova には CI が無い（`ci_required = false`）。PR は、登録の `verify`（文書を変えたときは「検証」節の `make html` も）とこの検査の成功で判断する。ワークスペースの CI 免除は、`ci_required = true` のほかの登録先には適用しない

## rst-writer の profile

既定の profile は指定しない。`maatlog` は MaatLog の用語集と配置の専用で、`oss-python-extension` は OSS の Sphinx 拡張の文書向けなので、どちらも nova のシナリオ・解説に使わない。rst-writer で文書を書くときに profile が必要になったら、その不足を報告して確認する。nova 用の profile の追加は、別の変更とする。

## 移行中の注意

- 旧 GitLab の checkout（ホストの `/home/usaturn/repo/nova`。旧 Dev Container では `/workspaces/nova`）にある `CLAUDE.md`・`.claude/`・`.mcp.json` などの指示とスキルは、ワークスペースの `AGENTS.md` とこの規則ファイルより優先しない。作業の規則（`master` の扱い、worktree、superpowers の成果物を commit しないこと）は `AGENTS.md` で置き換わった
- clone の root に `.superpowers/`・`.claude/`・`CLAUDE.md` を置くと未追跡のファイルになり、`prepare` がその clone を skipped にする。`.superpowers/` は usaturn/nova#1 が `.gitignore` に足す
- 文書の作業に使うスキル 5 個は、usaturn/nova#1 が nova の `.agents/skills/` に置く。使い方は usaturn/agent-workspace#819 がこの規則ファイルの「スキル」節に書く

## Issue の対象領域（area: ラベル）

このリポジトリの Issue に付ける `area:` の値。形と付け方は `.agents/issue-format.md`。1 Issue に 1 つ以上、最も具体的なものを付ける。

| ラベル | 色 | 説明 |
|---|---|---|
| `area: scenario` | `1d76db` | シナリオ・シナリオ解説 |
| `area: house-rules` | `1d76db` | ハウスルール解説 |
| `area: build` | `1d76db` | Sphinx の設定・ビルド・プレビュー・検証 |
