# maatlog 開発環境の Git サブモジュール＋相対シンボリックリンク — 設計

## 目的

親リポジトリ `maatlog`（将来 public）から、エージェント設定・Dev Container・MCP 設定などの開発環境一式を **私有 Git サブモジュール** に切り出し、親ルートの定位置からは **相対シンボリックリンク** で参照できるようにする。

正本の契約・設計思想は `devenv/devenv-submodule-symlink.md`（移行後は私有側 `docs/devenv-submodule-symlink.md`）に従う。本ドキュメントは **maatlog への導入固有の決定と移行範囲** を固定する。

## 決定事項（合意済み）

| 項目 | 決定 |
|------|------|
| 方式 | 案 A: 横展開契約 C1–C10 / R1–R4 をそのまま採用 |
| 親 | `maatlog`。将来 **public** |
| 私有リポジトリ | 新規作成 `https://github.com/usaturn/maatlog-devenv.git`（**private**） |
| サブモジュール path / 名 | ともに `devenv`（C1） |
| 追跡ブランチ | `main`（R1） |
| 親にコミットするもの | `.gitmodules` と gitlink のみ（C7）。リンクはコミットしない |
| 公開 CI と私有 submodule | 私有 submodule を **必須にしない**（方針メモのみ。CI 改修は本スコープ外） |

## names（固定リスト・C2）

親ルートに出す定位置（相対リンク）:

```text
.agents
.claude
.codex
.devcontainer
.mcp.json
CLAUDE.md
```

参考実装より **`.codex` を追加**する（現状は空ディレクトリでも契約に含め、将来の Codex 設定用定位置を確保する）。

names の増減は契約改訂とし、少なくとも次を同時更新する:

- 私有側の実体
- `setup.sh` の `names` 配列
- 親 `.gitignore`
- 契約正本および運用 README

## アーキテクチャ

```text
[親: maatlog（将来 public）]
  .gitmodules     → path=devenv, url=https://github.com/usaturn/maatlog-devenv.git,
                    branch=main, ignore=all
  gitlink devenv  → あるコミット SHA（mode 160000）
  （ignore・非コミット）
    .agents       ──相対──▶ devenv/.agents
    .claude       ──相対──▶ devenv/.claude
    .codex        ──相対──▶ devenv/.codex
    .devcontainer ──相対──▶ devenv/.devcontainer
    .mcp.json     ──相対──▶ devenv/.mcp.json
    CLAUDE.md     ──相対──▶ devenv/CLAUDE.md

[私有: maatlog-devenv → マウント点 devenv/]
  setup.sh
  .agents/ .claude/ .codex/ .devcontainer/ .mcp.json CLAUDE.md
  docs/devenv-submodule-symlink.md   … 契約正本（Why/What）
  .devcontainer/README.md            … 操作正本（How）※ names 内
```

```mermaid
flowchart TB
  subgraph parent["親 maatlog"]
    GM[".gitmodules"]
    GL["gitlink: devenv"]
    IG[".gitignore\nnames を無視"]
    L1["定位置 symlink"]
  end
  subgraph sub["私有 maatlog-devenv"]
    SETUP["setup.sh"]
    REAL["names 実体"]
    DOCS["docs/ 等\nリンク対象外可"]
  end
  GM --> GL
  GL --> sub
  SETUP -->|"相対リンク作成"| L1
  L1 --> REAL
  IG -.->|"コミット対象外"| L1
```

## コンポーネント仕様

### `.gitmodules`（親）

```ini
[submodule "devenv"]
	path = devenv
	url = https://github.com/usaturn/maatlog-devenv.git
	branch = main
	ignore = all
```

- `ignore = all` により親の `git status` にサブモジュール内の汚れを出さない（C8）。
- 私有 URL は親が public になると **公開ツリーに露出し得る**（C7・許容済み）。

### `setup.sh`（私有ルート）

契約 C3, C6, C2:

- 配置: `devenv/setup.sh`（実行可能）
- 対象: 上記 names のみ
- リンク先文字列: 常に相対 `devenv/${name}`
- 冪等。正しい状態での再実行は安全
- 分岐:
  1. 私有側に実体が無い → 警告してスキップ（exit 0）
  2. 親に正しい相対リンクがある → 何もしない
  3. 親に誤ったシンボリックリンクがある → 削除して張り直し
  4. 親に **非リンクの実体**がある → **exit 1**（上書きしない）
  5. それ以外 → 相対シンボリックリンクを作成

### 親 `.gitignore`（C4, C5）

現状の問題:

- `.agents/` `.claude/` `.devcontainer/` のように **末尾スラッシュ付き** → シンボリックリンクにマッチしないことがある
- `.codex` が未登録

移行後の Development 関連は次を満たす:

```gitignore
# Development (devenv names — no trailing slash; C4)
.agents
.claude
.codex
.devcontainer
.mcp.json
CLAUDE.md
```

- `devenv` 自体は **ignore しない**（gitlink 追跡のため・C5）
- 既存の `.superpowers/` `docs/reviews/` 等の ignore は本移行の対象外（維持）

### 私有リポジトリの内容境界（R3）

| 含める | 含めない / 注意 |
|--------|-----------------|
| names 実体（ルート直下） | `__pycache__` 等の生成物（初回コミットに入れない） |
| `setup.sh` | 親プロダクトコード（`src/` `tests/` 等） |
| `docs/devenv-submodule-symlink.md` | names 外で親に出すべきもの |
| `.devcontainer/README.md`（How） | |
| `.claude/settings.local.json` | 秘密が増えたら私有側 `.gitignore` で後追い除外可 |

現状の移行元（親 worktree、いずれも親 Git 未追跡）:

- `.agents/`（skills 一式）
- `.claude/`（agents, skills, settings）
- `.codex/`（空）
- `.devcontainer/`（devcontainer.json, shell 設定, install スクリプト等）
- `.mcp.json`
- `CLAUDE.md`

### ドキュメント配置（R4）

| 文書 | 移行後の置き場 | 役割 |
|------|----------------|------|
| 契約正本 | 私有 `docs/devenv-submodule-symlink.md` | Why/What。現行 `devenv/devenv-submodule-symlink.md` を maatlog 向け names（`.codex` 含む）に更新して配置 |
| 操作正本 | 私有 `.devcontainer/README.md` | 日常操作・復元手順 How |
| 本設計 | 親 `docs/superpowers/specs/2026-08-01-devenv-submodule-symlink-design.md` | 導入決定と移行範囲（親履歴に残す） |
| 親 README | `README.rst` / `README.ja.rst` に **一行程度** | 開発者向け: submodule + `./devenv/setup.sh` の案内のみ |

## 移行手順（確定）

実行前提: ホスト（または既に worktree が見える環境）で行う。Dev Container 起動前に setup を完了する（C10）。

1. **退避**  
   既存 untracked の `devenv/devenv-submodule-symlink.md` を一時パスへ退避する（例: `/tmp/maatlog-devenv-spec.md`）。空になった `devenv/` を削除し、サブモジュール path 衝突を避ける。

2. **私有リポジトリ作成**  
   `gh repo create usaturn/maatlog-devenv --private --confirm`（または同等）。空の remote を用意する。

3. **私有初回コンテンツ**  
   一時ディレクトリで Git リポジトリを初期化し、names 実体を **移動またはコピー**してルート直下に配置する。  
   - `setup.sh` を契約どおり実装（実行ビット付き）  
   - `docs/devenv-submodule-symlink.md` を配置（参考実装 URL を maatlog / maatlog-devenv に差し替え、names に `.codex` を反映）  
   - `.devcontainer/README.md` に運用 How を書く  
   - `__pycache__` 等を除外して commit → `main` に push

4. **親へサブモジュール追加**  
   親で `git submodule add -b main https://github.com/usaturn/maatlog-devenv.git devenv`。  
   `.gitmodules` に `ignore = all` を設定する。

5. **親ルートの実体をリンクに置換**  
   names の親ルート実体を削除（既に私有側へ移済みであること）。  
   `./devenv/setup.sh` を実行し、相対リンクを生成する。

6. **親 `.gitignore` 更新**  
   C4 準拠（スラッシュ無し + `.codex`）。`devenv` は ignore しない。

7. **親コミット**  
   ステージするのは `.gitmodules`・gitlink・`.gitignore`（および README 一行案内があればそれ）のみ。  
   **親ルートのシンボリックリンクはコミットしない**。

8. **検証**（受け入れ条件）  
   - 各 name について `readlink` が `devenv/<name>` を返す  
   - `./devenv/setup.sh` の再実行が成功（冪等）  
   - 親ルートにダミー実体ファイルを置いた name で setup が **exit 1**  
   - 親 `git status` がサブモジュール内の未コミット変更で汚れない（`ignore = all`）  
   - 親の tracked ツリーに names の実体・リンクが含まれない

## 運用モデル

### 日常（R2）

```bash
git -C devenv status
git -C devenv add <path>
git -C devenv commit -m "..."
git -C devenv push
```

親で gitlink を進める（バンプ）は **任意**。復元の主経路は main pull（R1）。

### 復元（R1, C6, C9, C10）

```bash
git clone --recurse-submodules <親リポジトリ URL>
cd <親リポジトリ>
git -C devenv checkout main && git -C devenv pull
./devenv/setup.sh
# その後 Dev Container を起動
```

認証は利用者が用意する（C9）。`setup.sh` 未実行のまま Dev Container を先に上げる順序は想定しない。

## エラー処理・注意

| 状況 | 扱い |
|------|------|
| setup 時に親に非リンク実体 | 上書きせず exit 1。手動退避後に再実行 |
| 私有側に name 実体が無い | 警告スキップ（exit 0） |
| 私有 clone 失敗 | 認証不足。gh / credential helper を確認（C9） |
| 親 gitlink と tip の乖離 | 許容。復元は pull、バンプは任意 |
| 公開 CI が submodule を取得しようとする | 本スコープ外。私有必須にしない方針をメモするのみ |

## 非目標

- 公開リポジトリだけで完結する **ゼロ痕跡**
- Windows ネイティブ（非 WSL）の完全サポート表明
- names の自動発見・動的拡張
- 旧オーバーレイ（`.devenv.git` 等）互換
- 公開 CI の改修・green 保証
- `.superpowers` 等、依頼 names 外の私有化

## 受け入れ条件（サマリ）

1. 私有 `usaturn/maatlog-devenv` が存在し、names 実体と `setup.sh` がルートにある  
2. 親に `.gitmodules`（path=`devenv`, `branch=main`, `ignore=all`）と gitlink がある  
3. 親ルート names が相対リンク `devenv/<name>` であり、親履歴にコミットされていない  
4. 親 `.gitignore` が C4/C5 を満たす  
5. 検証手順（readlink / 冪等 / 衝突 exit 1）が通る  
6. 契約正本と操作 README が私有側に置かれている  

## 実装計画への引き継ぎ

本仕様承認後、`docs/superpowers/plans/2026-08-01-devenv-submodule-symlink.md` にタスク分解した実装計画を書く。実行時は private リポジトリ作成・push・親への submodule 追加を含むため、破壊的でないが **外部可視・共有状態の変更**（GitHub private repo 作成、push）は実行前に確認する。
