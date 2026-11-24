## agent-workspace での開発

このリポジトリは [usaturn/agent-workspace](https://github.com/usaturn/agent-workspace) の `repo-create` の `{{kind}}` profile で、XRift の公式テンプレートから作りました。ここより上はテンプレートの README のままです。開発は agent-workspace の登録プロジェクトとして行い、登録後は agent-workspace の `.agents/projects/{{name}}.md` の規則を、このリポジトリの `AGENTS.md`・`CLAUDE.md` より優先します。

- リポジトリ: `{{repo}}`。XRift のプロジェクト名（`package.json` など）: `@XRIFT_PROJECT@`（XRift CLI は小文字の英数字とハイフンの名前しか受け付けないため、リポジトリ名から作りました）
- テンプレートと版: `scripts/template-assets.json` の `template` と `cli`
- 検証入口: `{{verify}}`（空白の検査、テンプレートの資産の確認、依存の導入、型チェック、`dist/` を消してからのビルド、`xrift check`。警告も失敗にする）。npm への接続が必要で、XRift の認証は不要
- 開発サーバー: `npm ci` の後に `npm run dev`。表示された `Local:` の URL を開き、Ctrl-C で止める

### テンプレートの資産（画像など）

初回 commit はテキストのファイルだけなので、テンプレートの画像などのバイナリは入っていません。一覧は `scripts/template-assets.json` の `assets` にあり、揃うまで検証入口は失敗します。作成後に次の手順で足します。

1. `node scripts/template-assets.mjs restore` を実行する（同じ版のテンプレートを一時ディレクトリに生成し、内容が一覧と一致するものだけを写す。既にあるファイルは変えない）
2. 写したファイルを commit する
3. `{{verify}}` が通ることを確かめてから、通常の PR で取り込む

資産は差し替えてかまいません。検証入口は、一覧のパスがあり `HEAD` に commit されていることだけを確かめます。パスを変えるときは `scripts/template-assets.json` の `assets` も直します。
