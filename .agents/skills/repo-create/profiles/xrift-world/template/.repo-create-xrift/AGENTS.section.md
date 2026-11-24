## agent-workspace での開発

- 開発は [usaturn/agent-workspace](https://github.com/usaturn/agent-workspace) から行う。Git・Issue・PR の手順はワークスペースのスキルに従い、登録後は `.agents/projects/{{name}}.md` の規則をこのファイルより優先する。
- 検証入口: `{{verify}}`
- **Spec・Plan は agent-workspace の `docs_draft/superpowers/` に保存し、このリポジトリに commit しない。**
- GitHub Actions は無効。検証はローカルで行う。
- `npx skills add` は実行しない。XRift の公式スキルは agent-workspace の Dev Container が取得する。
- `xrift login` は利用者が行う。`xrift upload` は利用者が対象を指定したときだけ行う。
- テンプレートの画像などの資産は `scripts/template-assets.json` に一覧がある。欠けていれば `node scripts/template-assets.mjs restore` で取り直し、commit して PR で足す（README の「テンプレートの資産」）。
