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

worktree の root で `uv run --locked --all-groups make serves` を実行すると、HTML をビルドしてから `_build/html` をポート 9200 で配信する。ワークスペースの Dev Container は 9200 を forward する（usaturn/agent-workspace#818 より前に作った Dev Container では、再ビルドの後に効く）。

- `make serves` は、9200 で待ち受けているプロセスを `fuser -k` で止めてから配信する。ほかの worktree のプレビューも止まる
- 2026-10-28 の時点で、ビルドには約 74 秒かかり、警告が 386 件出る（大半は `term not in glossary`）。警告は失敗ではない
- `_build/` は nova の `.gitignore` が無視する

## 検証

worktree の root で、登録の `verify` を `</dev/null` で 1 回実行し、終了コードで判定する。

```bash
uv run --locked --all-groups pytest -q scripts/tests </dev/null
```

- 今の `verify` は暫定で、`scripts/tests` の pytest だけを実行する。Sphinx のビルドは含まない。usaturn/nova#2 が `scripts/ci/verify.sh` を作ったら、usaturn/agent-workspace#819 が `projects.toml` の `verify` とこの節を差し替える
- 新しい worktree の `.venv` は、この中の `uv` が作る。作るのは ignore されるもの（`.venv/`・`.pytest_cache/`・`__pycache__/`）だけで、追跡対象のファイルは変えない。実行の前後で `git status --porcelain` が変わらないことを確かめる
- uv の Python の選択は呼び出し元の環境に従い、Dev Container（`UV_PYTHON_PREFERENCE=system`・`UV_PYTHON_DOWNLOADS=manual`）では system の Python 3.14 を使う
- 暫定の `verify` には Sphinx のビルドが入っていない。文書を変えたときは、worktree の root で `uv run --locked --all-groups make html SPHINXOPTS=-q </dev/null` も実行し、終了コード 0 を確かめる（警告は失敗ではない）。`Makefile` の make mode（`sphinx-build -M`）なので、`make serves` と同じく `_build/html` に出力し、doctree は `_build/doctrees` に置く

## 公開前の秘密検査

commit 後・push 前に、`repository-ownership` の `scan_before_push nova` を実行する。base（`origin/main`）の `.gitleaks.toml` と、Dev Container に導入済みの approved pin の Gitleaks で、未公開の commit を検査する。関数の定義と `TOOL_ROOT` は、`repository-ownership` の route check のブロックと同じ Bash 呼び出しで設定する。

検査に成功したときだけ、検査した commit の SHA が標準出力に出る。その SHA をそのまま、自分が作った新しい feature branch に push する。検査の後に変わった HEAD を push しない。検出・設定の取得・scanner の失敗を成功扱いしない。

```bash
SCANNED_SHA="$(scan_before_push nova)" && [[ -n "$SCANNED_SHA" ]] \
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
