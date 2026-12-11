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

既定の clone は `projects/nova-parser`。`prepare` の setup は `uv sync --locked --all-groups` で、`pyproject.toml` と `uv.lock` がずれていると失敗する。clone 自身は編集せず、その最新の `origin/main` から親の `.claude/worktrees/` に作った worktree で作業する。新しい worktree には `.venv` が無いので、下の「検証」の `verify.sh` の中の `uv sync` が作る。

setup を変えたときは、その変更を含む commit に進めたワークスペースの main worktree で `prepare` を実行し直すと、既にある clone に反映される。Dev Container の作成・リビルドでも `prepare` が実行される。`prepare` は、未コミットの変更も未追跡のファイルも無い clone なら、そのまま使って（`present`）setup を実行し直す。未追跡のファイル（clone の root に置いた `schema/` など）があると skipped になり、setup も実行しない。また、`prepare` は clone の fetch・checkout をしない。clone が usaturn/nova-parser#37 より前の commit のままだと、追跡された `uv.lock` が無いので `--locked` の setup が失敗する。clone の `git status --porcelain` が空なら、main worktree の root で先に clone を `origin/main` に進めてから `prepare` を実行する。

```bash
git -C projects/nova-parser fetch origin main \
  && git -C projects/nova-parser checkout --detach origin/main \
  && uv run --project tools/devenv --locked python -m tools.workspace prepare nova-parser </dev/null
```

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
- `nova-parser-regional` の既定の待受は `127.0.0.1:8000`。WSL mirrored と host network では Windows から同じ番号で開く。blog の `sphinx-autobuild` と同時に使う場合は `--port` で変える。直接開けない環境でのみ VS Code の Ports 画面で必要なポートを転送する

## 検証

PR の検証は [AGENTS.md「PR の検証」](../../AGENTS.md#pr-の検証) に従う。`projects.toml` に `required_checks` があるため、push 前にローカルで全件の `verify` を実行する必要はない。push 前に下の [公開前の秘密検査と CI](#公開前の秘密検査と-ci) の手順で秘密検査を行い、検査した SHA を push する。PR の公開後と追加の push 後は、PR の最新 HEAD で `projects.toml` の `required_checks` がすべて成功したことを確かめる。

CI を手元で再現するときや失敗を切り分けるときは、worktree の root で、登録の `verify`（`./scripts/ci/verify.sh`）を使う。引数を省くと `full` になる。公開 CI の workflow `ci` の `verify` ジョブも、同じスクリプトを実行する。

```bash
./scripts/ci/verify.sh
```

- `uv lock --check` → `uv sync --locked --all-groups` → `ruff check src tests` → `ruff format --check src tests` → `pytest -q` → `uv audit --locked` の順に実行し、最初に失敗した手順の終了コードで止まる。すべて成功なら 0。受け付ける引数は無しか `full` だけで、ほかの名前・空文字列・2 つ以上の引数は、何も実行せずに 64 で終わる。仕様は usaturn/nova-parser#37 の完了のコメントにある
- lock とずれていると成功しない。`pyproject.toml` と `uv.lock` がずれている、または `uv.lock` が無いと、最初の `uv lock --check` で失敗する。依存を変えたら、`uv lock`（`uv add` は自動）で作り直した `uv.lock` を同じ commit に含める
- 新しい worktree の `.venv` は、この中の `uv sync` が作る。作るのは ignore されるもの（`.venv/`・`.pytest_cache/`・`.ruff_cache/`・`__pycache__/`）だけで、追跡対象のファイルは変えない。実行の前後で `git status --porcelain` が変わらないことを確かめる
- 標準入力を閉じるので、確認で止まらない。uv の Python の選択は呼び出し元の環境に従い、Dev Container（`UV_PYTHON_PREFERENCE=system`・`UV_PYTHON_DOWNLOADS=manual`）では system の Python 3.14 を使い、ほかの版を取得しない
- ネットワークを使う（キャッシュに無い依存の取得と、`uv audit` の脆弱性の情報）。`uv audit` が脆弱性を見つけると失敗する。ignore で隠さず、依存の更新で直す。uv 0.13.1 の `uv audit` は experimental の警告を 1 行出すが、失敗ではない
- 16 件ほどの skip は、gitignore した `Images/` のサンプル画像が無いためで、失敗ではない
- 途中で止めるときは、シグナルをプロセスグループに送る（端末の Ctrl-C、`timeout` の既定）。スクリプトの PID だけに送ると、実行中の手順が終わるまで止まらない
- 開発中は `uv run --locked pytest <対象>`・`uv run --locked ruff check <対象>` を必要に応じて実行してよい。手元で全件を確かめるときは `verify.sh` を 1 回実行し、個別のコマンドで代用しない

## 公開前の秘密検査と CI

commit 後・push 前に、`repository-ownership` の `scan_before_push nova-parser <base-remote> <base-branch>` を実行する。公開 CI の `secret-scan` と同じ base の `.gitleaks.toml`（組み込みの規則だけで、allowlist は無い）と、Dev Container に導入済みの Gitleaks で、未公開の commit を検査する。base の値は `repository-ownership` の「公開前の秘密検査」の決め方に従う。作業ツリーの `.gitleaks.toml`・環境変数・inline の allow コメントでは検査を緩められず、作業ツリーに `.gitleaksignore` があれば止まる。関数の定義と `TOOL_ROOT` は、`repository-ownership` の route check のブロックと同じ Bash 呼び出しで設定する。

検査に成功したときだけ、検査した commit の SHA が標準出力に出る。その SHA をそのまま、自分が作った新しい feature branch に push する。検査の後に変わった HEAD を push しない。検出・設定の取得・scanner の失敗を成功扱いしない。

```bash
SCANNED_SHA="$(scan_before_push nova-parser <base-remote> <base-branch>)" && [[ -n "$SCANNED_SHA" ]] \
  && git push -u origin "${SCANNED_SHA}:refs/heads/<branch>"
```

`projects.toml` は `ci_required = true` で、ワークスペースの CI 免除（`ci_required = false`）は適用しない。`required_checks` に登録しているのは `verify` のみで、公開 PR の最新 HEAD で成功したことを確かめる。

- `verify`: workflow `ci`（`.github/workflows/ci.yml`）のジョブ。`pull_request` で `./scripts/ci/verify.sh` を実行する（usaturn/nova-parser#38）

workflow `secret-scan`（`.github/workflows/secret-scan.yml`、usaturn/nova-parser#36）は、PR では `pull_request_target` だけで起動する。nova-parser にはこのイベントを許可する Actions のポリシーがなく、2026 年 12 月からの GitHub の既定の制限で PR では起動しない。PR の HEAD に `secret-scan` が付かず、登録するとワークスペースの判定が待機のままになるため、`required_checks` には登録しない。

`required_checks` に追加するのは、利用者が `.github/workflows/secret-scan.yml` に限って `pull_request_target` を許可するポリシー（sphinx-riddle-whisper のポリシー `29607` と同じ形）を設定し、実際の PR の最新 HEAD で `secret-scan` の成功を確かめた後とする。それまでは、上記の手順で行う push 前のローカルの秘密検査と、`main` への push で動く `secret-scan` で検査する。

2026-10-18 に取得した時点では、nova-parser に ruleset も branch protection もなく、GitHub 側で `verify` は必須ではなかった。GitHub 側の必須チェックへの追加は利用者が行う（手順は usaturn/nova-parser#38 の完了のコメント）。ワークスペースでは `tools/workspace/checks.py` が `verify` などの登録名を完全一致で照合する。登録したチェックが付かない場合は待機し、`SKIPPED` などは失敗として扱う。

## nova-parser から移した開発手順

usaturn/nova-parser の `6b15af1` にあった開発環境のファイル（`CLAUDE.md`・`.claude/`・`.agents/`・`.devcontainer/` など 94 件）のうち、nova-parser 固有の事実だけをこの節に移した。94 件それぞれの処置（移した・ワークスペースの何で置き換わるか・削除だけ）は [#735 の処置の一覧](https://github.com/usaturn/agent-workspace/issues/735#issuecomment-6250821029) にある。スキル 13 個とサブエージェント 6 個は移していない（usaturn/agent-workspace#733 の D1）。旧 python-tdd-team とそのサブエージェントの手順は superpowers の TDD・SDD で置き換え、検証は「検証」節の手順で行う。

### コードとコマンド

- アプリのコードは `src/nova_parser/`、テストは `tests/` にある。コマンドのエントリポイントは `pyproject.toml` の `[project.scripts]`、`nova-parser` のモード（「概要」節）と CLI の引数は `src/nova_parser/main.py` で定義する
- Python のコマンドは `uv` で実行する。依存の追加は `uv add <package>`、開発用は `uv add --dev <package>`（`[dependency-groups]` の `dev`）
- ruff の設定は `pyproject.toml` の `[tool.ruff]`（`target-version = "py314"`、`line-length = 119`、lint は `F`・`B`・`I`・`E`・`W`）。nova-parser の `README.md` が案内する `uv run task ruff`（taskipy の `ruff` タスク）は、lock の ruff（`dev` グループ）で `ruff check --fix --unsafe-fixes src/ tests/ && ruff format src/ tests/` を実行し、ファイルを書き換える。修正に使い、合否は書き換えない「検証」節の `verify.sh` で判定する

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

## Issue の対象領域（area: ラベル）

このリポジトリの Issue に付ける `area:` の値。形と付け方は `.agents/issue-format.md`。1 Issue に 1 つ以上、最も具体的なものを付ける。

| ラベル | 色 | 説明 |
|---|---|---|
| `area: ocr` | `1d76db` | nova-parser の OCR・構造化抽出 |
| `area: semistructure` | `1d76db` | nova-parser-semistructure（半構造化パイプライン） |
| `area: regional` | `1d76db` | nova-parser-regional（Web ツール） |
| `area: docs` | `1d76db` | README・docs/ の文書 |
| `area: test-ci` | `1d76db` | テスト・検証・CI |
