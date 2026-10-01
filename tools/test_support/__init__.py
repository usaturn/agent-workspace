"""実環境の形をした共有 test fixture。

実親リポジトリの形（`public` gitlink とその submodule 状態、venv の無い
owned worktree、複数行の自由記述、venv 無し環境での uv の振る舞い）を、
ローカルの bare remote とオフライン指定だけで再現する。
"""
