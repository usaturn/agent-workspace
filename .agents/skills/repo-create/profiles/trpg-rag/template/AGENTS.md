# AGENTS.md

- 開発は [usaturn/agent-workspace](https://github.com/usaturn/agent-workspace) から行う。Git・Issue・PR の手順はワークスペースのスキルに従う。
- 検証入口: `{{verify}}`
- **Spec・Plan は agent-workspace の `docs_draft/superpowers/` に保存し、このリポジトリに commit しない。**
- GitHub Actions は無効。検証はローカルで行う。

## 書籍の内容を外に出さない

- 書名、書籍の内容、画像の場所を、このリポジトリの外に書かない。公開リポジトリ（agent-workspace を含む）の Issue・PR・commit も対象である。
- 取り込みの方針は `game.toml` の `[policy]` に従う。`external_ocr = false` の間は、画像を外部の OCR サービスに送らない。
- `books.toml` の `missing_pages` にある頁は渡されていない。内容を推測で補わない。

## Git に入れないもの

- 書籍の画像と PDF、OCR の結果、DB、モデルは commit しない。定義は `.gitignore` にある。`git add -f` を使わない。
- OCR の結果は、リポジトリの外か `ocr/` に置く。ほかの場所に置いた Markdown などは、名前から OCR の結果と区別できず、除外されない。
- JSON・CSV・テキストなどのデータ形式は、置き場所によらず除外している。開発に必要なファイルは、`.gitignore` の末尾にそのパスだけを `!` で足す。
- 校正データは `books/<書籍の id>/` に、JSONL・Parquet・`manifest.json` で置く。
