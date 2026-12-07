# AGENTS.md

- 開発は [usaturn/agent-workspace](https://github.com/usaturn/agent-workspace) から行う。Git・Issue・PR の手順はワークスペースのスキルに従う。
- 検証入口: `{{verify}}`
- **Spec・Plan は agent-workspace の `docs_draft/superpowers/` に保存し、このリポジトリに commit しない。**
- GitHub Actions は無効。検証はローカルで行う。
- `resoloop-plugin.json` のプラグイン名・コマンド名には、リポジトリ名と同じ `{{name}}` を使う。配布スキル名は、`resoloop-plugin.json` の `skills[].name` と `skills/plugin-guide/SKILL.md` の frontmatter の `name` を一致させる。
- Git URL から導入すると、指定したコミットのツリー全体がパッケージに入る。ローカルから導入すると、追跡済みファイルと、未追跡のうち Git の除外設定に該当しないファイルが入る。ワークスペース用のスキルやシンボリックリンクはこのリポジトリにコピーしない。配布用のスキルは `.agents/skills/` ではなく `skills/` に置く。
- コマンドから、導入済みのパッケージには書き込まない。導入先のプロジェクトはこのリポジトリの外に作る。
- 導入済みのプラグインを更新する場合は、`resoloop plugin remove {{name}} --yes` で削除してから `resoloop plugin install` で再導入する。削除時にはプラグインの `data/` も消える。
