# XRift の world・item の profile

`repo-create` の `--kind xrift-world`（XRift のワールド）と `--kind xrift-item`（XRift のアイテム）。Resonite の `world`・`item` とは別の種類で、取り違えると別の雛形になる。

- `xrift-world` は `base = ""`（汎用の雛形を重ねない）。生成スクリプト・verify・判定スクリプト・資産のスクリプト・AW の追記の部品を持つ。`xrift-item` は `base = "xrift-world"` で、`template/.repo-create-xrift/config.json`（種類）だけを上書きする。
- 生成は `post_generate` の `.repo-create-xrift.py.in`（生成先の root で実行）。`xrift create <world|item> <プロジェクト名> -t <固定の版> -y --skip-install` を一時ディレクトリで実行し、その生成物を基準に置く。テンプレートの版はスクリプトの `TEMPLATES` にあり、種類から一意に選ぶ。
- 同じ名前のファイル（`README.md`・`AGENTS.md`・`CLAUDE.md`・`.gitignore`）は公式テンプレートのものを残し、末尾に AW の節や ignore の行を足す。テンプレートに無いもの（item の `AGENTS.md`・`CLAUDE.md`）だけ、`template/.repo-create-xrift/` の AW 用のものを使う。それ以外の名前が雛形のファイルと重なれば止まる。
- XRift のプロジェクト名: CLI は `^[a-z0-9-]+$` の名前しか受け付けないので、リポジトリ名を小文字にし、`[a-z0-9]` 以外の連続を `-` にする（`Hand_Deck.v2` → `hand-deck-v2`）。GitHub のリポジトリ名は変えない。
- 止まる場合（初回 commit を作らない）: `xrift create` の失敗、`package.json`・`xrift.json` の欠け、`xrift.json` の種類のキーの不一致、テンプレート由来の symlink・`.agents`・`.claude`・`SKILL.md`・`docs/superpowers`、雛形とのファイルの重なり、プロジェクト名にできない名前。
- バイナリ（画像など）は初回 commit に入れられないので写さず、生成したリポジトリの `scripts/template-assets.json` に SHA-256 とバイト数を残す。作成後に `node scripts/template-assets.mjs restore` で取り直して commit し、PR で足す。verify は資産が作業ツリーにあり `HEAD` に commit されていることを確かめる。`.xrift/` は捨てる。
- 実行にはネットワーク（GitHub からのテンプレートの取得）と、Dev Container が入れた `xrift` CLI（`.devcontainer/install-xrift.bash`）と uv が要る。
- 登録（`repo-register`）では、この profile の `rules.md` を規則ファイルの雛形に使う（`xrift-item` は base から継ぐ）。
- `template/` の Python は、ワークスペースの ruff・pytest・pyright の対象から外すため `.py.in` の名前にしている。
