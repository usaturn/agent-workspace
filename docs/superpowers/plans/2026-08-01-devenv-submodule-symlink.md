# maatlog devenv サブモジュール＋相対シンボリックリンク Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 親 `maatlog` の開発環境 names を私有リポジトリ `usaturn/maatlog-devenv` に移し、path `devenv` のサブモジュールと相対シンボリックリンクで運用できるようにする。

**Architecture:** 契約 C1–C10 / R1–R4（仕様 `docs/superpowers/specs/2026-08-01-devenv-submodule-symlink-design.md` および参考 `devenv/devenv-submodule-symlink.md`）。私有側に実体と `setup.sh` を置き、親は `.gitmodules` + gitlink のみをコミットする。親ルート names は `setup.sh` が張る相対リンク（親にコミットしない）。

**Tech Stack:** Git submodule, bash (`setup.sh`), GitHub private repo (`gh`), 相対シンボリックリンク。

## Global Constraints

- サブモジュール path / 名はともに **`devenv`**（C1）。
- names 固定: `.agents` `.claude` `.codex` `.devcontainer` `.mcp.json` `CLAUDE.md`（C2）。
- リンク先は相対文字列 **`devenv/${name}`** のみ（C3）。
- 親 `.gitignore` の names は **末尾スラッシュ無し**。`devenv` は ignore しない（C4, C5）。
- リンク生成は **`devenv/setup.sh` のみ**。非リンク実体衝突は **exit 1**（C6）。
- 親にコミットするのは **`.gitmodules` と gitlink**（および `.gitignore` / README 案内）。**リンクはコミットしない**（C7）。
- `.gitmodules` に **`ignore = all`** と **`branch = main`**（C8, R1）。
- 私有 URL: `https://github.com/usaturn/maatlog-devenv.git`（private・新規作成）。
- 親は将来 public。公開 CI 改修は本スコープ外（私有 submodule を必須にしない）。
- 作業ルートは親リポジトリ `/workspaces/maatlog`（または同等の親 clone）。ホスト上で submodule 取得と `setup.sh` を Dev Container より先に完了する（C10）。
- 破壊的上書き禁止: `setup.sh` は親の非リンク実体を消さない。names 実体の削除は「私有へコピー済み」を確認してから行う。
- GitHub private リポジトリ作成・push は外部状態変更。未作成なら Task 2 で作成する。既にあれば再利用し二重作成しない。

---

## File Map

### 私有リポジトリ `maatlog-devenv`（マウント後 path `devenv/`）

| パス | 役割 |
|------|------|
| `setup.sh` | names への相対リンク生成（契約実装） |
| `.agents/` `.claude/` `.codex/` `.devcontainer/` `.mcp.json` `CLAUDE.md` | names 実体 |
| `.codex/.gitkeep` | 空ディレクトリを Git で保持するためのプレースホルダ |
| `docs/devenv-submodule-symlink.md` | 契約正本（Why/What）。maatlog 向けに更新 |
| `.devcontainer/README.md` | 操作正本（How） |
| `.gitignore` | `__pycache__/` 等を私有履歴から除外 |

### 親 `maatlog`

| パス | 役割 |
|------|------|
| `.gitmodules` | submodule 定義（新規） |
| `devenv` | gitlink（mode 160000） |
| `.gitignore` | names をスラッシュ無し ignore + `.codex` |
| `README.rst` / `README.ja.rst` | 開発者向け一行〜短節案内 |
| 親ルート names | **シンボリックリンクのみ・非コミット** |

### 参照（編集しないが読む）

- `docs/superpowers/specs/2026-08-01-devenv-submodule-symlink-design.md`
- 移行前 `devenv/devenv-submodule-symlink.md`（退避して私有 `docs/` へ）

---

### Task 1: 事前確認と仕様書退避

**Files:**
- Read: 親 worktree の names 実体
- Move: `devenv/devenv-submodule-symlink.md` → `/tmp/maatlog-devenv-spec.md`
- Remove: 空になった親の `devenv/`（サブモジュール path 確保）

**Interfaces:**
- Produces: `/tmp/maatlog-devenv-spec.md`（契約正本の元テキスト）
- Produces: 親に `devenv/` が存在しない状態
- Consumes: なし

- [ ] **Step 1: 作業ディレクトリと前提を確認する**

```bash
cd /workspaces/maatlog
pwd
test -f docs/superpowers/specs/2026-08-01-devenv-submodule-symlink-design.md
test -d .agents && test -d .claude && test -d .devcontainer
test -f .mcp.json && test -f CLAUDE.md
# .codex は空でもディレクトリであること
test -d .codex || mkdir -p .codex
# サブモジュール未導入
test ! -f .gitmodules
git status -sb
```

Expected: 設計仕様が存在し、names 実体があり、`.gitmodules` が無い。

- [ ] **Step 2: 契約正本を退避し、親の `devenv/` を空ける**

```bash
cd /workspaces/maatlog
test -f devenv/devenv-submodule-symlink.md
cp -a devenv/devenv-submodule-symlink.md /tmp/maatlog-devenv-spec.md
rm -f devenv/devenv-submodule-symlink.md
rmdir devenv 2>/dev/null || rm -rf devenv
test ! -e devenv
test -f /tmp/maatlog-devenv-spec.md
```

Expected: `devenv/` が消え、`/tmp/maatlog-devenv-spec.md` がある。

- [ ] **Step 3: 親コミットは不要（この Task はローカル退避のみ）**

変更は untracked の移動のみ。親 Git にコミットしない。

---

### Task 2: 私有リポジトリ `maatlog-devenv` の作成と初回コンテンツ

**Files:**
- Create (private repo): `setup.sh`
- Create (private repo): `.gitignore`
- Create (private repo): `.codex/.gitkeep`
- Create (private repo): `docs/devenv-submodule-symlink.md`
- Create (private repo): `.devcontainer/README.md`（既存 `.devcontainer/` に追加）
- Copy into private repo: names 実体一式

**Interfaces:**
- Produces: `https://github.com/usaturn/maatlog-devenv.git` の `main` tip（names + setup.sh + docs）
- Produces: 後続 Task が `git submodule add` できる remote
- Consumes: 親 worktree の names 実体、`/tmp/maatlog-devenv-spec.md`

- [ ] **Step 1: 私有リポジトリの有無を確認し、無ければ作成する**

```bash
if gh repo view usaturn/maatlog-devenv >/dev/null 2>&1; then
  echo "exists: usaturn/maatlog-devenv"
  gh repo view usaturn/maatlog-devenv --json name,isPrivate,url
else
  gh repo create usaturn/maatlog-devenv --private --description "Private devenv for maatlog" --confirm
fi
```

Expected: リポジトリが private で存在する。`--confirm` が古い `gh` で失敗する場合は `--confirm` を外して再実行する。

- [ ] **Step 2: ステージングディレクトリを用意し names をコピーする**

親の実体はまだ残す（失敗時のロールバック用）。`__pycache__` は除外する。

```bash
STAGING=/tmp/maatlog-devenv-staging
rm -rf "$STAGING"
mkdir -p "$STAGING"
cd /workspaces/maatlog

rsync -a --exclude '__pycache__' --exclude '*.pyc' \
  .agents .claude .codex .devcontainer .mcp.json CLAUDE.md \
  "$STAGING/"

# 空の .codex を Git で保持
mkdir -p "$STAGING/.codex"
touch "$STAGING/.codex/.gitkeep"

# 私有側 .gitignore
cat > "$STAGING/.gitignore" <<'EOF'
__pycache__/
*.py[cod]
.pytest_cache/
.ruff_cache/
*.egg-info/
.DS_Store
EOF

ls -la "$STAGING"
```

Expected: names が `$STAGING` 直下にある。

- [ ] **Step 3: `setup.sh` を書く（`.codex` を names に含める）**

```bash
STAGING=/tmp/maatlog-devenv-staging
cat > "$STAGING/setup.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

# devenv サブモジュール内の実体を、リポジトリルートの定位置へ相対シンボリックリンクする。
# 冪等: 既に正しいリンクなら何もしない。定位置に実体が残っている場合は中断して手動退避を促す。

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"   # .../devenv
root="$(cd "${here}/.." && pwd)"                        # リポジトリルート

names=(.agents .claude .codex .devcontainer .mcp.json CLAUDE.md)

for name in "${names[@]}"; do
    target="devenv/${name}"      # ルートから見た相対リンク先
    link="${root}/${name}"

    if [ ! -e "${here}/${name}" ]; then
        echo "warning: ${target} が存在しません。スキップします。" >&2
        continue
    fi

    if [ -L "${link}" ]; then
        if [ "$(readlink "${link}")" = "${target}" ]; then
            continue                     # 既に正しいリンク
        fi
        rm "${link}"                     # 誤ったリンクは張り直す
    elif [ -e "${link}" ]; then
        echo "error: ${link} が実体として存在します。手動で退避してから再実行してください。" >&2
        exit 1
    fi

    ln -s "${target}" "${link}"
    echo "linked: ${name} -> ${target}"
done

echo "setup.sh 完了"
EOF
chmod +x "$STAGING/setup.sh"
```

- [ ] **Step 4: 契約正本を maatlog 向けに配置する**

```bash
STAGING=/tmp/maatlog-devenv-staging
mkdir -p "$STAGING/docs"
cp /tmp/maatlog-devenv-spec.md "$STAGING/docs/devenv-submodule-symlink.md"
```

ファイル先頭〜参考実装表と names 記載を **maatlog 用に編集**する。最低限、次を満たすこと:

1. 親リポジトリ表記: `maatlog` / 将来 public
2. 私有: `https://github.com/usaturn/maatlog-devenv`
3. names 配列の説明に **`.codex` を含める**
4. 参考実装の `sphinx-riddle-whisper` 専用 URL が「本リポジトリの契約」として誤記されない（参考列と本リポジトリ列を区別）

編集例（該当箇所を置換）:

```bash
# 必要に応じて sed またはエディタで docs/devenv-submodule-symlink.md を更新
# 少なくとも names 行を確認:
grep -n 'names=\|names\|.codex\|maatlog-devenv' "$STAGING/docs/devenv-submodule-symlink.md" | head -40
```

契約正本の「参考実装」節は sphinx-riddle-whisper のまま残してよいが、**本リポジトリ（maatlog）の names / URL を明示する節**を追加する:

```markdown
## 本リポジトリ（maatlog）への適用

| 役割 | 値 |
|------|-----|
| 親（将来 public） | maatlog |
| 私有リポジトリ | https://github.com/usaturn/maatlog-devenv |
| path / サブモジュール名 | devenv |
| names | `.agents` `.claude` `.codex` `.devcontainer` `.mcp.json` `CLAUDE.md` |
```

- [ ] **Step 5: 操作 README を `.devcontainer/README.md` に書く**

```bash
STAGING=/tmp/maatlog-devenv-staging
cat > "$STAGING/.devcontainer/README.md" <<'EOF'
# 開発環境（devenv サブモジュール）

このリポジトリの開発環境ファイルは、OSS 本体（`maatlog`）とは別の
プライベートリポジトリ [maatlog-devenv](https://github.com/usaturn/maatlog-devenv)
で管理している。公開リポジトリの `devenv/` に **git サブモジュール**としてマウントし、
ルート直下の定位置（`.agents` `.claude` `.codex` `.devcontainer` `.mcp.json` `CLAUDE.md`）は
`devenv/` 内の実体への**相対シンボリックリンク**にしている。

## 管理対象（names）

- `.agents/`
- `.claude/`
- `.codex/`
- `.devcontainer/`（このファイルを含む）
- `.mcp.json`
- `CLAUDE.md`

これらは親リポジトリの `.gitignore` でシンボリックリンクごと無視されるため、
親に実体は入らない。親にコミットされるのは `.gitmodules` と gitlink `devenv` のみ。

## 操作方法

```bash
git -C devenv status
git -C devenv add <path>
git -C devenv commit -m "update dev environment"
git -C devenv push
```

親で gitlink を進める（バンプ）は任意。復元の主経路は次節の `main` pull。

## 別マシン・コンテナ再作成時の復元手順

```bash
git clone --recurse-submodules <親リポジトリ URL>
cd <親リポジトリ>
git -C devenv checkout main && git -C devenv pull
./devenv/setup.sh
# その後 Dev Container を起動
```

サブモジュール取得にはプライベートリポジトリの認証が必要（gh CLI または
git credential helper）。**ホスト上で** submodule 取得と `setup.sh` を済ませてから
Dev Container を起動する（ルートの `.devcontainer` は setup 後に揃う）。

`setup.sh` は冪等なので再実行しても安全。定位置に非リンクの実体がある場合は
上書きせず失敗する。手動退避後に再実行する。
EOF
```

- [ ] **Step 6: 私有リポジトリを init・commit・push する**

```bash
STAGING=/tmp/maatlog-devenv-staging
cd "$STAGING"
git init -b main
git add -A
# __pycache__ が混入していないこと
git status
! git ls-files | grep -E '__pycache__|\.pyc$' || { echo "FAIL: cache in index"; exit 1; }
git commit -m "$(cat <<'EOF'
chore: initial maatlog devenv contents

Move agent, Claude, Codex placeholder, Dev Container, MCP, and CLAUDE.md
settings into a private devenv repository with setup.sh for relative symlinks.
EOF
)"
git remote add origin https://github.com/usaturn/maatlog-devenv.git
git push -u origin main
```

Expected: `main` が remote に存在し、`setup.sh` と names が tip にある。

- [ ] **Step 7: remote 内容を確認する**

```bash
gh api repos/usaturn/maatlog-devenv/contents/setup.sh --jq .name
gh api repos/usaturn/maatlog-devenv/git/trees/main?recursive=1 --jq '.tree[].path' | head -40
```

Expected: `setup.sh` と `.agents` 配下などが出る。`.codex/.gitkeep` がある。

---

### Task 3: 親へサブモジュール追加とリンク置換

**Files:**
- Create (parent): `.gitmodules`
- Create (parent): gitlink `devenv`
- Delete (parent worktree only): ルート names の実体ディレクトリ/ファイル
- Create (parent worktree only, untracked): names の相対シンボリックリンク

**Interfaces:**
- Consumes: `https://github.com/usaturn/maatlog-devenv.git` の `main`
- Produces: 親 worktree で `./devenv/setup.sh` が成功し、各 name が `devenv/<name>` を指す
- Produces: `.gitmodules` に `ignore = all`

- [ ] **Step 1: 親にサブモジュールを追加する**

```bash
cd /workspaces/maatlog
test ! -e devenv
git submodule add -b main https://github.com/usaturn/maatlog-devenv.git devenv
```

Expected: `devenv/` が checkout され、`.gitmodules` が生成される。

- [ ] **Step 2: `.gitmodules` に `ignore = all` を設定する**

```bash
cd /workspaces/maatlog
git config -f .gitmodules submodule.devenv.ignore all
git config -f .gitmodules submodule.devenv.branch main
cat .gitmodules
```

Expected 内容（空白は tab でも可）:

```ini
[submodule "devenv"]
	path = devenv
	url = https://github.com/usaturn/maatlog-devenv.git
	branch = main
	ignore = all
```

`git add .gitmodules` で ignore 変更をインデックスに載せる。

- [ ] **Step 3: 親ルートの names 実体を削除する（私有コピー済みを前提）**

```bash
cd /workspaces/maatlog
# 私有側に実体があることを確認してから削除
for name in .agents .claude .codex .devcontainer .mcp.json CLAUDE.md; do
  test -e "devenv/${name}" || { echo "missing devenv/${name}"; exit 1; }
done

rm -rf .agents .claude .codex .devcontainer
rm -f .mcp.json CLAUDE.md

# 実体が残っていないこと
for name in .agents .claude .codex .devcontainer .mcp.json CLAUDE.md; do
  if [ -e "$name" ] || [ -L "$name" ]; then
    echo "still present: $name"; exit 1
  fi
done
```

- [ ] **Step 4: `setup.sh` を実行して相対リンクを張る**

```bash
cd /workspaces/maatlog
./devenv/setup.sh
```

Expected: 各 name について `linked: ...` が出るか、既に正しい場合は silent skip 後に `setup.sh 完了`。

- [ ] **Step 5: readlink で契約を検証する**

```bash
cd /workspaces/maatlog
for name in .agents .claude .codex .devcontainer .mcp.json CLAUDE.md; do
  echo -n "$name -> "
  readlink "$name"
  test "$(readlink "$name")" = "devenv/${name}"
done
```

Expected: すべて `devenv/<name>`。

- [ ] **Step 6: 親コミットはまだしない**（Task 4 で `.gitignore` / README とまとめて可。サブモジュール add 時点で index に載っている場合はそのまま）

```bash
cd /workspaces/maatlog
git status
# devenv gitlink と .gitmodules が staged または unstaged で見えること
# names のシンボリックリンクが untracked として出ても、後で ignore される
```

---

### Task 4: 親 `.gitignore` と README 案内

**Files:**
- Modify: `.gitignore`（Development 節）
- Modify: `README.rst`
- Modify: `README.ja.rst`

**Interfaces:**
- Produces: names が末尾スラッシュ無しで ignore され、`.codex` が ignore される
- Produces: 親 README に submodule + `setup.sh` の短案内
- Consumes: Task 3 のリンク済み worktree

- [ ] **Step 1: `.gitignore` の Development 節を C4 準拠に書き換える**

親 `.gitignore` の該当箇所（現行）:

```gitignore
# Development
docs/reviews/
docs_draft/
.agents/
.claude/
.devcontainer/
.superpowers/
.mcp.json
CLAUDE.md
```

次に置換する:

```gitignore
# Development
docs/reviews/
docs_draft/
# devenv names — no trailing slash (symlinks; C4). Do not ignore devenv itself (C5).
.agents
.claude
.codex
.devcontainer
.superpowers/
.mcp.json
CLAUDE.md
```

```bash
cd /workspaces/maatlog
# 編集後:
git check-ignore -v .agents .claude .codex .devcontainer .mcp.json CLAUDE.md
# devenv は ignore されない
git check-ignore -v devenv && { echo "FAIL: devenv is ignored"; exit 1; } || echo "ok: devenv not ignored"
```

Expected: names はすべて ignore。`devenv` は ignore されない。

- [ ] **Step 2: `README.rst` に短い開発環境節を追加する**

`License and status` 節の直前（または `Documentation` の後）に次を挿入する:

```rst
Development environment (maintainers)
-------------------------------------

Maintainer tooling (Dev Container, agent skills, MCP config) lives in a
**private** Git submodule ``devenv`` (`maatlog-devenv`). After cloning with
``--recurse-submodules`` and authenticating to the private repo, run
``./devenv/setup.sh`` on the host before opening the Dev Container. Details
are in ``devenv/.devcontainer/README.md`` (available after submodule checkout).
```

- [ ] **Step 3: `README.ja.rst` に対応する短節を追加する**

```rst
開発環境（メンテナ向け）
------------------------

メンテナ用ツール（Dev Container、エージェント skills、MCP 設定）は
**私有** Git サブモジュール ``devenv``（`maatlog-devenv`）で管理する。
``--recurse-submodules`` で clone し私有リポジトリへ認証したうえで、
ホストで ``./devenv/setup.sh`` を実行してから Dev Container を開く。
詳細はサブモジュール取得後の ``devenv/.devcontainer/README.md`` を参照する。
```

- [ ] **Step 4: 親に許可されたパスだけをコミットする**

```bash
cd /workspaces/maatlog
# リンクがステージされていないこと
git status --ignored --short | head -50
git add .gitmodules devenv .gitignore README.rst README.ja.rst
# names が index に入っていないこと
! git diff --cached --name-only | grep -E '^\.agents|^\.claude|^\.codex|^\.devcontainer|^\.mcp\.json|^CLAUDE\.md$' \
  || { echo "FAIL: names staged"; exit 1; }
git diff --cached --stat
git commit -m "$(cat <<'EOF'
chore: mount private devenv submodule with ignored root links

Add maatlog-devenv as path devenv (ignore=all), fix gitignore for symlink
names including .codex, and document host-side setup.sh for maintainers.
EOF
)"
```

Expected: コミットに `.gitmodules`、gitlink `devenv`、`.gitignore`、README のみ。シンボリックリンクは含まれない。

---

### Task 5: 受け入れ検証

**Files:**
- なし（検証のみ）

**Interfaces:**
- Consumes: Task 1–4 完了後の親 worktree
- Produces: 仕様の受け入れ条件を満たす証拠（コマンド出力）

- [ ] **Step 1: リンクと冪等性**

```bash
cd /workspaces/maatlog
for name in .agents .claude .codex .devcontainer .mcp.json CLAUDE.md; do
  test -L "$name"
  test "$(readlink "$name")" = "devenv/${name}"
done
./devenv/setup.sh
echo "idempotent exit=$?"
```

Expected: すべてリンク。再実行 exit 0。

- [ ] **Step 2: 実体衝突で exit 1**

```bash
cd /workspaces/maatlog
# .codex を一時的に実体に差し替え
rm .codex
mkdir .codex
echo conflict > .codex/x
set +e
./devenv/setup.sh
code=$?
set -e
echo "exit=$code"
test "$code" -eq 1
# 復元
rm -rf .codex
./devenv/setup.sh
test "$(readlink .codex)" = "devenv/.codex"
```

Expected: 衝突時 exit 1。復元後リンク復旧。

- [ ] **Step 3: `ignore = all` で親 status が汚れない**

```bash
cd /workspaces/maatlog
echo dirty-test >> devenv/CLAUDE.md
git status -sb
# 親 status に devenv 内変更が「modified content」等で出ないこと（ignore=all）
git -C devenv status -sb
# 検証後に dirty を捨てる
git -C devenv checkout -- CLAUDE.md
```

Expected: 親の `git status -sb` は clean（または本検証と無関係な変更のみ）。サブモジュール内は dirty が見える。

- [ ] **Step 4: 親ツリーに names が無い**

```bash
cd /workspaces/maatlog
git ls-tree -r HEAD --name-only | grep -E '^\.agents|^\.claude|^\.codex|^\.devcontainer|^\.mcp\.json|^CLAUDE\.md$' \
  && { echo "FAIL: names in tree"; exit 1; } || echo "ok: names not in parent tree"
git ls-tree HEAD devenv
# mode 160000 の gitlink であること
git ls-tree HEAD devenv | grep '^160000'
```

Expected: names なし。`devenv` は `160000`。

- [ ] **Step 5: 受け入れ条件チェックリスト**

仕様の受け入れ条件をすべて満たすこと:

1. 私有 `usaturn/maatlog-devenv` に names と `setup.sh` がある  
2. 親に `.gitmodules`（path=`devenv`, `branch=main`, `ignore=all`）と gitlink がある  
3. 親ルート names が相対リンク `devenv/<name>` で、親履歴にコミットされていない  
4. 親 `.gitignore` が C4/C5 を満たす  
5. readlink / 冪等 / 衝突 exit 1 が通る  
6. 契約正本 `devenv/docs/devenv-submodule-symlink.md` と `devenv/.devcontainer/README.md` がある  

```bash
cd /workspaces/maatlog
test -f devenv/setup.sh && test -x devenv/setup.sh
test -f devenv/docs/devenv-submodule-symlink.md
test -f devenv/.devcontainer/README.md
grep -q 'ignore = all' .gitmodules
grep -q 'branch = main' .gitmodules
```

---

## Spec coverage (self-review)

| 仕様要件 | Task |
|----------|------|
| 私有 repo 新規 `maatlog-devenv` | Task 2 |
| path/name `devenv`, branch main, ignore=all | Task 3 |
| names + `.codex` | Task 2, 3, 4 |
| `setup.sh` 契約（相対・冪等・衝突 exit 1） | Task 2 Step 3, Task 5 |
| 親は gitlink + .gitmodules のみ（リンク非コミット） | Task 4 Step 4, Task 5 Step 4 |
| `.gitignore` C4/C5 + `.codex` | Task 4 |
| 契約正本・操作 README | Task 2 |
| 親 README 一行〜短節 | Task 4 |
| 移行: 退避 → 私有 → submodule → リンク | Task 1–3 |
| 検証受け入れ条件 | Task 5 |
| CI 改修 | スコープ外（意図的に Task なし） |
| `__pycache__` 非コミット | Task 2 rsync exclude + private .gitignore |
| `.codex` 空ディレクトリの Git 保持 | Task 2 `.gitkeep` |

## Placeholder scan

- TBD/TODO なし
- `setup.sh` 全文を掲載済み
- README / gitignore の具体差分を掲載済み

## Execution notes for agents

- Task 2 の `gh repo create` と `git push` は **ユーザー確認済みの実行フェーズ**で行う（共有外部状態）。
- 親に remote が無くても submodule add とローカル commit は可能。親の push は別作業。
- 移行中に Dev Container やエージェントが names パスを開いている場合は、実体削除前に保存・再起動が必要になることがある。
- ロールバック: 親の names 実体は Task 3 Step 3 まで残る。削除後は `devenv/` 内または `/tmp/maatlog-devenv-staging` から復元可能。
