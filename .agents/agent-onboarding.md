# 新しいコーディングエージェントの導入チェックリスト

新しい CLI を Dev Container に導入し、agent-runner で使うときに確認する。

1. **インストール**。[既存の導入処理](../.devcontainer/install_beforehand.bash)に追加する。未ログインでも入力待ちにならず、CLI の実行ファイルとバージョンを確認できることを確かめる。導入やバージョンの確認に失敗したら、失敗した段階を知らせてセットアップを失敗として扱う。
2. **認証と設定の保持**。[ホスト側の初期化](../.devcontainer/initialize.bash)、[マウント](../.devcontainer/devcontainer.json)、[コンテナ側の権限設定](../.devcontainer/install_beforehand.bash)を確認する。必要な保存先にコンテナ利用者が書き込めること、再作成後も認証・設定を使えることを確かめる。[Dev Container の案内](../.devcontainer/README.md)に初回ログイン手順と必要な環境変数名を記載する。秘密情報の値は利用者の環境で管理する。
3. **起動と更新**。[zsh の設定](../.devcontainer/zshrc.txt)で PATH と必要なランチャーを整え、`update` に更新手順を追加する。新しいシェルで CLI を起動できること、更新に失敗した場合はエラーを知らせて後続の更新を続けることを確かめる。
4. **指示とスキル**。[AGENTS.md のスキル配置](../AGENTS.md#スキルの置き場所)に従い、CLI がリポジトリの指示と共通スキルを読む場所を確かめ、必要な設定だけを追加する。ユーザーレベルのスキルや superpowers を使う場合は、そのランタイムの読込方式を確認する。[ユーザースキルの導入処理](../.devcontainer/user-skills.py)と既存のランタイム設定を参照する。
5. **agent-runner の登録**。[adapter の仕様](../tools/agent_runner/interfaces.rst)に従って adapter を追加し、[`Runtime`](../tools/agent_runner/models.py)、[`_MODULES`](../tools/agent_runner/adapters/__init__.py)、[雛形の `[agents.*]`](../.devcontainer/agent-runner.toml)を揃える。非対話用のコマンド、モデル、環境変数名、スキルの読込元を設定する。`command` の実行ファイルが非対話時の PATH で見つかり、認証が使えることを確認する。zsh の alias や関数は実行ファイルとして指定できない。`model_key` は重複判定に使い、実際に動いたモデルは runner の観測結果で確認する。
6. **役割の利用可否**。`implement`、`design-review`、`spec-review`、`plan-review`、`inspect`、外部 `self-review`、`fix-check` の利用可否を確認する。使用予定の役割は、実際の入口を通して結果を受け取れることを確かめる。
   - 実装と設計・Spec・Plan のレビューは [issue-to-pr の各工程](skills/issue-to-pr/SKILL.md)を参照する。
   - `inspect` と外部 `self-review` は [`review_run.py`](skills/pr-review/scripts/review_run.py) の `PREPARE_RUNTIMES` とモデル識別の対応を確認する。[起動前検査](skills/review-fix-planning/scripts/run_roles.py)は一次担当と fallback の両方を照合する。
   - 上の二つの役割と `fix-check` は、一次担当と fallback が helper の一時ファイルと記録を書けることを確かめる。書き込みの制約は [`READ_ONLY_SANDBOX_RUNTIMES`](skills/review-verify/scripts/dispatch.py) を参照する。`fix-check` はこの書き込みの検査を受け、prepare 対応ランタイムの検査対象からは外れる。`writes = false` は runner から担当への指示であり、OS 側の書き込み制限は実際の sandbox を確認する。
   - 司令塔として使う場合は [モデル情報の記録](review-records.md#3-モデル情報)に従い、[`CONTROLLER_RUNTIMES`](scripts/controller_runtimes.py) への登録、モデルの観測元、自己レビューへの対応を確認する。未登録の司令塔は起動前の検査で拒否される。[監視方法](monitoring-runtimes.md)も確認する。
7. **動作確認と案内**。CLI の起動とバージョン表示を確認し、[runner の `check`・`list`](../tools/agent_runner/interfaces.rst)で設定と adapter の対応を確認する。CLI の導入は実行ファイルと起動結果で確かめる。短い非対話実行で最終応答と成否が runner に記録されることを読み戻す。起動・更新・初回ログインと、未対応または未確認の役割を [Dev Container の案内](../.devcontainer/README.md)や[ランタイム別の文書](../tools/agent_runner/runtimes/)に記載する。
