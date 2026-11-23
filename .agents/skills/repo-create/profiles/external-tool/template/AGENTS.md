# AGENTS.md

- 開発は [usaturn/agent-workspace](https://github.com/usaturn/agent-workspace) から行う。Git・Issue・PR の手順はワークスペースのスキルに従う。
- このリポジトリは Resonite の外で動くツールを扱う。Resonite 内のツール（装備ツール・操作 UI・ProtoFlux）は item のリポジトリで扱い、ここに置かない。
- 検証入口: `{{verify}}`。最初に `./scripts/check-common.sh` で、空白の誤りと、`.gitignore` の対象なのに追跡されているファイルを検査する。
- 認証情報（`.env`・鍵・`credentials*.json`）、ResoLoop の state（`.resoloop/`・`flux-state/`）、生成物（`/dist/`・`/build/`・`/out/`・`/artifacts/`・`*.brson` など）を commit しない。`git add -f` で `.gitignore` を迂回しない。全員に適用する禁止の項目は `.gitignore` に足す。
- 言語ごとの開発手順と検査は [docs/development.md](docs/development.md) に書く。
- **Spec・Plan は agent-workspace の `docs_draft/superpowers/` に保存し、このリポジトリに commit しない。**
- GitHub Actions は無効。検証はローカルで行う。
