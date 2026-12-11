#!/bin/bash

set -uo pipefail

# XRift 公式スキル（WebXR-JP/xrift-skills）を、上流の既定ブランチのその時点の最新版へ更新する（#1204）。
# 入口 .devcontainer/install-xrift.bash が CLI の導入の後に呼ぶので、Dev Container の作成・リビルドの
# たびに走る。取得ツール skills の版は npm の latest で決める。
#
# 取得は使い捨ての作業ディレクトリで行い、今回の取得で 3 スキルがそろったことを確かめてから、
# 親の .agents/skills/<name>/・.claude/skills/<name>・xrift-skills-lock.json だけを rename で置き換える。
# 反映先が追跡されている・Git で無視されていない場合は、何も書き換えずに失敗する。
# 親の skills-lock.json（利用者が別のスキルを skills add した記録）は読み書きしない。
# 失敗しても既存の取得物は残すが、最新化の成功とは表示しない（exit 1）。
readonly XRIFT_SKILLS_SOURCE=WebXR-JP/xrift-skills
readonly XRIFT_SKILLS_URL="https://github.com/${XRIFT_SKILLS_SOURCE}"
readonly XRIFT_SKILLS=(xrift-world xrift-sdk xrift-public-api)
readonly XRIFT_SKILLS_RECORD=xrift-skills-lock.json

fail() {
    printf '[install-xrift-skills] ERROR: %s\n' "$*" >&2
    printf '[install-xrift-skills] Source: %s (default branch)\n' "${XRIFT_SKILLS_URL}" >&2
    printf '[install-xrift-skills] Retry with: bash .devcontainer/install-xrift-skills.bash\n' >&2
    exit 1
}

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)" || fail "Cannot resolve the workspace root."
cd -- "${root}" || fail "Cannot enter the workspace root ${root}."

# 反映先の事前確認。git check-ignore には反映後の種類に合わせたパスを渡す（本体はディレクトリなので
# 末尾に / を付ける）。初回の導入で本体がまだ無くても、ディレクトリ専用の無視規則に一致させるため。
require_ignored_destination() {
    local path="$1" query="$2" tracked
    tracked="$(git ls-files -- "${path}")" || fail "Cannot run git in ${root}."
    [ -z "${tracked}" ] || fail "${path} is tracked by git; refusing to overwrite it."
    git check-ignore -q -- "${query}" || fail "${path} is not ignored by git; add it to .gitignore."
}
for name in "${XRIFT_SKILLS[@]}"; do
    require_ignored_destination ".agents/skills/${name}" ".agents/skills/${name}/"
    require_ignored_destination ".claude/skills/${name}" ".claude/skills/${name}"
done
require_ignored_destination "${XRIFT_SKILLS_RECORD}" "${XRIFT_SKILLS_RECORD}"

work="$(mktemp -d)" || fail "Cannot create a temporary directory for the download."
stage=""
cleanup() {
    rm -rf -- "${work:?}"
    if [ -n "${stage}" ]; then
        rm -rf -- "${stage:?}"
    fi
}
trap cleanup EXIT

download="${work}/repo"
mkdir -- "${download}" && git -C "${download}" init -q \
    || fail "Cannot prepare a temporary repository for the download."
skill_args=()
for name in "${XRIFT_SKILLS[@]}"; do
    skill_args+=(-s "${name}")
done
source "${root}/.devcontainer/tool-releases.bash" || fail "Cannot load tool-releases.bash."
skills_version="$(npm_latest_version skills)" || fail "Cannot fetch skills latest from npm."
printf '[install-xrift-skills] Fetching official skills with skills@%s\n' "$skills_version"
# CLI の装飾付きの表示は出さず、--json の結果だけを読む。DISABLE_TELEMETRY で利用統計を送らない。
if ! (cd -- "${download}" && DISABLE_TELEMETRY=1 npx -y "skills@${skills_version}" add "${XRIFT_SKILLS_URL}" \
    "${skill_args[@]}" -a claude-code -a codex -a pi -y --json </dev/null >"${work}/result.json" 2>/dev/null); then
    fail "skills add failed for ${XRIFT_SKILLS_SOURCE}."
fi

# 今回の取得の検査。空の作業ディレクトリで実行したので、lock は今回の取得の記録だけを持つ。
commit="$(python3 -I - "${work}/result.json" "${download}" "${XRIFT_SKILLS_SOURCE}" "${XRIFT_SKILLS[@]}" <<'PY'
import json
import os
import re
import sys
from pathlib import Path

result_path, download, source, *names = sys.argv[1:]
download = Path(download)
try:
    result = json.loads(Path(result_path).read_text(encoding="utf-8"))
    lock = json.loads((download / "skills-lock.json").read_text(encoding="utf-8"))
except (OSError, ValueError) as error:
    sys.exit(f"cannot read the result of skills add: {error}")
installed = {
    entry.get("name")
    for entry in (result if isinstance(result, list) else [])
    if isinstance(entry, dict) and entry.get("status") == "installed" and entry.get("source") == source
}
missing = [name for name in names if name not in installed]
if missing:
    sys.exit(f"skills add did not install: {', '.join(missing)}")
skills = lock.get("skills") if isinstance(lock, dict) else None
skills = skills if isinstance(skills, dict) else {}
commits = set()
for name in names:
    entry = skills.get(name)
    if not isinstance(entry, dict) or entry.get("source") != source:
        sys.exit(f"skills-lock.json has no entry for {name} from {source}")
    commit = entry.get("commit")
    if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit):
        sys.exit(f"skills-lock.json has no commit for {name}")
    commits.add(commit)
    if not (download / ".agents" / "skills" / name / "SKILL.md").is_file():
        sys.exit(f".agents/skills/{name}/SKILL.md is missing")
    link = download / ".claude" / "skills" / name
    if not link.is_symlink() or os.readlink(link) != f"../../.agents/skills/{name}":
        sys.exit(f".claude/skills/{name} is not a relative link to .agents/skills/{name}")
if len(commits) != 1:
    sys.exit(f"the skills were fetched at different commits: {', '.join(sorted(commits))}")
print(commits.pop())
PY
)" || fail "The download is incomplete; the existing skills were left unchanged."

# 反映。一時名・退避名は同じファイルシステムの 1 つのディレクトリにまとめ、終了時に消す。
stage="$(mktemp -d "${root}/.agents/skills/.xrift-skills-tmp.XXXXXX")" \
    || fail "Cannot create a staging directory under .agents/skills."
for name in "${XRIFT_SKILLS[@]}"; do
    target=".agents/skills/${name}"
    cp -a -- "${download}/${target}" "${stage}/${name}" || fail "Cannot copy ${name} into ${stage}."
    if [ -e "${target}" ] || [ -L "${target}" ]; then
        mv -T -- "${target}" "${stage}/${name}.previous" || fail "Cannot move the previous ${target} aside."
    fi
    if ! mv -T -- "${stage}/${name}" "${target}"; then
        if [ -e "${stage}/${name}.previous" ]; then
            mv -T -- "${stage}/${name}.previous" "${target}" || fail "Cannot publish or restore ${target}."
        fi
        fail "Cannot publish ${target}; the previous copy was restored."
    fi
    ln -s -- "../../.agents/skills/${name}" "${stage}/${name}.link" || fail "Cannot create the link for ${name}."
    mv -T -- "${stage}/${name}.link" ".claude/skills/${name}" || fail "Cannot publish .claude/skills/${name}."
done
cp -- "${download}/skills-lock.json" "${stage}/record" && mv -T -- "${stage}/record" "${XRIFT_SKILLS_RECORD}" \
    || fail "Cannot publish ${XRIFT_SKILLS_RECORD}."

printf '[install-xrift-skills] Updated %s from %s at %s\n' "${XRIFT_SKILLS[*]}" "${XRIFT_SKILLS_URL}" "${commit}"
