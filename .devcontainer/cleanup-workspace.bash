#!/bin/bash
#
# .devcontainer/cleanup-workspace.bash
#
# ディスクを圧迫する一時ファイルを安全に掃除する。
#   - /tmp/pr-review-* は helper が作ったセッションだけを対象とし、保存済みレビューと
#     pinned worktree、または停止確認済みで未着手の失敗セッションを helper が厳密に検証できる
#     場合に限り reaper CLI 経由で削除する。停止確認をこのスクリプトで代行しない。
#     名前や経過日数だけでは削除しない。未知・不完全なセッションは理由とパスを報告して残す。
#   - loose な pr-review-* ファイルは出所を検証できないため、名前に一致しても削除せず保護を報告する。
#   - /tmp/review-fix-planning.XXXXXX の残骸は汎用 cleanup で安全条件を確認して掃除する。
#     公式 mktemp のドット区切り（review-fix-planning.*）のみ対象。ハイフン区切りの歴史的残骸
#     （-wt / -head.txt 等）は対象外で手動対応。
#   - --after-create を付けた実行のときだけ、本体の無い git worktree の登録のうち、
#     コンテナの作り直しで本体が消えたと分かるものを `git worktree remove` で外す。
#     外す条件（すべて AND。Issue #1087）: 登録先のパスにある checkout の origin が
#     projects.toml のその登録先の repo と一致する（tools.workspace which で照合）ことが
#     前提で、TMP_ROOT が overlay か tmpfs にあり、登録パスがその物理パスの下にあり、
#     登録パスと TMP_ROOT 直下の最上位のエントリがどちらも無く、locked でなく、
#     管理側のディレクトリ（<common-dir>/worktrees/<id>/ の中身を含む）に今のコンテナの
#     起動より新しいものが無い。origin が一致しない登録先（別のリポジトリ・origin 未設定
#     の checkout）は登録に触れずに飛ばす。それ以外の本体の無い登録（ワークスペースの
#     中・TMP_ROOT の外・同じセッション内で移動だけされたものなど）は理由を出して残す。
#     引数なしではこの段階は動かさない。未知の引数は usage を出して何もせず終了コード 2。
#   - studio worktree（git dir の `agent-studio.json` かロックの理由 `agent-studio:`）は、
#     どの段階でも消さず登録も外さない（Issue #1199）。
#   - yarn キャッシュ（#147 で npm に一本化したため不要）。削除先は物理パスで HOME 自身、
#     HOME の祖先、/ を拒否する。
#
# 汎用 cleanup の安全条件（Issue #152 共有仕様 §4。すべて AND で判断する）:
#   - 未コミット変更のある git 作業ツリーを含むものは削除しない
#   - 使用中（プロセスの cwd）と判定できるものは削除しない
#   - 経過日数のみを削除条件にしない
#   - 冪等に何度でも実行できる。削除した対象と件数を必ず出力する
#   - git worktree として登録済みのものは、安全条件を満たす場合に限り
#     `git worktree remove --force`（1 回。locked worktree は外さない）で撤去し、管理状態と整合させる。
#     --force は dirty も消すため、status --porcelain が成功し空のときだけ呼ぶ。
#     status 失敗は判定不能として残す。
#   - pr-review helper セッションは独自の rm -rf/worktree 操作をせず、helper の strict cleanup に任せる。
#
# verify.sh のログ rotation はこのスクリプトの対象外（#150 の責務）。
#
# 環境変数（既定値はコンテナの実運用、テストでは差し替える）:
#   AGENT_WORKSPACE_CLEANUP_TMP_ROOT       pr-review-* / review-fix-planning.* を探し、
#                                  --after-create の登録の外し対象とするルート（既定 /tmp）
#   AGENT_WORKSPACE_CLEANUP_MIN_AGE_DAYS   最終更新からの最小経過日数。0 以下で無効化（既定 1）
#   AGENT_WORKSPACE_CLEANUP_YARN_CACHE_DIR yarn キャッシュのパス（既定 $HOME/.cache/yarn）
#   AGENT_WORKSPACE_CLEANUP_REGISTRY       --after-create で調べる登録先の一覧 projects.toml
#                                  （既定 ${SCRIPT_ROOT}/projects.toml）
#   AGENT_WORKSPACE_CLEANUP_DRY_RUN        1 で実際には削除・git worktree remove をせず
#                                  対象だけ表示する（既定 0）

set -u

readonly TMP_ROOT="${AGENT_WORKSPACE_CLEANUP_TMP_ROOT:-/tmp}"
readonly MIN_AGE_DAYS="${AGENT_WORKSPACE_CLEANUP_MIN_AGE_DAYS:-1}"
readonly ACTIVE_HOME="${HOME:-/root}"
readonly YARN_CACHE_DIR="${AGENT_WORKSPACE_CLEANUP_YARN_CACHE_DIR:-${ACTIVE_HOME}/.cache/yarn}"
readonly DRY_RUN="${AGENT_WORKSPACE_CLEANUP_DRY_RUN:-0}"
SCRIPT_PATH="$(readlink -f -- "${BASH_SOURCE[0]}")" || {
    echo "cannot resolve cleanup script path; refusing workspace cleanup" >&2
    exit 1
}
if [ -z "$SCRIPT_PATH" ] || [ ! -f "$SCRIPT_PATH" ]; then
    echo "cleanup script target is unavailable; refusing workspace cleanup" >&2
    exit 1
fi
SCRIPT_ROOT="$(cd -- "$(dirname -- "$SCRIPT_PATH")/.." && pwd -P)" || {
    echo "cannot resolve cleanup workspace root; refusing workspace cleanup" >&2
    exit 1
}
readonly SCRIPT_PATH SCRIPT_ROOT
readonly PR_REVIEW_HELPER="${SCRIPT_ROOT}/.agents/skills/pr-review/scripts/pr_review_workspace.py"
readonly REGISTRY="${AGENT_WORKSPACE_CLEANUP_REGISTRY:-${SCRIPT_ROOT}/projects.toml}"
# --after-create が渡されたときだけ main が 1 にする。stale worktree 登録の段階の起動条件。
AFTER_CREATE=0

# $1 配下に実行中プロセスの cwd があれば真を返す（現在使用中の判定）。
path_is_in_use() {
    local dir="$1" target proc_cwd link
    target="$(cd "$dir" 2>/dev/null && pwd -P)" || return 1
    [ -n "$target" ] || return 1
    for proc_cwd in /proc/[0-9]*/cwd; do
        [ -e "$proc_cwd" ] || continue
        link="$(readlink -f "$proc_cwd" 2>/dev/null)" || continue
        case "$link" in
            "$target" | "$target"/*) return 0 ;;
        esac
    done
    return 1
}

# $1 が MIN_AGE_DAYS 以上前に更新されていれば真を返す。MIN_AGE_DAYS <= 0 なら常に真。
dir_is_old_enough() {
    local dir="$1"
    if [ "$MIN_AGE_DAYS" -le 0 ] 2>/dev/null; then
        return 0
    fi
    local threshold=$((MIN_AGE_DAYS - 1))
    [ -n "$(find "$dir" -maxdepth 0 -mtime "+${threshold}" 2>/dev/null)" ]
}

# $1（basename）から PR 番号を取り出して stdout に出す。
# `pr-review-<数字>` の直後が 行末・`-`・`.` のいずれかであるものだけを受け付ける。
# 取り出せなければ 1 を返す（安全側: 対象外にする）。
pr_number_of() {
    local base="$1"
    if [[ "$base" =~ ^pr-review-([0-9]+)([-.].*)?$ ]]; then
        printf '%s' "${BASH_REMATCH[1]}"
        return 0
    fi
    return 1
}

# $1（絶対パス、実パス化済み）が自分自身のリポジトリの
# `git worktree list --porcelain` に登録されていれば真を返す。
# git worktree list は常に自分自身を含むため、単純な grep ではなく
# 一覧を実パスに正規化して自分と突き合わせる。
worktree_is_registered() {
    local real_gitdir="$1" registered_paths wp real_wp
    registered_paths="$(git -C "$real_gitdir" worktree list --porcelain 2>/dev/null \
        | awk '/^worktree /{ $1=""; sub(/^ /, ""); print }')"
    while IFS= read -r wp; do
        [ -n "$wp" ] || continue
        real_wp="$(cd "$wp" 2>/dev/null && pwd -P)" || continue
        if [ "$real_wp" = "$real_gitdir" ]; then
            return 0
        fi
    done <<<"$registered_paths"
    return 1
}

# 登録済み worktree $1（絶対パス）を `git worktree remove --force` で撤去する。
# --force は 1 回だけ（locked は残す）。呼び出し元が porcelain 成功かつ空を保証する。
release_registered_worktree() {
    local wt="$1" err
    if [ "$DRY_RUN" = "1" ]; then
        echo "dry-run: would run: git worktree remove --force ${wt}"
        return 0
    fi
    if err="$(git -C "$wt" worktree remove --force "$wt" 2>&1)"; then
        echo "released registered worktree via git worktree remove: ${wt}"
        return 0
    fi
    echo "failed to release worktree (kept as-is): ${wt}: ${err}" >&2
    return 1
}

# $1（git 作業ツリーの物理パス）が studio worktree（Issue #1199）なら真を返す。
# git dir に agent-studio.json があるか、ロックの理由が agent-studio: で始まるもの。
# どちらか一方でも studio worktree とみなす（ロックが外れても記録で守る）。
is_studio_worktree() {
    local wt="$1" gitdir reason
    gitdir="$(git -C "$wt" rev-parse --path-format=absolute --git-dir 2>/dev/null)" || return 1
    [ -n "$gitdir" ] || return 1
    if [ -e "$gitdir/agent-studio.json" ] || [ -L "$gitdir/agent-studio.json" ]; then
        return 0
    fi
    if [ -f "$gitdir/locked" ] && reason="$(< "$gitdir/locked")" && [[ "$reason" == agent-studio:* ]]; then
        return 0
    fi
    return 1
}

# $1 配下に見つかった git 作業ツリーをすべて検査する。
#   - studio worktree、git 状態が判定不能、または未コミット変更がある -> 1 を返す（呼び出し元は
#     ディレクトリ全体を削除しない）
#   - 登録済みでクリーン -> git worktree remove で撤去する（失敗したら 1 を返す）
#   - 未登録でクリーン（既に手動 remove 済みの抜け殻）-> 何もしない
# すべて安全に処理できたら 0 を返す（この後ディレクトリ全体を rm -rf してよい）。
resolve_git_worktrees_inside() {
    local dir="$1" git_entry gitdir real_gitdir status_out
    local -a git_entries=()

    # 削除・remove で配下を変更しながら同時に find で辿ると事故りやすいため、
    # 対象一覧を先に確定させてから処理する。
    while IFS= read -r -d '' git_entry; do
        git_entries+=("$git_entry")
    done < <(find "$dir" -mindepth 1 -maxdepth 3 -name .git -print0 2>/dev/null)

    for git_entry in "${git_entries[@]}"; do
        # 先に親 worktree を remove すると配下の submodule .git が消える。
        [ -e "$git_entry" ] || continue
        gitdir="$(dirname "$git_entry")"

        if ! git -C "$gitdir" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
            echo "block (unverifiable git state): ${gitdir}" >&2
            return 1
        fi

        real_gitdir="$(cd "$gitdir" && pwd -P)"
        if is_studio_worktree "$real_gitdir"; then
            echo "block (studio worktree): ${real_gitdir}" >&2
            return 1
        fi

        status_out="$(git -C "$real_gitdir" status --porcelain 2>/dev/null)" || {
            echo "block (unverifiable git state): ${real_gitdir}" >&2
            return 1
        }
        if [ -n "$status_out" ]; then
            echo "block (uncommitted changes): ${real_gitdir}" >&2
            return 1
        fi

        if worktree_is_registered "$real_gitdir"; then
            if ! release_registered_worktree "$real_gitdir"; then
                return 1
            fi
        fi
    done
    return 0
}

# TMP_ROOT 直下にある、既存の PR ファイル名パターンに一致する loose ファイルを報告する。
# 出所と内容を検証できないため、年齢や同じ PR のディレクトリ有無に関係なく削除しない。
cleanup_orphaned_pr_session_files() {
    local entry base pr protected=0

    for entry in "${TMP_ROOT}"/pr-review-*; do
        [ -f "$entry" ] || continue
        base="$(basename "$entry")"
        pr="$(pr_number_of "$base")" || continue
        echo "protected loose pr-review file (unverifiable provenance): ${entry} (PR ${pr})"
        protected=$((protected + 1))
    done

    echo "orphaned session file cleanup: protected=${protected}"
}

# $1: ログ用 kind（review-fix-planning）
# $2...: 呼び出し側が未クォート glob を展開して渡したパス
cleanup_tmp_dirs() {
    local kind="$1"
    shift
    local removed=0 skipped=0 dir

    for dir in "$@"; do
        [ -d "$dir" ] || continue

        if path_is_in_use "$dir"; then
            echo "skip (in use by a running process): ${dir}"
            skipped=$((skipped + 1))
            continue
        fi

        if ! dir_is_old_enough "$dir"; then
            echo "skip (younger than ${MIN_AGE_DAYS}d): ${dir}"
            skipped=$((skipped + 1))
            continue
        fi

        if ! resolve_git_worktrees_inside "$dir"; then
            echo "skip (dirty or unverifiable git worktree inside): ${dir}"
            skipped=$((skipped + 1))
            continue
        fi

        if [ "$DRY_RUN" = "1" ]; then
            echo "dry-run: would remove ${kind} debris: ${dir}"
            removed=$((removed + 1))
            continue
        fi

        if rm -rf -- "$dir"; then
            echo "removed ${kind} debris: ${dir}"
            removed=$((removed + 1))
        else
            echo "failed to remove: ${dir}" >&2
            skipped=$((skipped + 1))
        fi
    done

    echo "${kind} cleanup: removed=${removed} skipped=${skipped}"
}

cleanup_pr_review_dirs() {
    local dir check_error cleanup_output
    local removed=0 skipped=0

    for dir in "${TMP_ROOT}"/pr-review-*; do
        [ -d "$dir" ] || continue

        if [ -L "$dir" ]; then
            echo "skip (symlink pr-review directory): ${dir}"
            skipped=$((skipped + 1))
            continue
        fi

        if path_is_in_use "$dir"; then
            echo "skip (in use by a running process): ${dir}"
            skipped=$((skipped + 1))
            continue
        fi

        if ! dir_is_old_enough "$dir"; then
            echo "skip (younger than ${MIN_AGE_DAYS}d): ${dir}"
            skipped=$((skipped + 1))
            continue
        fi

        if ! check_error="$(python3 "$PR_REVIEW_HELPER" reap-check --allow-failed --state "$dir/session.json" 2>&1)"; then
            echo "skip (unverifiable pr-review session): ${dir}: ${check_error}"
            skipped=$((skipped + 1))
            continue
        fi

        if [ "$DRY_RUN" = "1" ]; then
            echo "dry-run: would remove pr-review debris: ${dir}"
            removed=$((removed + 1))
            continue
        fi

        if cleanup_output="$(python3 "$PR_REVIEW_HELPER" cleanup --strict-reap --allow-failed --state "$dir/session.json" 2>&1)"; then
            echo "removed pr-review debris: ${dir}"
            removed=$((removed + 1))
        else
            echo "skip (helper refused cleanup): ${dir}: ${cleanup_output}" >&2
            skipped=$((skipped + 1))
        fi
    done

    echo "pr-review cleanup: removed=${removed} skipped=${skipped}"
}

cleanup_review_fix_planning_dirs() {
    cleanup_tmp_dirs "review-fix-planning" "${TMP_ROOT}"/review-fix-planning.*
}

# 今のコンテナ（PID 1）の起動時刻を epoch 秒で stdout に出す。
# /proc/stat の btime + /proc/1/stat の starttime（最後の ") " の後の 20 番目のフィールド）
# ÷ CLK_TCK（切り捨て）。どれかが取れない・数字でなければ 1 を返す。
container_started_epoch() {
    local btime stat rest clk_tck start_ticks
    local -a fields
    btime="$(awk '$1 == "btime" { print $2 }' /proc/stat 2>/dev/null)" || return 1
    [[ "$btime" =~ ^[0-9]+$ ]] || return 1
    stat="$(< /proc/1/stat)" || return 1
    # comm 自体に ')' を含み得るので、最後の ") " の後ろをフィールド 3 以降として数える。
    rest="${stat##*) }"
    [ "$rest" != "$stat" ] || return 1
    read -r -a fields <<<"$rest"
    start_ticks="${fields[19]:-}"
    [[ "$start_ticks" =~ ^[0-9]+$ ]] || return 1
    clk_tck="$(getconf CLK_TCK 2>/dev/null)" || return 1
    [[ "$clk_tck" =~ ^[0-9]+$ ]] || return 1
    printf '%d\n' $((btime + start_ticks / clk_tck))
}

# projects.toml の登録先（ワークスペースの main worktree と各プロジェクトの clone）の
# 種別（workspace・project）・repo（owner/name）・checkout の絶対パスを、タブ区切りの
# 1 レコードを NUL 区切りにして stdout に出す。一覧の取得か JSON の解析に失敗したら
# 1 を返す（何もせず成功扱いにしない）。
list_registered_checkouts() {
    local json
    json="$(cd -- "$SCRIPT_ROOT" \
        && uv run --project tools/devenv --locked --quiet \
            python -m tools.workspace --registry "$REGISTRY" list)" || return 1
    python3 -c '
import json
import sys

for entry in json.load(sys.stdin):
    sys.stdout.write(entry["kind"] + "\t" + entry["repo"] + "\t" + entry["path"] + "\0")
' <<<"$json"
}

# --after-create のときだけ動く段階。コンテナの作り直しで本体が消えた git worktree の
# 登録を外す。外す条件（すべて AND。Issue #1087）:
#   - 登録先のパスにある checkout の origin が projects.toml のその登録先の repo と
#     一致する（tools.workspace which で照合。別のリポジトリの登録は外さない）
#   - TMP_ROOT が overlay か tmpfs にある（作り直しで中身が消える）
#   - 登録パスが TMP_ROOT の物理パスの下にある
#   - 登録パスにも TMP_ROOT 直下の最上位のエントリにもエントリが無い
#   - locked でなく、管理側のディレクトリに今のコンテナの起動より新しいものが無い
# それ以外の本体の無い登録は理由を出して残す。TMP_ROOT・fstype・起動時刻・一覧を
# 取れないときと git worktree remove の失敗はこの段階の失敗（1 を返す）。
cleanup_stale_tmp_worktree_registrations() {
    local stage_failed=0 removed=0 kept=0
    local tmp_phys fstype epoch record kind rest repo checkout toplevel checkout_phys toplevel_phys common_dir
    local which_json which_fields which_repo which_checkout
    local admin gitdir_file gitdir_content reg_path rel top newer reason err

    if [ "$AFTER_CREATE" != "1" ]; then
        echo "stale worktree registration cleanup: skipped (runs only after container creation: --after-create)"
        return 0
    fi

    if ! tmp_phys="$(cd -- "$TMP_ROOT" 2>/dev/null && pwd -P)"; then
        echo "stale worktree registration cleanup: cannot resolve TMP_ROOT: ${TMP_ROOT}" >&2
        return 1
    fi
    if ! fstype="$(findmnt -n -o FSTYPE -T "$tmp_phys" 2>/dev/null)"; then
        echo "stale worktree registration cleanup: cannot determine filesystem type of ${tmp_phys}" >&2
        return 1
    fi
    fstype="${fstype%%$'\n'*}"
    case "$fstype" in
        overlay | tmpfs) ;;
        *)
            echo "stale worktree registration cleanup: skipped (${tmp_phys} is on ${fstype}, which container recreation does not discard)"
            return 0
            ;;
    esac
    if ! epoch="$(container_started_epoch)"; then
        echo "stale worktree registration cleanup: cannot determine container start time" >&2
        return 1
    fi

    local -a checkouts=()
    mapfile -d '' -t checkouts < <(list_registered_checkouts)
    if ! wait "$!"; then
        echo "stale worktree registration cleanup: cannot list registered checkouts (registry: ${REGISTRY})" >&2
        return 1
    fi

    for record in "${checkouts[@]}"; do
        [ -n "$record" ] || continue
        kind="${record%%$'\t'*}"
        rest="${record#*$'\t'}"
        repo="${rest%%$'\t'*}"
        checkout="${rest#*$'\t'}"
        # clone が無い・git の checkout でない登録先は飛ばす。projects/<name> が無くて
        # git -C がワークスペースに上がったときは、--show-toplevel の一致で見分ける
        # （同じ repo を 2 回処理しない）。ワークスペース自身を飛ばすときは段階の失敗
        # にする（必ず存在する登録先なので、読めないまま成功扱いにしない）。
        if [ ! -d "$checkout" ] \
            || ! toplevel="$(git -C "$checkout" rev-parse --show-toplevel 2>/dev/null)" \
            || ! checkout_phys="$(cd -- "$checkout" 2>/dev/null && pwd -P)" \
            || ! toplevel_phys="$(cd -- "$toplevel" 2>/dev/null && pwd -P)" \
            || [ "$checkout_phys" != "$toplevel_phys" ]; then
            echo "stale worktree registration cleanup: no checkout at ${checkout}; skipping"
            [ "$kind" = "workspace" ] && stage_failed=1
            continue
        fi
        # 登録先のパスにある checkout の origin がその登録先の repo と一致することを、
        # route check（tools.workspace which）と同じ origin の解析で確かめる。別の
        # リポジトリ・origin 未設定の checkout の登録は外さない（AGENTS.md「一覧に
        # 無い origin なら作業を始めない」）。which の stderr は理由が分かるよう
        # そのまま出す。ワークスペース自身で一致しないときは段階の失敗にする
        # （必ず照合できる登録先なので、黙って成功扱いにしない）。
        which_json=""
        which_fields=""
        if which_json="$(cd -- "$SCRIPT_ROOT" \
            && uv run --project tools/devenv --locked --quiet \
                python -m tools.workspace --registry "$REGISTRY" which "$checkout")"; then
            which_fields="$(python3 -c '
import json
import sys

entry = json.load(sys.stdin)
sys.stdout.write(entry["repo"] + "\t" + entry["checkout"])
' <<<"$which_json")" || which_fields=""
        fi
        which_repo="${which_fields%%$'\t'*}"
        which_checkout="${which_fields#*$'\t'}"
        if [ "${which_repo,,}" != "${repo,,}" ] || [ "$which_checkout" != "$checkout_phys" ]; then
            echo "stale worktree registration cleanup: ${checkout} is not a checkout of ${repo}; skipping"
            [ "$kind" = "workspace" ] && stage_failed=1
            continue
        fi
        if ! common_dir="$(git -C "$checkout" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)"; then
            echo "stale worktree registration cleanup: cannot inspect worktree registrations for ${checkout}; skipping"
            [ "$kind" = "workspace" ] && stage_failed=1
            continue
        fi

        for admin in "$common_dir"/worktrees/*; do
            [ -d "$admin" ] && [ ! -L "$admin" ] || continue
            gitdir_file="$admin/gitdir"

            # gitdir を読む。読めない・空・絶対パスでない・/.git で終わらない・
            # /./ ・ /../ ・ // を含む・/. ・ /.. で終わる（正規化されていない）なら、
            # 本体の有無を確かめられないので外さない。
            if [ ! -f "$gitdir_file" ] \
                || ! gitdir_content="$(< "$gitdir_file")" \
                || [ -z "$gitdir_content" ] \
                || [[ "$gitdir_content" != /* ]] \
                || [[ "$gitdir_content" != */.git ]] \
                || [[ "$gitdir_content" == *//* ]] \
                || [[ "$gitdir_content" == */./* || "$gitdir_content" == */../* ]] \
                || [[ "$gitdir_content" == */. || "$gitdir_content" == */.. ]]; then
                echo "kept worktree registration without its directory: ${admin} (repository: ${checkout}): gitdir is unreadable or not a normalized absolute .git path"
                kept=$((kept + 1))
                continue
            fi
            reg_path="${gitdir_content%/.git}"
            if [ -z "$reg_path" ]; then
                echo "kept worktree registration without its directory: ${admin} (repository: ${checkout}): gitdir does not name a worktree path"
                kept=$((kept + 1))
                continue
            fi

            # 本体のある登録はこの段階の対象ではない（出力しない）。
            if [ -e "$reg_path" ] || [ -L "$reg_path" ]; then
                continue
            fi

            # 本体の無い登録。次のどれかに当たれば外さず、最初に当たった理由を出す。
            reason=""
            if [ -e "$admin/agent-studio.json" ] || [ -L "$admin/agent-studio.json" ]; then
                reason="studio worktree"
            elif [ -f "$admin/locked" ] && [[ "$(< "$admin/locked")" == agent-studio:* ]]; then
                reason="studio worktree"
            fi
            if [ -z "$reason" ]; then
                case "$reg_path" in
                    "$tmp_phys"/*) ;;
                    *) reason="registration path is not under ${tmp_phys}" ;;
                esac
            fi
            if [ -z "$reason" ] && { [ -e "$admin/locked" ] || [ -L "$admin/locked" ]; }; then
                reason="worktree is locked"
            fi
            if [ -z "$reason" ]; then
                rel="${reg_path#"$tmp_phys"/}"
                top="${rel%%/*}"
                if [ -e "${tmp_phys}/${top}" ] || [ -L "${tmp_phys}/${top}" ]; then
                    reason="top-level entry still exists: ${tmp_phys}/${top}"
                fi
            fi
            if [ -z "$reason" ]; then
                if ! newer="$(find "$admin" -newermt "@${epoch}" -print -quit 2>/dev/null)"; then
                    reason="cannot verify registration metadata timestamps"
                elif [ -n "$newer" ]; then
                    reason="registration metadata changed after container start"
                fi
            fi
            if [ -n "$reason" ]; then
                echo "kept worktree registration without its directory: ${reg_path} (repository: ${checkout}): ${reason}"
                kept=$((kept + 1))
                continue
            fi

            # コンテナの作り直しで本体が消えた登録。外すのは登録だけで、force・
            # prune・管理側ディレクトリの rm は使わない。
            if [ "$DRY_RUN" = "1" ]; then
                echo "dry-run: would remove stale worktree registration: ${reg_path} (repository: ${checkout})"
                removed=$((removed + 1))
                continue
            fi
            if err="$(git -C "$checkout" worktree remove -- "$reg_path" 2>&1)"; then
                echo "removed stale worktree registration: ${reg_path} (repository: ${checkout})"
                removed=$((removed + 1))
            else
                echo "kept worktree registration without its directory: ${reg_path} (repository: ${checkout}): git worktree remove failed: ${err}" >&2
                kept=$((kept + 1))
                stage_failed=1
            fi
        done
    done

    echo "stale worktree registration cleanup: removed=${removed} kept=${kept}"
    return "$stage_failed"
}

cleanup_yarn_cache() {
    if [ -d "$YARN_CACHE_DIR" ]; then
        # YARN_CACHE_DIR の設定ミスで HOME・その祖先・/ を消さないよう、
        # du や dry-run の表示より前に物理パスで削除先を検査する。
        # コマンド置換は末尾改行を落とすため、NUL 区切りで読み取り、
        # 改行を含むパスでも比較時に切り詰めない。
        local cache_real="" home_real="" reason=""
        if ! IFS= read -r -d '' cache_real < <(readlink -f --zero -- "$YARN_CACHE_DIR") || [ -z "$cache_real" ]; then
            echo "refusing yarn cache cleanup: cannot resolve cache path: ${YARN_CACHE_DIR}" >&2
            return 1
        fi
        if ! IFS= read -r -d '' home_real < <(readlink -f --zero -- "$ACTIVE_HOME") || [ -z "$home_real" ]; then
            echo "refusing yarn cache cleanup: cannot resolve HOME: ${ACTIVE_HOME}" >&2
            return 1
        fi
        if [ "$cache_real" = "/" ]; then
            reason="the cache target is /"
        elif [ "$cache_real" = "$home_real" ]; then
            reason="the cache target is HOME itself"
        else
            case "$home_real" in
                "$cache_real"/*) reason="the cache target is an ancestor of HOME" ;;
            esac
        fi
        if [ -n "$reason" ]; then
            echo "refusing yarn cache cleanup: ${YARN_CACHE_DIR} resolves to ${cache_real}; ${reason} (HOME=${home_real})" >&2
            return 1
        fi

        local size
        size="$(du -sh "$YARN_CACHE_DIR" 2>/dev/null | cut -f1)"
        if [ "$DRY_RUN" = "1" ]; then
            echo "dry-run: would remove yarn cache: ${YARN_CACHE_DIR} (${size:-unknown size})"
            return 0
        fi
        if rm -rf -- "${YARN_CACHE_DIR:?}"; then
            echo "removed yarn cache: ${YARN_CACHE_DIR} (${size:-unknown size})"
        else
            echo "failed to remove yarn cache: ${YARN_CACHE_DIR}" >&2
        fi
    else
        echo "yarn cache cleanup: nothing to remove at ${YARN_CACHE_DIR}"
    fi
}

main() {
    local rc=0
    while [ $# -gt 0 ]; do
        case "$1" in
            --after-create)
                AFTER_CREATE=1
                ;;
            *)
                echo "usage: cleanup-workspace.bash [--after-create]" >&2
                exit 2
                ;;
        esac
        shift
    done
    echo "=== workspace cleanup: $(date -u +%Y-%m-%dT%H:%M:%SZ) (root=${TMP_ROOT}) ==="
    cleanup_pr_review_dirs
    cleanup_orphaned_pr_session_files
    cleanup_review_fix_planning_dirs
    cleanup_stale_tmp_worktree_registrations || rc=1
    cleanup_yarn_cache || rc=1
    return "$rc"
}

main "$@"
