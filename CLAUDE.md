# CLAUDE.md

## リポジトリの概要

Python のドキュメント生成ツール Sphinx のブログ拡張 MaatLog

## 基本


## 基本ルール

- ユーザの指示が曖昧な場合は AskUserQuestion ツールを積極的に使う
- 実装速度よりコード品質、保守性、テスト容易性を優先する
- 計画や設計が必要な変更では、十分に検討してから実装に入る
- `docs_draft/` 配下はドラフトドキュメントである為、指定があった時以外は勝手に読み込んではいけない
- エージェントは自動でデプロイ／プロビジョニングせず、必ず人間が実行する。ただし **MaatLog 自身のリリースは例外**とし、スキル: version-export の手順に限り、PR マージ・公開リポジトリへの push・`v*` タグ push（= PyPI 公開ワークフローの発火）・GitHub Release 作成までをエージェントが実行する。この例外は `usaturn/maatlog-poc` と `usaturn/maatlog` のリリース経路にのみ適用し、他のデプロイ／プロビジョニングには波及させない
- 指示された時以外に勝手に git commit しない。例外として @.claude/worktrees/ や @/tmp/ 配下の Worktree 内の branch であれば自由に commit, PR して良い
- スキル: superpowers で作成する Spec ファイル, Plan ファイルは `$MAIN_ROOT/docs_draft/superpowers` 配下に配置する。`docs_draft/` は `.gitignore` 対象のため、これらは履歴に残らない(= **コミットしない**)。superpowers 標準の保存先 `docs/superpowers/` は使用しない。形式は Markdown (`.md`) とする
- スキル: superpowers:executing-plans, superpowers:subagent-driven-development でリポジトリを更新する際は、worktree で作業し commit、PR まで実行すること
- ローカルに `main` ブランチを作成しない
- 正とするブランチは常に `origin/main`
- `origin/main` を更新する変更は、`origin/main` から worktree を作成して feature ブランチ上で作業し、PR で取り込む。`main` 上では commit しない
- PR をした場合は、 CI を確認しなくて良い。プライベートリポジトリの maatlog-poc は課金の問題で CI が失敗する
- 「ドキュメントを作成せよ」などと指示を受け、ドキュメントを作成する場合は必ず `source/` 配下ではなく、 `docs_draft/` 配下に restructuredtext 形式で作成する
- リポジトリ内の python ツールは全て uv で実行する
- エージェントの永続シェルで `export HOME=...` してはならない。一時ホームが必要な検証は `env HOME="$tmpdir" ...` のワンショットに限る（`export` すると後続の `gh` / `git` が別ホームを見て未認証になる）
- 親リポジトリで full verification を実行する前に `git submodule update --init public` を実行する
- Gitleaks は `.devcontainer/install_beforehand.bash` と同じ approved pin を使う。Dev Container では事前導入済み
- 検証入口は `./scripts/ci/verify.sh full` とする
- MaatLog の開発が安定するまで、Theme API の更新は下位互換しない破壊的変更とする。パッケージは公開済みだが既知の利用者がいないため、Theme API を破壊しても困る利用者はいない前提で進める
- 以下の Python 拡張とビルドバックエンドを使用する
    - pydantic
    - pytest
    - Pyright
    - uv build

## 長時間タスクの監視・復旧（SDD 運用）

スキル: superpowers:subagent-driven-development / superpowers:executing-plans で `./scripts/ci/verify.sh` 実行のような長時間タスクをサブエージェントに委譲する場合の、監視（stall 検知）と復旧のルール。

### stall 検知: レポート待ちに生存確認を OR 条件で組む

- **レポートファイル（例: `task-N-report.md`）の出現待ちだけに依存しない。** 対象タスクの生存確認を **OR 条件**で組み、レポートが出ないまま対象が消えた場合も検知できるようにする
- OR 条件の型:
  ```
  レポート出現 OR 対象タスク（プロセス／エージェント）が生存していない
  ```
  どちらか早い方で待機を終える。「レポート無しで消えた」は正常終了ではなく **異常終了**として扱い、即座に検知・報告する（レポートを待ち続けない）
- 実装手段はこの環境のツールに合わせる。foreground の `sleep` ループは使えないため:
  - 長時間コマンドを Bash の `run_in_background: true` で直接起動した場合、その完了通知（終了コード込み）自体が生存確認を兼ねる。無進捗の中間確認は `BashOutput` で出力を覗く
  - `Agent` ツールでサブエージェントに委譲した場合、完了通知に加えて対象プロセスの生存（後述の生存判定）や verify ログ（後述）の更新有無を代替の生存シグナルにする
  - 上記のポーリングは `Monitor` ツール（`command` が exit するまでイベントを流す）で組み、レポート出現・対象消滅のどちらかで exit するスクリプトを渡す
- 生存判定は次の優先順で選ぶ。**`pgrep -f` のパターンを監視コマンドにインラインで書くと、その文字列が監視プロセス自身の cmdline に載って自己マッチし、対象が死んでいても生存と誤判定する**（Issue #164）:
  1. **PID を `kill -0` で見る（第一選択）。** `scripts/ci/verify.sh` のログファイル名は末尾が verify.sh 自身の PID（`verify-<profile>-<UTC>-<pid>.log`）なので、印字されたログパスから取り出せる。`run_in_background: true` 直起動は前項の完了通知に委ねる
  2. PID がどうしても取れない場合に限り `pgrep -f` を使う。その場合は自己マッチ回避を必ず講じる（後述）
- 参考実装（第一選択。Monitor / バックグラウンド監視スクリプトに渡す想定）:
  ```bash
  # $LOG は verify.sh が印字したログパス。ファイル名末尾が verify.sh 自身の PID。
  pid="${LOG##*-}"; pid="${pid%.log}"
  [[ "$pid" =~ ^[0-9]+$ ]] || { echo "cannot derive verify.sh pid from LOG=$LOG" >&2; exit 1; }
  until [ -f "$REPORT" ] || ! kill -0 "$pid" 2>/dev/null; do
    sleep 30
  done
  ```
  PID 判定は cmdline に依存しないため自己マッチしない。ただし PID 再利用の可能性はあるので、待機終了後は必ずログ末尾の `EXIT=<code>` で終了状態を確かめる
- 参考実装（代替。PID が取れない場合に限る）:
  ```bash
  # 自己マッチ回避のため、この本文はスクリプトファイルとして渡す。
  # インライン（bash -c 等）で渡すなら TASK_MARKER をブラケットパターンにする。
  until [ -f "$REPORT" ] || ! pgrep -f "$TASK_MARKER" >/dev/null 2>&1; do
    sleep 30
  done
  ```
  `$TASK_MARKER` は次の条件をすべて満たす文字列にする:
  - **対象プロセスの cmdline に実際に現れる文字列に限る。** verify.sh 本体の cmdline は `bash ./scripts/ci/verify.sh <profile>` であり、**ログパスは含まれない**（ログパスが現れるのは verify.sh が内部で起動する `tee` の cmdline だけ）。よって **ログパスを `$TASK_MARKER` に使ってはならない**。使うと判定対象が verify.sh 本体ではなく tee の寿命という実装詳細にすり替わる
  - `full` のようなプロファイル名単体は `pgrep -f` の部分一致で無関係プロセスに当たるため、単体では使わない。`scripts/ci/verify.sh` のようなパス形と組み合わせて一意にする
  - 監視コマンドをインラインで渡す場合は `"[s]cripts/ci/verify\.sh"` のようなブラケットパターンにする。それでも監視コマンドの本文や外側のラッパの cmdline に素の `scripts/ci/verify.sh` が別途現れると自己マッチするため、**確実さを求めるなら 1.（PID 判定）を使う**
- verify.sh 系タスクの dispatch では、**手動での log redirect（固定名 `/tmp/verify-full.log` 等）を要求しない**。`scripts/ci/verify.sh` は実行のたびにタイムスタンプ付きログを自動生成し、そのパスをログ先頭と標準出力に印字する（保存先は `${VERIFY_LOG_DIR:-${TMPDIR:-/tmp}/maatlog-verify-logs}/verify-<profile>-<UTC>-<pid>.log`）。dispatch 文面では「印字されたログパスを報告に含めること」とだけ指示すればよい

### 無進捗（stall）検知

- 対象タスクは生存しているが進捗が無い状態も扱う。確認対象は verify.sh の自動ログの mtime（またはサイズ・最終行）の変化
- 進捗確認間隔: 目安として 10 分ごとに 1 回、前回確認時からログが更新されているかを見る
- 通知条件: 2 回連続（目安 20 分）で更新が無ければ stall とみなし、待機を継続したまま状態を報告する（対象が生存している限り強制終了はしない）
- **stall を検知したら、次のタスクを dispatch する前に必ず SendMessage 等で状態を push する。** サイレントに次の dispatch へ進まない

### 報告に含める項目

異常終了・stall のいずれを検知した場合も、報告には以下を含める:

- タスク識別子（dispatch した Task 番号、サブエージェント名、実行した verify.sh の profile など）
- ログ場所（verify.sh が印字した実際のログパス。固定パスを仮定しない）
- 終了状態（ログ末尾の `EXIT=<code>` から取得する。ログが無い／末尾に到達していない場合は「終了コード不明」と明記する）
- 最後に確認できた進捗（ログの最終行、mtime、またはレポートの途中経過）

### SDD実行運用（#221反映）

親 Issue #200 の「別セッションの進捗管理ルール」§5 / §7 / §8 / §9 の正本。#221（#202 実測に基づく即時修正・4 項目）由来。子 Issue を SDD で回す運用全般に適用する。

- Plan には contingency 節を必須化する。「Plan が完全コードを提示していても、最初の RED 実行で実環境の出力形式・API 挙動が前提と食い違った場合、契約の意味を保持する最小等価修正と ledger への記録を条件に継続を許可する（この条項により実装担当は STOP しない）」。Ruling 要求は契約の意味自体を変える場合のみ。根拠: #221 の 1（#202 で docutils 0.22 の `replace_self` による属性コピー、`:widths:` の float 出力、`linenos` の inline span 描画の 3 件ずれで約 23 分を要した）。
- 実装サブエージェントの開発ループは、触ったファイルに対応するテストと静的チェック（ruff / pyright）のみ。1,500 件規模のフル回帰を Task ごとに繰り返さない。フル回帰は最終 Task または `./scripts/ci/verify.sh full` で 1 回担保する。根拠: #221 の 2。
- テスト・lint・回帰は同期実行する。`run_in_background` で起動して完了待ちだけでターンを終えない。CLAUDE.md の stall 検知ルールは controller が verify.sh 等の長時間タスクを監視する場合の規定であり、実装サブエージェント内部の待ちをバックグラウンド化する根拠にしない。根拠: #221 の 3。
- controller はサブエージェントの完了通知を待つ。`TaskOutput(block=true)` の raw dump を読みに行かない。途中経過は出力ファイルを短く Read して覗く。根拠: #221 の 4。
- 各担当は着手から PR 作成までの所要時間と主要 Task 別の内訳を記録し、親 Issue または #221 の後継にコメントする。基準値: #202 実測（着手〜PR 約 2 時間 10 分）。効果の厳密な検証は #220 の計測基盤に引き継ぐ。

### 静的 lint 失敗時の autofix 復旧

PR #144 の検証では、pre-existing の ruff I001（import 順）で verify.sh が落ちた際、
本来 1 行の autofix で済むところを「報告 → 裁定 → 再実行」のラウンドを挟み、検証を
もう一度全走させる結果になった。これを防ぐための復旧ルール。

- 適用対象: `verify.sh` の**静的 lint ステップ**（`ruff check` の I001 等の import 順序、
  `ruff format --check`、`npm run check` 配下の eslint/prettier/stylelint）が失敗した場合に限る
- autofix してよい条件（すべて満たす場合のみ、サブエージェントの段階でその場で復旧してよい）:
  - 対象ファイルが 1〜2 件
  - `ruff --fix` / `ruff format` / `prettier --write` / `stylelint --fix` などによる機械的変換である
  - 挙動を変えない（ロジック変更を伴わない）
  - 適用前後の差分（`git diff`）を必ず確認する
- `ruff` の F401（未使用 import）は、**副作用のある import（Sphinx 拡張の `setup()` 登録や
  プラグイン登録目的の import 等）を消していないかを確認した上でのみ** autofix してよい。
  判断がつかない場合は autofix せず STOP する
- 以下は autofix 禁止。従来どおり STOP して報告し、controller の裁定を経る:
  - 意味を変える修正
  - `pyright` の型エラー潰し
  - `pytest` のテスト失敗
- 再実行範囲は、その時点の `scripts/ci/verify.sh` full プロファイルの実ステップ順に従う。
  本節はステップ列の正本ではない:
  - autofix 後、「未実行のステップを省略」してはならない。ログまたは手順からまだ走っていない
    と分かるものは実行する。「合格済みステップの不要な再実行を省く」と「未実行ステップを
    省略する」は別物であり、混同しない
  - 「合格済みステップの再利用」は、**同一 SHA・同一入力**（依存関係のロックファイルに
    変更が無く、autofix 対象ファイル以外に差分が無い）であることを根拠として示せる場合に
    限り許可する。根拠は報告に必ず残す
  - 「lint で落ちた時点では `pytest` は未実行」と決め打ちしない。lint 失敗より前に
    `pytest` が既に合格しているなら、対象外の変更が無い限り再実行しない。まだ走っていない
    なら実行する
  - `pytest` が一度合格した後の後段（`uv build` / `twine check` / 配布物テスト等）で
    失敗した場合も、対象外の変更が無い限り `pytest` を再実行する必要はない

## フロントエンド品質（テーマ開発）

テーマの HTML/CSS を扱う際は、以下のスキル／ツールを組み合わせて品質を担保する。

- デザイン設計: `frontend-design` スキル（example-skills 内）— ビジュアル設計の指針。テーマの見た目を新規作成／改修する際は設計意図を先に決める
- 実ブラウザ検証: `webapp-testing` スキル（example-skills 内）＋ Python Playwright — 生成サイトを実ブラウザでレンダリングしてレイアウト・動作を確認する
- 品質監査: `web-quality-skills` プラグイン — Lighthouse / Core Web Vitals / WCAG / SEO を監査する

環境整備:

- テーマ検証に必要なプラグイン（`example-skills` / `web-quality-skills` / `ripgrep`）と Playwright chromium は Dev Container で導入済み。エージェントは再インストールしない。手順の実体は `.devcontainer/install_beforehand.bash`、Dev Container を使わない場合の手動手順は `.devcontainer/README.md` を参照する
- ローカルで生成サイトを配信して検証する際は、dev 依存の `sphinx-autobuild` を使って確認する。
  テーマ検証の配信対象は `tests/acceptance/project`（`html_theme = "maatlog-default"` 有効）であり、例えば `uv run sphinx-autobuild tests/acceptance/project tests/acceptance/project/_build/html` で配信する。
  `docs/Makefile` の `serve` はリファレンスドキュメント（`html_theme = "alabaster"`）用であり、MaatLog テーマの検証には使わない

## 環境

- Windows11 上の WSL2(Gentoo Linux) で Docker を起動し、Dev Containers(Ubuntu 26.04 LTS) のコンテナ内で動かしている

## 使用ツール

<!-- context7 -->
Use the `ctx7` CLI to fetch current documentation whenever the user asks about a library, framework, SDK, API, CLI tool, or cloud service -- even well-known ones like React, Next.js, Prisma, Express, Tailwind, Django, or Spring Boot. This includes API syntax, configuration, version migration, library-specific debugging, setup instructions, and CLI tool usage. Use even when you think you know the answer -- your training data may not reflect recent changes. Prefer this over web search for library docs.

Do not use for: refactoring, writing scripts from scratch, debugging business logic, code review, or general programming concepts.

## Steps

1. Resolve library: `npx ctx7@latest library <name> "<user's question>"` — use the official library name with proper punctuation (e.g., "Next.js" not "nextjs", "Customer.io" not "customerio", "Three.js" not "threejs")
2. Pick the best match (ID format: `/org/project`) by: exact name match, description relevance, code snippet count, source reputation (High/Medium preferred), and benchmark score (higher is better). If results don't look right, try alternate names or queries (e.g., "next.js" not "nextjs", or rephrase the question)
3. Fetch docs: `npx ctx7@latest docs <libraryId> "<user's question>"`
4. Answer using the fetched documentation

You MUST call `library` first to get a valid ID unless the user provides one directly in `/org/project` format. Use the user's full question as the query -- specific and detailed queries return better results than vague single words. Do not run more than 3 commands per question. Do not include sensitive information (API keys, passwords, credentials) in queries.

For version-specific docs, use `/org/project/version` from the `library` output (e.g., `/vercel/next.js/v14.3.0`).

If a command fails with a quota error, inform the user and suggest `npx ctx7@latest login` or setting `CONTEXT7_API_KEY` env var for higher limits. Do not silently fall back to training data.
<!-- context7 -->
