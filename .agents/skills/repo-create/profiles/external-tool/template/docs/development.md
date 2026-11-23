# 開発の手順

この雛形は言語を決めていません。使う言語を決めたら、次のとおりに整えます。

1. 言語の依存・設定のファイル（例: `package.json`、`Cargo.toml`）を足す。
2. その言語の lint・型検査・テストのコマンドを `scripts/verify.sh` の `./scripts/check-common.sh` の後に足す。
3. 依存のキャッシュや生成物のディレクトリを `.gitignore` に足す（root のディレクトリは `/name/` の形で書く）。

Python と uv を使うときは、`repo-create` の種類 `external-tool-python` で作ると、この手順を済ませた雛形になります。
