# resonite-acceptance-world（usaturn/reso-world-kisarazu-megastage）の規則

- リポジトリ: [usaturn/reso-world-kisarazu-megastage](https://github.com/usaturn/reso-world-kisarazu-megastage)。種類: `world`、公開範囲: `public`、登録名: `resonite-acceptance-world`。登録名はリポジトリ名の変更前の名前を残している（`.claude/worktrees/studio-resonite-acceptance-world` のパスを保つため）。パスは変わらないが、改名前に用意した clone と studio worktree の origin と印は旧名のまま残るので、下の「改名に伴う移行（一度だけ）」で新しい名前に合わせる。
- `auto_prepare = false`。必要ならワークスペースの main worktree で `uv run --project tools/devenv --locked python -m tools.workspace prepare resonite-acceptance-world` を実行して clone する。`projects/resonite-acceptance-world` は編集しない。Issue・PR の対象は `--repo usaturn/reso-world-kisarazu-megastage` で明示する。非公開リポジトリの fetch・push に HTTPS を使う場合は `gh auth setup-git` で credential helper を設定する。

## 準備と作業場所

制作と制作資産・state を扱う作業は、このリポジトリ専用の常設 studio worktree `.claude/worktrees/studio-resonite-acceptance-world` で行う。未作成ならワークスペースの root で次を実行する。すでにある場合は作り直さない。改名前に作った studio は、下の「改名に伴う移行（一度だけ）」を済ませてから使う。

```bash
uv run --project tools/devenv --locked python .agents/scripts/studio_worktree.py create resonite-acceptance-world --branch studio/<作業名>
```

制作の詳細とファイル配置は、生成リポジトリの `docs/production.md` と `docs/studio.md` を参照する。初回の所有キーだけ `studio_worktree.py bind-state --initial` で結び付ける。対象のセッションと親を確かめ、diff・apply は studio に対して `studio_worktree.py run` でだけ行う。同梱スキルが示す直接の diff・apply は実行しない。既存の state を手で変更・複製せず、復旧方法とロックの扱いはワークスペースの `AGENTS.md` に従う。

同梱スキルは `.agents/projects/resoloop.md` の「同梱スキル」の手順で、選んだ CLI と同じ版をワークスペースから読み込む。Spec・Plan はワークスペースの `docs_draft/superpowers/` に置き、作品のリポジトリでは追跡しない。

資産・state を使わない文書・設定の変更だけなら、登録先 clone の最新の `origin/main` から別の feature worktree を作る。編集・検証・commit の前に、対象 worktree の root で `repository-ownership` の `assert_working_root resonite-acceptance-world` を実行する。

## 改名に伴う移行（一度だけ）

GitHub のリポジトリ名を `usaturn/resonite-acceptance-world` から `usaturn/reso-world-kisarazu-megastage` に変えたので、改名前に用意した `projects/resonite-acceptance-world` の clone と、常設の studio worktree が残る環境では、次の 3 つが旧名のまま残る。

- clone の origin（studio worktree も同じ設定を使う）
- studio worktree のロックの理由（`agent-studio: <owner/repo>`）
- studio worktree の git dir の `agent-studio.json` の `repository`

この状態では、route check（`python -m tools.workspace which`）は登録されていないとして止まり、`prepare resonite-acceptance-world` は既存の clone を skipped にし、`studio_worktree.py` の `check`・`bind-state`・`run` は止まる。移行が済むまで、このプロジェクトの作業を始めない。

移行は利用者が行う。エージェントは代わりに行わない。印が旧名のまま `check`・`run` が止まったら、印を書き換えず、この移行が要ることを利用者に報告する（`AGENTS.md` の studio worktree の規則）。

この変更のマージ後、ワークスペースの main worktree を `origin/main` に更新してから、main worktree の root で次を実行する。旧名と新名が GitHub の同じリポジトリ（同じ ID）であることを確かめ、3 つのうち旧名の値だけを新名にする。ロックは、理由が旧名のときと、ロックが無く記録がまだ旧名のとき（ロックを外した直後に止まった状態）に、新名の理由で付け直す。state・台帳・`.resoloop/agent-studio-owner.json`・記録の `id`・パスは変えない。もう一度実行しても、新名になった値は変えない。

```bash
(
  set -eu
  OLD=usaturn/resonite-acceptance-world
  NEW=usaturn/reso-world-kisarazu-megastage
  CLONE="$PWD/projects/resonite-acceptance-world"
  STUDIO="$PWD/.claude/worktrees/studio-resonite-acceptance-world"
  STUDIO_GIT="$(git -C "$STUDIO" rev-parse --path-format=absolute --git-dir)"
  OLD_ID="$(gh repo view "$OLD" --json id -q .id)"
  NEW_ID="$(gh repo view "$NEW" --json id -q .id)"
  test -n "$OLD_ID"
  test "$OLD_ID" = "$NEW_ID"
  if [ "$(git -C "$CLONE" config --get remote.origin.url)" = "https://github.com/$OLD.git" ]; then
    git -C "$CLONE" remote set-url origin "https://github.com/$NEW.git"
  fi
  LOCK_REASON=""
  if [ -e "$STUDIO_GIT/locked" ]; then
    LOCK_REASON="$(cat "$STUDIO_GIT/locked")"
  fi
  if [ "$LOCK_REASON" = "agent-studio: $OLD" ] \
    || { [ ! -e "$STUDIO_GIT/locked" ] && jq -e --arg old "$OLD" '.repository == $old' "$STUDIO_GIT/agent-studio.json" >/dev/null; }; then
    if [ -e "$STUDIO_GIT/locked" ]; then
      git -C "$CLONE" worktree unlock "$STUDIO"
    fi
    git -C "$CLONE" worktree lock --reason "agent-studio: $NEW" "$STUDIO"
  fi
  if jq -e --arg old "$OLD" '.repository == $old' "$STUDIO_GIT/agent-studio.json" >/dev/null; then
    RECORD_TMP="$(mktemp "$STUDIO_GIT/.agent-studio.XXXXXX")"
    jq --arg new "$NEW" '.repository = $new' "$STUDIO_GIT/agent-studio.json" > "$RECORD_TMP"
    mv -- "$RECORD_TMP" "$STUDIO_GIT/agent-studio.json"
  fi
)
```

続けて、同じ root で確かめる。

```bash
uv run --project tools/devenv --locked python -m tools.workspace prepare resonite-acceptance-world
uv run --project tools/devenv --locked python .agents/scripts/studio_worktree.py check --path .claude/worktrees/studio-resonite-acceptance-world --apply-file content/main.json
```

- `prepare` の結果が `present` であること。
- `check` の `reasons` に、origin のリポジトリが登録されていない、ロックが無い、ロックの理由が一致しない、記録のリポジトリが登録先と一致しない、のどれも無いこと。ほかの理由（台帳に記録した state が無い など）は、`AGENTS.md` の studio worktree の復旧手順に従う。
- ブロックが途中で止まったら、原因を直してから同じブロックをもう一度実行する（済んだ項目は変えない。ロックを外した直後に止まってロックが無いままでも、記録がまだ旧名なら新名のロックを付け直す）。旧名と新名の ID が一致しないとき（ブロックは何も変えずに止まる）、または旧名でも新名でもない値が残るとき（ブロックはその値を変えず、`check` の理由に残る）は、その値を書き換えず、残った値と出所を確かめてから対応を決める。

## 検証・公開

- 作業 worktree の root で `./scripts/verify.sh </dev/null` を実行する。既定のオフライン検証は実機の操作や保存後の再利用を保証しない。
- GitHub Actions は無効で `ci_required = false`。ローカルで検証する。`release = false`。`true` の場合だけ `version-export` の対象。
- push 前の秘密検査は `repository-ownership` に従う。取り込み先に `.gitleaks.toml` があれば `scan_before_push resonite-acceptance-world` に対象の remote・branch を渡す。無ければ `scan_base_sha` で取り込み先を取得し、検証済みの HEAD までを `scan_commit_range` の既定の設定で検査する。検査で拒否された場合は push しない。

## Issue の対象領域（area: ラベル）

| ラベル | 色 | 説明 |
| --- | --- | --- |
| `area: code` | `1d76db` | 制作ソース・設定 |
| `area: docs` | `1d76db` | README などの文書 |
| `area: test-ci` | `1d76db` | テスト・検証 |
