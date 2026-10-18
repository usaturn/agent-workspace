# nova-parser（usaturn/nova-parser）の規則

`projects.toml` の `[projects.nova-parser]` に登録したリポジトリの規則。作業の前に `repository-ownership` が読ませる。

## 概要

書籍やゲーム資料の画像・PDF から、Gemini（Google AI Studio・Vertex AI Express）・Document AI・Cloud Vision で OCR と構造化抽出を行うアプリケーション。アプリのコード・テスト・利用者向けの文書はこの公開リポジトリに置き、開発環境・エージェントの設定はワークスペースに置く。

- `nova-parser`: OCR・構造化抽出の CLI。モードは `plain`・`structured`・`structured_tsv`・`gamedata`・`schema`・`docai`・`docai_plain`・`schema_propose`・`extract`・`crop`
- `nova-parser-semistructure`: OCR の `*.regions.json` を JSONL と派生ビューに変換する半構造化パイプラインの CLI
- `nova-parser-regional`: ブラウザで画像に矩形を描き、Cloud Vision で OCR する Web ツール。ブロック粒度に「縦ブロック（Gemini）」を選んだときだけ Gemini を使う
- `requires-python = ">=3.14"`。ワークスペースの system の Python 3.14 で満たす
- public リポジトリだが、配布物は公開しない（`release = false`。version-export の対象外）
- 利用者向けの文書は `README.md` と `docs/usage.md`・`docs/regional-ocr.md`・`docs/semistructure.md`（Markdown）

## 準備と作業場所

既定の clone は `projects/nova-parser`。`prepare` の setup は暫定で `uv sync --all-groups`（`uv.lock` がまだ無いので `--locked` を付けない）。clone 自身は編集せず、その最新の `origin/main` から親の `.claude/worktrees/` に作った worktree で作業する。新しい worktree には `.venv` が無いので、下の「検証」の `uv run` が作る。

編集・検証・commit の前に、worktree の root で `repository-ownership` の `assert_working_root nova-parser` を実行する。Issue / PR は常に `--repo usaturn/nova-parser`。

公開リポジトリなので、Issue・PR・commit message に、ワークスペースの非公開の内容（private な Issue の詳細、ローカルのパス、引き継ぎ資料）を書かない。ワークスペースの Issue は番号へのリンクだけにする。

nova-parser の `.gitignore` にある `/.worktrees/` は、旧 Dev Container でリポジトリの中に worktree を置いていた名残である。そこに worktree を作らない。

## 移行中の注意

clone や worktree の commit に、nova-parser 自身の開発環境のファイル（`CLAUDE.md`・`.claude/`・`.agents/`・`.devcontainer/`・`.mcp.json`・`opencode.json`・`mise.toml` など）がある場合（usaturn/nova-parser#35 のマージより前の commit）、それらの指示・スキル・サブエージェント・MCP の設定は、ワークスペースの `AGENTS.md` とこの規則ファイルより優先しない。引き継ぎには `nova-parser-claude-handoff` ではなく、ワークスペースの `agent-handoff` を使う。

## 実データでの実行

実データ（`.env`・`.secrets/`・`Images/`・`Output/`）は、登録された clone（`project_clone nova-parser` が出すパス）の root に置く。スキーマの JSON（旧 checkout の `schema/` など）は、`schema/` が nova-parser の `.gitignore` に無いので、ignore される `Output/` の下（例 `Output/schema/`）に置く。データを移すのは利用者で（usaturn/agent-workspace#737）、エージェントは秘密のファイルを作成・移動・複写しない。

アプリは次のパスを使う。

- `.env`: python-dotenv の `load_dotenv()` が、呼び出し元のファイル（worktree の `src/nova_parser/` の下）の位置から親へ探す。worktree から実行しても clone の `.env` は見つからない
- Document AI の鍵: `GOOGLE_APPLICATION_CREDENTIALS`、checkout の root か cwd の `.secrets/docai-sa.json`、ADC の順。Cloud Vision（`nova-parser-regional`）は ADC を使う（`gcloud auth application-default login`）
- `Images/`・`Output/`・`schema/`: cwd からの相対パス

worktree のコードを実データで動かすときは、clone の root を cwd にし、worktree を `--project` で、`.env` を `--env-file` で渡す。`Images/`・`Output/`・`schema/` と `.secrets/docai-sa.json` は cwd（clone）から解決される。

```bash
# repository-ownership の route check のブロックと同じ Bash 呼び出しで実行する
APP_ROOT="$(project_clone nova-parser)" && [[ -n "$APP_ROOT" ]] \
  && cd -- "$APP_ROOT" \
  && uv run --project "<worktree の root の絶対パス>" --env-file .env nova-parser --mode docai Images/<入力>
```

- `--env-file` のファイルが無いと、uv は `No environment file found` で止まる。`.env` を使わないとき（Gemini キーの要らない `nova-parser-regional` など）は `--env-file .env` を外す
- worktree に `.env`・`.secrets/`・`Images/` を写したり、symlink を置いたりしない。秘密の複写になるうえ、`.gitignore` の `Images/` はディレクトリにしか当たらないので、symlink は未追跡のファイルとして commit されうる
- `schema/` は nova-parser の `.gitignore` に無い。clone に置くと未追跡のファイルになり、`prepare` はその clone を skipped にする（setup も実行しない）。`schema_propose` の出力は `--schema-output` で `Output/` の下に向け、`extract` の `--schema` にもそのパスを渡す
- 実行の前後で clone の `git status --porcelain` が変わらない（実行が未追跡のファイルを作っていない）ことを確かめる
- `nova-parser-regional` の既定のポート 8000 はワークスペースで forward 済み。blog の `sphinx-autobuild` も 8000 を使うので、同時に使うときは `--port` で変え、VS Code の Ports 画面で追加する

## 検証

暫定の手順である。公開リポジトリに `uv.lock`・`scripts/ci/verify.sh`・CI ができたら、`projects.toml` の `verify`・`setup` とこの節を差し替える（usaturn/agent-workspace#736）。

worktree の root で、登録の `verify` を 1 回実行し、終了コードで判定する。

```bash
uvx ruff check src tests && uvx ruff format --check src tests && uv run --all-groups pytest -q --ignore=tests/test_skill_creator_plus_yaml.py
```

- ruff の lint・format の検査、pytest の順に実行し、最初に失敗したところで止まる
- lock を使わない。`uv.lock` は nova-parser の `.gitignore` で除外されていて、依存は実行のたびに解決し直される。新しい worktree の `.venv` と（ignore された）`uv.lock` は `uv run` が作る。ruff は依存に無いので、nova-parser の taskipy の `ruff` タスクと同じく `uvx` の版を使う
- `tests/test_skill_creator_plus_yaml.py` は開発環境のテストで、`/workspaces/nova-parser` を固定パスで参照するため、登録された clone と worktree では 2 件が必ず失敗する。usaturn/nova-parser#35 が消すまで、このファイルだけを `--ignore` で除外する。ファイルが無くなっても `--ignore` は失敗しない。ほかのテストの失敗は隠さない
- 16 件ほどの skip は、gitignore した `Images/` のサンプル画像が無いためで、失敗ではない
- 対話の確認は出ない。標準入力を閉じても（`bash -c '<verify>' </dev/null`）同じ結果になる。uv の Python の選択は呼び出し元の環境に従い、Dev Container（`UV_PYTHON_PREFERENCE=system`・`UV_PYTHON_DOWNLOADS=manual`）では system の Python 3.14 を使い、ほかの版を取得しない
- 実行の前後で `git status --porcelain` が変わらないことを確かめる。usaturn/nova-parser#37 で `uv.lock` が追跡対象になった後は、lock を使わないこの手順が `uv.lock` を書き換えうる。差し替えまでの間に `uv.lock` が変わったら、その差分を commit に含めず、報告する
- 開発中の関連検査は `uv run --all-groups pytest <対象>`・`uvx ruff check <対象>`。最終の検証は上の 1 行で行い、個別のコマンドで代用しない

## 公開前の秘密検査と CI

暫定の手順である。公開リポジトリの `main` に `.gitleaks.toml` が入ったら（usaturn/nova-parser#36）、下の関数は止まって `repository-ownership` の `scan_before_push nova-parser` を案内する。この節の差し替えは usaturn/agent-workspace#736 が行う。

base に `.gitleaks.toml` が無いので、`scan_before_push` は使えない。代わりに、commit 後・push 前に次の関数で未公開の commit（`origin/main..HEAD`）を検査する。`scan_before_push` と同じく、Dev Container に導入済みの approved pin の Gitleaks を使い、環境変数・inline の allow コメントで検査を緩めず、作業ツリーに `.gitleaksignore` があれば止まる。違いは、base の設定の代わりに、Gitleaks の既定の規則だけの設定を `--config` で渡す点である。Gitleaks は `--config` が無いと走査対象の `.gitleaks.toml` を既定の規則より優先するが、`--config` を渡すと作業ツリーの `.gitleaks.toml` は読まれない。このため、`.gitleaks.toml` を足す PR（usaturn/nova-parser#36）でも止まらずに検査できる。関数は `repository-ownership` の route check のブロック（`TOOL_ROOT`・`assert_working_root` など）と同じ Bash 呼び出しで定義して使う。

```bash
# nova-parser の暫定の秘密検査。成功時だけ検査した commit の SHA を出す
scan_before_push_nova_parser() (
    set -euo pipefail
    assert_working_root nova-parser || return 1
    # Gitleaks は走査対象の .gitleaksignore も読むので、作業ツリーにあれば止まる
    if [[ -e .gitleaksignore || -L .gitleaksignore ]]; then
        printf 'scan_before_push_nova_parser: .gitleaksignore would hide findings; stop before push\n' >&2
        return 1
    fi
    git fetch --no-tags origin main >&2 || return 1
    base_sha="$(git rev-parse --verify origin/main)" || return 1
    if git cat-file -e "${base_sha}:.gitleaks.toml" 2>/dev/null; then
        printf 'scan_before_push_nova_parser: origin/main has .gitleaks.toml; use scan_before_push nova-parser instead\n' >&2
        return 1
    fi
    scanned_sha="$(git rev-parse --verify HEAD)" || return 1
    scan_dir="$(mktemp -d)" || return 1
    trap 'rm -rf -- "${scan_dir:?}"' EXIT
    # 既定の規則だけの設定。--config は走査対象の .gitleaks.toml より優先する
    printf '[extend]\nuseDefault = true\n' > "$scan_dir/config.toml" || return 1
    printf '' > "$scan_dir/ignore" || return 1
    # マージ commit も各親との差分として検査する。-m は利用者の log.diffMerges に従い、off や combined 系では Gitleaks が差分を検査できない
    env -u GITLEAKS_CONFIG -u GITLEAKS_CONFIG_TOML \
        gitleaks git --redact --ignore-gitleaks-allow --config "$scan_dir/config.toml" \
        --gitleaks-ignore-path "$scan_dir/ignore" --log-opts="--diff-merges=separate ${base_sha}..${scanned_sha}" . >&2 || return 1
    printf '%s\n' "$scanned_sha"
)
```

検査した commit の SHA をそのまま、自分が作った新しい feature branch に push する。検査の後に変わった HEAD を push しない。検出・設定の取得・scanner の失敗を成功扱いしない。

```bash
SCANNED_SHA="$(scan_before_push_nova_parser)" && [[ -n "$SCANNED_SHA" ]] \
  && git push -u origin "${SCANNED_SHA}:refs/heads/<branch>"
```

`projects.toml` の `ci_required = false` は暫定の扱いである（usaturn/agent-workspace#733 の D3）。nova-parser には確かめる公開 CI がまだ無いので、PR は、登録の `verify` の成功と上の秘密検査の成功で判断する。review-fix-planning の `finalize.py` は、登録の `ci_required = false` を見て CI の確認を省く。usaturn/nova-parser#38 で CI、#36 で `secret-scan` が入った後に、usaturn/agent-workspace#736 が `ci_required = true` に戻す。

## nova-parser から移した開発手順

usaturn/nova-parser の `6b15af1` にあった開発環境のファイル（`CLAUDE.md`・`.claude/`・`.agents/`・`.devcontainer/` など 94 件）のうち、nova-parser 固有の事実だけをこの節に移した。94 件それぞれの処置（移した・ワークスペースの何で置き換わるか・削除だけ）は [#735 の処置の一覧](https://github.com/usaturn/agent-workspace/issues/735#issuecomment-6250821029) にある。スキル 13 個とサブエージェント 6 個は移していない（usaturn/agent-workspace#733 の D1）。旧 python-tdd-team とそのサブエージェントの手順は superpowers の TDD・SDD で置き換え、検証は「検証」節の手順で行う。

### コードとコマンド

- アプリのコードは `src/nova_parser/`、テストは `tests/` にある。コマンドのエントリポイントは `pyproject.toml` の `[project.scripts]`、`nova-parser` のモード（「概要」節）と CLI の引数は `src/nova_parser/main.py` で定義する
- Python のコマンドは `uv` で実行する。依存の追加は `uv add <package>`、開発用は `uv add --dev <package>`（`[dependency-groups]` の `dev`）
- ruff の設定は `pyproject.toml` の `[tool.ruff]`（`target-version = "py314"`、`line-length = 119`、lint は `F`・`B`・`I`・`E`・`W`）。nova-parser の `README.md` と旧スキルが使う `uv run task ruff` は `uvx ruff check --fix --unsafe-fixes src/ tests/ && uvx ruff format src/ tests/` で、ファイルを書き換える。修正に使い、合否は書き換えない「検証」節の手順で判定する

### Gemini と Document AI の設定

- Gemini のクライアントは `src/nova_parser/gemini_backend.py` だけが作る。`GEMINI_API_KEY`（Google AI Studio）があれば優先し、HTTP 429 を観測したら、同じプロセスの中では Vertex AI Express（`VERTEX_AI_API_KEY`）に切り替えたまま戻らない。`GEMINI_API_KEY` が無ければ最初から `VERTEX_AI_API_KEY` を使う
- クライアントは `vertexai=` を明示して作るので、`GOOGLE_GENAI_USE_VERTEXAI` は効かない。旧 `CLAUDE.md` の「Vertex AI Express モード（API キー認証）で動作し、`.env` に `GOOGLE_GENAI_USE_VERTEXAI`・`VERTEX_AI_API_KEY` を置く」は古い記述である
- Document AI を使うモードは `DOCUMENT_AI_PROCESSOR`（OCR プロセッサのリソース名）を読む。鍵の探し方は「実データでの実行」節
- 変数の一覧と、どのモードがどの変数を使うかは、nova-parser の `README.md` の「環境変数」にある。値は `.env` に置き、この規則ファイル・Issue・PR に書かない

### テスト

- テストは `tests/test_<対象>.py` に置き、関数は `test_<対象>_<期待される振る舞い>` と名付ける
- 外部 API（Gemini・Document AI・Cloud Vision・pydantic-ai の Agent）は呼ばず、`monkeypatch` と fake で差し替える。そのため、テストは API キーが無くても通る
- 共通の fake は `tests/conftest.py` にある。`FakeGeminiClient`・`FakeDocAIClient` は Gemini と Document AI（`test_ocr.py`・`test_documentai.py`）、`FakeVisionClient`・`make_fake_factory` は `nova-parser-regional` の Cloud Vision、`FakePydanticAgent`・`replace_generate_json` は pydantic-ai と `nova_parser.gamedata.generate_json`（`test_structured.py`・`test_gamedata.py`）を差し替える。`FakeGeminiClient`・`FakeDocAIClient`・`FakePydanticAgent` は、応答か例外をキューの順に返し（例外は送出する）、呼び出しを `calls` に記録する。`replace_generate_json` も応答か例外をキューの順に返すが、呼び出しの記録は戻り値の list で返す。`FakeVisionClient` は `_FakeResponse` をキューの順に返し、最後の 1 件は繰り返し返す。例外は送出しないので、Vision の失敗は `_FakeResponse(error_message=...)` で表す。呼び出しは `text_detection` を `calls`、`document_text_detection` を `document_calls` に記録する。`make_fake_factory` は同じ client を返す factory で、呼び出しの回数を `calls` に数える。`reset_gemini_backend` fixture は、`GEMINI_API_KEY` をテスト用の値にし、`VERTEX_AI_API_KEY` を消して、バックエンドの選択を初期化する
- 実 API を呼ぶテストを足す場合は、`GEMINI_API_KEY` と `VERTEX_AI_API_KEY` のどちらも無ければ skip する。worktree には `.env` が無いので、環境変数にキーが無ければ skip になる
- 異常系として、空の入力・不正な型・Gemini と Document AI の呼び出しの失敗・トークンの上限超過・文字化け・ファイルが無い・環境変数が無い・画像が 0 枚・巨大な入力を確かめる（旧 python-test-author の観点）

### 変更の進め方

- モードを足す・変えるときは、どのモードの変更か（新しいモードか）を Spec に書き、`src/nova_parser/main.py` の CLI の引数と、既存の出力形式（JSON・TSV・Markdown、`Output/` の下のファイル）を壊さないことを確かめる（旧 python-requirements・python-architect の確認事項）
- 利用者向けの文書は日本語で書く。`README.md` は概要（セットアップ・環境変数・クイックスタート）にとどめ、詳しい説明は `docs/` の Markdown に書いて `README.md` からリンクする。実装していない機能や予定は書かない（旧 doc-writer）
- commit message は Conventional Commits の形で、subject を日本語で書く（例: `feat(regional): 縦ブロック（Gemini）モードを追加する`）。scope は直近の履歴に合わせて付ける。body も日本語で、なぜ変えたか・何を変えたか・影響を書く（旧 git-commit・commit-detailed）。公開リポジトリなので、ワークスペースの非公開の内容は書かない（「準備と作業場所」節）
