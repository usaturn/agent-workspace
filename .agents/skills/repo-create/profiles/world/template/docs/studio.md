# 常設 studio worktree での制作

## ソースと生成物

- `content/` は宣言、`flux/` は ProtoFlux のソースと manifest。Blender の元素材（`blender/`）、画像・音声等（`assets/`）も、共有に必要なものを Git で管理する。共有しない大きな元素材は常設 studio worktree の `blender/local/`・`assets/local/` に置き、別途保全する。一律のバイナリ禁止や LFS 必須は設けない。
- Blender の再生成可能な出力、キャプチャや検証ログは `artifacts/` に置く。Flux の build/cache、`.resoloop/state/`・`.resoloop/flux-state/` は生成物またはセッションに結び付く作業データで、commit・複製・別の制作への流用をしない。

## 制作開始

1. agent-workspace（AW）への登録と clone 先を確認する。作成時に登録を終えていない場合だけ、AW の root で同じ作成記録を使って `repo-register` を完了する。AW の `.agents/projects/resoloop.md`「同梱スキル」に従い、CLI と同じ版を専用ディレクトリへ同期し、AW root から Claude Code の `--add-dir` または Pi の `--skill` で読み込む。
2. AW の root から、その登録名を指定して常設 studio worktree を用意する。すでに存在する場合は再作成せず、管理されている worktree を使う。

   ```bash
   uv run --project tools/devenv --locked python .agents/scripts/studio_worktree.py create <登録名> --branch studio/<作業名>
   ```

3. studio worktree の root で `./scripts/verify.sh` を実行する。live 作業をする場合は、意図した Resonite セッションと親 Slot を観測で特定する。別のプロジェクトやセッションの設定・state を持ち込まず、未確認の接続先は使わない。
4. AW の root から、初回の所有キーにだけ state を結び付ける。所有キーごとの state は `.resoloop/state/<ownership.key>.json`。エラー時は再初期化・手編集をせず、AW の復旧手順に従う。

   ```bash
   uv run --project tools/devenv --locked python .agents/scripts/studio_worktree.py bind-state --path <studioの絶対パス> --apply-file content/main.json --initial
   ```
5. AW の root から、同じ helper で `diff` を実行して範囲を読み、意図した変更と確認してから `--mode apply` で実行する。直接の diff・apply は行わない。

   ```bash
   uv run --project tools/devenv --locked python .agents/scripts/studio_worktree.py run --path <studioの絶対パス> --mode diff --apply-file content/main.json
   ```
