#!/bin/bash
#
# .devcontainer/cleanup-workspace.bash
#
# ディスクを圧迫する一時ファイルを安全に掃除する。
#   - /tmp のディレクトリは次の 4 種類を対象にする。名前や経過日数だけでは削除しない。
#     どれも、下の「/tmp のディレクトリの安全条件」を満たすものだけを消し、満たさないものは
#     理由とパスを報告して残す。
#       pr-review            /tmp/pr-review-* のうち session.json が無く、準備の途中で止まったと
#                            分かる断片（直下が clone した repo/ と空の review-backup/ だけ）
#       review-fix-planning  公式 mktemp のドット区切り（review-fix-planning.*）のみ。
#                            ハイフン区切りの歴史的残骸（-wt / -head.txt 等）は対象外で手動対応
#       muse                 Muse の中間出力（muse-<12 桁の 16 進数>）
#       claude-code          この uid の Claude Code の中間出力（claude-<uid> の中の
#                            <プロジェクト>/<セッション ID> と s/<番号>）
#   - session.json のある /tmp/pr-review-* は helper が作ったセッションとして扱い、保存済み
#     レビューと pinned worktree、または停止確認済みで未着手の失敗セッションを helper が厳密に
#     検証できる場合に限り reaper CLI 経由で削除する。停止確認をこのスクリプトで代行しない。
#   - loose な pr-review-* ファイルは出所を検証できないため、名前に一致しても削除せず保護を報告する。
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
# /tmp のディレクトリの安全条件（Issue #152 共有仕様 §4、Issue #1617。すべて AND で判断する）:
#   1 件ずつ、何も変更しない判定をすべて終えてから消す。dry-run も同じ判定を通り、最後の操作
#   だけを表示に替える。判定のどこかで読めない・確かめられないものがあれば残す。
#   - シンボリックリンクでない
#   - 実行中のプロセスが中を cwd にしておらず、中のファイルも開いていない
#   - 中のすべてのエントリの最後の書き込みから MIN_AGE_DAYS 日たっている
#   session.json のあるセッションはここまでを調べて helper に渡す。ほかは続けて次も確かめる。
#   - 中身を消せないディレクトリ（書き込みか検索の権限が無く、空でない）が中に無い
#   - 中に pr-review のセッション（session.json か review-backup のある pr-review-*）が無い
#   - 中の git を全階層で調べ、studio worktree・locked な worktree が無い
#   - 未コミットの変更が無い（深さ 3 までの .git と、外のリポジトリの linked worktree）
#   - ディレクトリと一緒に消えるリポジトリ（一時 clone）に、remote と refs/pr-review/* の
#     どちらからも辿れない commit が無く、ディレクトリの外にある linked worktree も無い
#   - 外のリポジトリに登録された linked worktree は、登録の管理ディレクトリに書き込めて、外すと
#     参照を失う commit が無く、そのリポジトリが TMP_ROOT の中に無い。消す段階で、先に
#     `git worktree remove --force`（1 回。locked は外さない）で登録を外す。1 つでも外せなければ
#     ディレクトリを残す
#   - 外のリポジトリの main worktree が無い
#   muse と claude-code は、さらに次も確かめる。どちらも、待機中のプロセスは中間出力を cwd にも
#   fd にも持たないことがあるので、agent-tmp-in-use.py がエージェントの記録から調べる。
#   - 動作中の Muse・Claude Code が使うディレクトリでない。どれを使うか特定できないプロセスが
#     あれば、それが使っている可能性のある時刻以降に書き込まれたものも残す
#   - 調べること自体に失敗したら、その種類はすべて残し、終了コードを 1 にする
#   冪等に何度でも実行できる。残したもの・削除したものと件数を必ず出力する。
#
# verify.sh のログ rotation はこのスクリプトの対象外（#150 の責務）。
#
# 環境変数（既定値はコンテナの実運用、テストでは差し替える）:
#   AGENT_WORKSPACE_CLEANUP_TMP_ROOT       上の 4 種類のディレクトリを探し、
#                                  --after-create の登録の外し対象とするルート（既定 /tmp）
#   AGENT_WORKSPACE_CLEANUP_MIN_AGE_DAYS   最後の書き込みからの最小経過日数。0 以下で無効化（既定 1）
#   AGENT_WORKSPACE_CLEANUP_YARN_CACHE_DIR yarn キャッシュのパス（既定 $HOME/.cache/yarn）
#   AGENT_WORKSPACE_CLEANUP_REGISTRY       --after-create で調べる登録先の一覧 projects.toml
#                                  （既定 ${SCRIPT_ROOT}/projects.toml）
#   AGENT_WORKSPACE_CLEANUP_DRY_RUN        1 で実際には削除・git worktree remove をせず
#                                  対象だけ表示する（既定 0）
#   CLAUDE_CONFIG_DIR              別の名前で起動した Claude Code の記録を探す設定ディレクトリ
#                                  （既定 $HOME/.claude）

set -u

# 判定の git status が index を書き直すと最後の書き込みが新しくなり、dry-run の次の実行で
# 「書き込みから日が浅い」として残ってしまう。helper が呼ぶ git にも効かせる。
export GIT_OPTIONAL_LOCKS=0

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
readonly AGENT_TMP_IN_USE="${SCRIPT_ROOT}/.devcontainer/agent-tmp-in-use.py"
readonly REGISTRY="${AGENT_WORKSPACE_CLEANUP_REGISTRY:-${SCRIPT_ROOT}/projects.toml}"
# --after-create が渡されたときだけ main が 1 にする。stale worktree 登録の段階の起動条件。
AFTER_CREATE=0

# 残す理由。judge_* と追加の判定が入れ、sweep_dir と reap_pr_review_session が表示する。
KEEP_REASON=""
# 消す前に外す worktree の物理パス。judge_dir が空にしてから集め、remove_judged_dir が外す。
WORKTREES_TO_RELEASE=()
# read_linked_worktrees の結果。どちらも物理パス。
LINKED_WORKTREES=()
LOCKED_WORKTREES=()
# agent-tmp-in-use.py が出したレコード。
AGENT_DIRS_IN_USE=()

# $2 の物理パスを、$1 という名前の変数に入れる。途中や末尾が無いパス（本体の消えた worktree の
# 登録など）も、ある所までのシンボリックリンクを解決する。コマンド置換は末尾の改行を落とすので使わない。
read_physical_path() {
    IFS= read -r -d '' "$1" < <(readlink -m --zero -- "$2" 2>/dev/null)
}

# $2 以降を引数にした find の出力（NUL 区切り）を、$1 という名前の配列に入れる。
# 読み切れない所が 1 つでもあれば 1 を返す。
find_into() {
    mapfile -d '' -t "$1" < <(find "${@:2}" 2>/dev/null)
    wait "$!"
}

# $1 が $2 と同じか、その中にあれば真を返す。文字列の比較なので、物理パスを渡す。
path_is_inside() {
    [[ "$1" == "$2" || "$1" == "${2%/}"/* ]]
}

# $1 の中を使っている実行中のプロセスがあれば真を返す（cwd と、開いているファイル）。
path_is_in_use() {
    local target link seen=0
    read_physical_path target "$1" || return 0
    while IFS= read -r -d '' link; do
        seen=1
        path_is_inside "$link" "$target" && return 0
    done < <(find /proc/[0-9]*/cwd /proc/[0-9]*/fd -maxdepth 1 -type l -printf '%l\0' 2>/dev/null)
    # 自分の cwd は必ず読めるので、1 件も無いのは調べられなかったとき。使用中とみなす。
    [ "$seen" -eq 0 ]
}

# $1 とその中に、更新日時が $2（epoch 秒）より新しいエントリがあれば 0、無ければ 1、
# 読み切れず無いと言えなければ 2 を返す。
has_entry_newer_than() {
    local read_all=1
    local -a newer=()
    find_into newer "$1" -newermt "@$2" -print0 -quit || read_all=0
    [ "${#newer[@]}" -eq 0 ] || return 0
    [ "$read_all" -eq 1 ] && return 1
    return 2
}

# $1 の中の最後の書き込みから MIN_AGE_DAYS 日たっていれば 0 を返す。MIN_AGE_DAYS <= 0 なら常に 0。
# 残すなら KEEP_REASON を入れて 1 を返す。
dir_is_old_enough() {
    if [ "$MIN_AGE_DAYS" -le 0 ] 2>/dev/null; then
        return 0
    fi
    has_entry_newer_than "$1" "$((EPOCHSECONDS - MIN_AGE_DAYS * 24 * 60 * 60))"
    case $? in
        0) KEEP_REASON="younger than ${MIN_AGE_DAYS}d" ;;
        1) return 0 ;;
        *) KEEP_REASON="cannot read everything inside" ;;
    esac
    return 1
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

# $1（作業ツリー）のリポジトリに登録された linked worktree のパスを LINKED_WORKTREES に、
# そのうち locked のものを LOCKED_WORKTREES に入れる。一覧を読めなければ 1 を返す。
read_linked_worktrees() {
    local field path="" main_seen=0
    local -a fields=()
    LINKED_WORKTREES=()
    LOCKED_WORKTREES=()
    mapfile -d '' -t fields < <(git -C "$1" worktree list --porcelain -z 2>/dev/null)
    wait "$!" || return 1
    for field in "${fields[@]}"; do
        case "$field" in
            "worktree "*)
                # 先頭は必ず main worktree
                if [ "$main_seen" -eq 0 ]; then
                    main_seen=1
                    continue
                fi
                read_physical_path path "${field#worktree }" || return 1
                LINKED_WORKTREES+=("$path")
                ;;
            locked | "locked "*) LOCKED_WORKTREES+=("$path") ;;
        esac
    done
}

# linked worktree $1（物理パス）が、リポジトリの一覧にこのパスで登録されていれば 0、
# いなければ 1、一覧を読めなければ 2 を返す。
worktree_is_registered() {
    local path
    read_linked_worktrees "$1" || return 2
    for path in "${LINKED_WORKTREES[@]}"; do
        [ "$path" = "$1" ] && return 0
    done
    return 1
}

# 登録済み worktree $1（物理パス）を `git worktree remove --force` で撤去する。
# --force は未コミットの変更も消すので、judge_dir が外してよいと判定したものだけを渡す。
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

# ここから judge_* は、消してよければ 0 を返し、残すなら KEEP_REASON に理由を入れて 1 を返す。
# どれも何も変更しない。

# 中身の種類によらない条件。session.json のある pr-review のセッションにも使う。
judge_idle() {
    if [ -L "$1" ]; then
        KEEP_REASON="symbolic link"
        return 1
    fi
    if path_is_in_use "$1"; then
        KEEP_REASON="in use by a running process"
        return 1
    fi
    dir_is_old_enough "$1"
}

# $1 の中（$1 自身を含む）に、中身を消せないディレクトリが無いかを調べる。あると rm や
# git worktree remove がそこで失敗し、ほかの中身だけが消えた途中の状態になる。
# 空のディレクトリは、それ自身の権限によらず消せる。
judge_removable() {
    local read_all=1
    local -a blocked=()
    find_into blocked "$1" -type d \( ! -writable -o ! -executable \) ! -empty -print0 -quit || read_all=0
    if [ "${#blocked[@]}" -gt 0 ]; then
        KEEP_REASON="no permission to remove the contents of: ${blocked[0]}"
        return 1
    fi
    if [ "$read_all" -eq 0 ]; then
        KEEP_REASON="cannot read everything inside"
        return 1
    fi
}

# 保存・停止の確認は helper だけが行えるので、セッションを親ごと消して迂回しない
# （Muse は TMPDIR を自分のディレクトリに向けるので、その中にセッションができる）。
judge_pr_review_sessions_inside() {
    local session marker
    local -a sessions=()
    if ! find_into sessions "$1" -mindepth 1 -name .git -prune -o -type d -name 'pr-review-*' -print0; then
        KEEP_REASON="cannot read everything inside"
        return 1
    fi
    for session in "${sessions[@]}"; do
        for marker in session.json review-backup; do
            if [ -e "$session/$marker" ] || [ -L "$session/$marker" ]; then
                KEEP_REASON="pr-review session inside: ${session}"
                return 1
            fi
        done
    done
}

# 対象のディレクトリと一緒に消えるリポジトリに、そこにしか無い commit が無いかを調べる。
# --all に入る worktree ごとの ref（refs/worktree/* など）は、実行した作業ツリーの分だけなので、
# リポジトリごとではなく、見つけた作業ツリー $1 ごとに呼ぶ。
judge_local_commits() {
    local wt="$1" local_only
    KEEP_REASON="unverifiable git state: ${wt}"
    local_only="$(git -C "$wt" rev-list --max-count=1 \
        --all --reflog --not --remotes --glob='refs/pr-review/*' 2>/dev/null)" || return 1
    if [ -n "$local_only" ]; then
        KEEP_REASON="commit exists only in this repository: ${local_only} in ${wt}"
        return 1
    fi
}

# $1（作業ツリー）のリポジトリの linked worktree が、対象のディレクトリ $2（物理パス）と一緒に
# 消えてよいかを調べる。一覧はどの作業ツリーから見ても同じなので、リポジトリごとに 1 回でよい。
judge_vanishing_worktrees() {
    local wt="$1" root="$2" path
    KEEP_REASON="unverifiable git state: ${wt}"
    read_linked_worktrees "$wt" || return 1
    if [ "${#LOCKED_WORKTREES[@]}" -gt 0 ]; then
        KEEP_REASON="locked worktree: ${LOCKED_WORKTREES[0]}"
        return 1
    fi
    for path in "${LINKED_WORKTREES[@]}"; do
        if ! path_is_inside "$path" "$root"; then
            KEEP_REASON="repository has a worktree outside this directory: ${path}"
            return 1
        fi
    done
}

# 対象のディレクトリの外のリポジトリ（共通ディレクトリ $3）の linked worktree $1（git dir は $2）を
# 外してよいかを調べ、よければ WORKTREES_TO_RELEASE に足す。パスはどれも物理パス。
judge_external_worktree() {
    local wt="$1" gitdir="$2" common="$3" tmp_root lost
    # worktree ごとの ref。外すと HEAD と一緒に消えるので、調べる側に入れ、外した後も残る ref から除く。
    local -a own_refs=('refs/bisect/*' 'refs/worktree/*' 'refs/rewritten/*') reflog=()
    KEEP_REASON="unverifiable git state: ${wt}"
    worktree_is_registered "$wt"
    case $? in
        0) ;;
        # 手で移した・写した worktree。登録は HEAD・reflog とともに元のリポジトリに残るので、
        # 外す操作をせず、ディレクトリと一緒に消す。
        1) return 0 ;;
        *) return 1 ;;
    esac

    # 管理ディレクトリを消し切れないと、git は本体を消した後で登録の解除に失敗する。
    if [ ! -w "$common/worktrees" ]; then
        KEEP_REASON="worktree registration is not writable: ${wt}"
        return 1
    fi
    judge_removable "$gitdir" || return 1

    # 末尾の -- は、作業ツリーに HEAD という名前のファイルがあっても ref として読ませるため。
    mapfile -t reflog < <(git -C "$wt" reflog show --format=%H HEAD -- 2>/dev/null)
    wait "$!" || return 1
    lost="$(git -C "$wt" rev-list --max-count=1 HEAD "${reflog[@]}" "${own_refs[@]/#/--glob=}" \
        --not "${own_refs[@]/#/--exclude=}" --glob='refs/*' -- 2>/dev/null)" || return 1
    if [ -n "$lost" ]; then
        KEEP_REASON="commit is referenced only by this worktree: ${lost} in ${wt}"
        return 1
    fi

    # 別の回収対象の一時 clone に属する worktree を外すと、その clone の判定が変わる。
    read_physical_path tmp_root "$TMP_ROOT" || return 1
    if path_is_inside "$common" "$tmp_root"; then
        KEEP_REASON="worktree of another repository under ${tmp_root}: ${wt}"
        return 1
    fi
    WORKTREES_TO_RELEASE+=("$wt")
}

# 作業ツリー $1（git dir は $2）に未コミットの変更が無いかを調べる。
judge_uncommitted_changes() {
    local wt="$1" gitdir="$2" changes
    local -a files=()
    # --no-checkout の clone は index が無く、status は全ファイルを削除済みと出す。
    # 作業ツリーに何も無ければ、失う変更も無い。
    if [ ! -e "$gitdir/index" ] && [ ! -L "$gitdir/index" ] \
        && find_into files "$wt" -mindepth 1 -maxdepth 1 ! -name .git -print0 \
        && [ "${#files[@]}" -eq 0 ]; then
        return 0
    fi
    KEEP_REASON="unverifiable git state: ${wt}"
    changes="$(git -C "$wt" status --porcelain 2>/dev/null)" || return 1
    if [ -n "$changes" ]; then
        KEEP_REASON="uncommitted changes: ${wt}"
        return 1
    fi
}

# $1 の中の git を全階層で調べ、先に外す worktree を WORKTREES_TO_RELEASE に足す。
judge_git_inside() {
    local dir="$1" root entry depth wt toplevel gitdir common is_external superproject
    local -a git_entries=()
    local -A judged_repositories=()

    KEEP_REASON="cannot read everything inside"
    read_physical_path root "$dir" || return 1
    # 外す worktree の中に別の worktree があるとき、親を先に外すと子の登録を外せなくなる。
    # 深いものから順に調べ、外す順番もそれに合わせる。
    mapfile -d '' -t git_entries < <(
        set -o pipefail
        find "$dir" -mindepth 1 -name .git -printf '%d %p\0' -prune 2>/dev/null | sort -rnz
    )
    wait "$!" || return 1

    for entry in "${git_entries[@]}"; do
        depth="${entry%% *}"
        entry="${entry#* }"
        KEEP_REASON="unverifiable git state: ${entry%/.git}"
        read_physical_path wt "${entry%/.git}" || return 1
        # git は壊れた .git を読み飛ばし、上の階層のリポジトリを答える。
        toplevel="$(git -C "$wt" rev-parse --show-toplevel 2>/dev/null)" \
            && read_physical_path toplevel "$toplevel" \
            && [ "$toplevel" = "$wt" ] || return 1
        gitdir="$(git -C "$wt" rev-parse --path-format=absolute --git-dir 2>/dev/null)" \
            && read_physical_path gitdir "$gitdir" || return 1
        common="$(git -C "$wt" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" \
            && read_physical_path common "$common" || return 1

        if is_studio_worktree "$wt"; then
            KEEP_REASON="studio worktree: ${wt}"
            return 1
        fi
        if [ -e "$gitdir/locked" ] || [ -L "$gitdir/locked" ]; then
            KEEP_REASON="locked worktree: ${wt}"
            return 1
        fi

        is_external=0
        if ! path_is_inside "$common" "$root"; then
            if [ "$gitdir" != "$common" ]; then
                is_external=1
            else
                # 外す worktree の中の submodule のリポジトリは、worktree の管理ディレクトリに
                # あって一緒に消える。親の作業ツリーが無ければ、外のリポジトリの main worktree。
                superproject="$(git -C "$wt" rev-parse --show-superproject-working-tree 2>/dev/null)" || return 1
                if [ -z "$superproject" ]; then
                    KEEP_REASON="main worktree of a repository outside this directory: ${wt}"
                    return 1
                fi
            fi
        fi

        if [ "$depth" -le 3 ] || [ "$is_external" -eq 1 ]; then
            judge_uncommitted_changes "$wt" "$gitdir" || return 1
        fi
        if [ "$is_external" -eq 1 ]; then
            judge_external_worktree "$wt" "$gitdir" "$common" || return 1
            continue
        fi
        judge_local_commits "$wt" || return 1
        if [ -z "${judged_repositories[$common]:-}" ]; then
            judge_vanishing_worktrees "$wt" "$root" || return 1
            judged_repositories[$common]=1
        fi
    done
}

# ディレクトリ $1 を消してよいかを調べる。よければ、先に外す worktree を WORKTREES_TO_RELEASE に入れる。
judge_dir() {
    WORKTREES_TO_RELEASE=()
    judge_idle "$1" && judge_removable "$1" \
        && judge_pr_review_sessions_inside "$1" && judge_git_inside "$1"
}

# pr-review の準備が、clone の後・セッションの記録を書く前に止まった断片かを調べる。
judge_pr_review_fragment() {
    local dir="$1" name
    local -a entries=()
    KEEP_REASON="not a recognized pr-review fragment"
    find_into entries "$dir" -mindepth 1 -maxdepth 1 -print0 || return 1
    [ "${#entries[@]}" -eq 2 ] || return 1
    for name in repo review-backup repo/.git; do
        [ -d "$dir/$name" ] && [ ! -L "$dir/$name" ] || return 1
    done
    find_into entries "$dir/review-backup" -mindepth 1 -print0 || return 1
    [ "${#entries[@]}" -eq 0 ]
}

# judge_dir が消してよいとした直後のディレクトリ $2 を、中の登録済み worktree を外してから消す。
# dry-run では表示だけを行う。$1 はログ用の種類。消せずに残したら 1 を返す。
remove_judged_dir() {
    local kind="$1" dir="$2" wt
    for wt in "${WORKTREES_TO_RELEASE[@]}"; do
        if ! release_registered_worktree "$wt"; then
            echo "skip (failed to release a registered worktree inside): ${dir}"
            return 1
        fi
    done
    if [ "$DRY_RUN" = "1" ]; then
        echo "dry-run: would remove ${kind} debris: ${dir}"
        return 0
    fi
    if ! rm -rf -- "${dir:?}"; then
        echo "skip (failed to remove): ${dir}"
        return 1
    fi
    echo "removed ${kind} debris: ${dir}"
}

# ディレクトリ $3 を調べ、消してよければ消す。消せずに残したら 1 を返す。
# $1 はログ用の種類、$2 はその種類だけの追加の判定をする関数名（judge_* と同じ約束。要らなければ `:`）。
sweep_dir() {
    local kind="$1" judge_extra="$2" dir="$3"
    if ! judge_dir "$dir" || ! "$judge_extra" "$dir"; then
        echo "skip (${KEEP_REASON}): ${dir}"
        return 1
    fi
    remove_judged_dir "$kind" "$dir"
}

# $1・$2 は sweep_dir と同じ。$3 以降は、呼び出し側が未クォート glob を展開して渡したパス。
sweep_dirs() {
    local kind="$1" judge_extra="$2" dir removed=0 skipped=0
    shift 2

    for dir in "$@"; do
        [ -d "$dir" ] || continue
        if sweep_dir "$kind" "$judge_extra" "$dir"; then
            removed=$((removed + 1))
        else
            skipped=$((skipped + 1))
        fi
    done

    echo "${kind} cleanup: removed=${removed} skipped=${skipped}"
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

# session.json のあるセッション $1 を helper に渡す。消せずに残したら 1 を返す。
# 保存・停止の確認と、worktree の登録・ref の後始末は helper が行う。
reap_pr_review_session() {
    local dir="$1" check_error cleanup_output

    if ! judge_idle "$dir"; then
        echo "skip (${KEEP_REASON}): ${dir}"
        return 1
    fi
    if ! check_error="$(python3 "$PR_REVIEW_HELPER" reap-check --allow-failed --state "$dir/session.json" 2>&1)"; then
        echo "skip (unverifiable pr-review session): ${dir}: ${check_error}"
        return 1
    fi
    if [ "$DRY_RUN" = "1" ]; then
        echo "dry-run: would remove pr-review debris: ${dir}"
        return 0
    fi
    if ! cleanup_output="$(python3 "$PR_REVIEW_HELPER" cleanup --strict-reap --allow-failed --state "$dir/session.json" 2>&1)"; then
        echo "skip (helper refused cleanup): ${dir}: ${cleanup_output}" >&2
        return 1
    fi
    echo "removed pr-review debris: ${dir}"
}

cleanup_pr_review_dirs() {
    local dir removed=0 skipped=0
    local -a sweep=()

    for dir in "${TMP_ROOT}"/pr-review-*; do
        [ -d "$dir" ] || continue
        # リンク先の無い session.json も、断片とみなさず helper に任せる。
        if [ -e "$dir/session.json" ] || [ -L "$dir/session.json" ]; then
            sweep=(reap_pr_review_session "$dir")
        else
            sweep=(sweep_dir pr-review judge_pr_review_fragment "$dir")
        fi
        if "${sweep[@]}"; then
            removed=$((removed + 1))
        else
            skipped=$((skipped + 1))
        fi
    done

    echo "pr-review cleanup: removed=${removed} skipped=${skipped}"
}

cleanup_review_fix_planning_dirs() {
    sweep_dirs review-fix-planning : "${TMP_ROOT}"/review-fix-planning.*
}

# 動作中の Muse・Claude Code が $1 を使っていないかを、AGENT_DIRS_IN_USE と比べて調べる。
judge_agent_use() {
    local dir record kind pid since path rest
    KEEP_REASON="cannot resolve its path"
    read_physical_path dir "$1" || return 1
    for record in "${AGENT_DIRS_IN_USE[@]}"; do
        kind="${record%%$'\t'*}"
        rest="${record#*$'\t'}"
        pid="${rest%%$'\t'*}"
        rest="${rest#*$'\t'}"
        if [ "$kind" = "use" ]; then
            path="$rest"
            if path_is_inside "$dir" "$path" || path_is_inside "$path" "$dir"; then
                KEEP_REASON="used by running process ${pid}"
                return 1
            fi
            continue
        fi
        since="${rest%%$'\t'*}"
        rest="${rest#*$'\t'}"
        path="${rest%$'\t'*}"
        path_is_inside "$dir" "$path" || continue
        has_entry_newer_than "$dir" "$since"
        if [ $? -ne 1 ]; then
            KEEP_REASON="cannot identify every directory used by running process ${pid}: ${rest##*$'\t'}"
            return 1
        fi
    done
}

judge_agent_use_unavailable() {
    KEEP_REASON="cannot list the directories used by running processes"
    return 1
}

# $1 はログ用の種類、$2・$3 は agent-tmp-in-use.py の引数。$4 以降のディレクトリのうち、動作中の
# プロセスが使っていないものを消す。使っているものを調べられなければ、すべて残して 1 を返す。
sweep_agent_dirs() {
    local kind="$1" agent="$2" root="$3" judge_extra=judge_agent_use status=0
    shift 3
    AGENT_DIRS_IN_USE=()
    if [ $# -gt 0 ]; then
        mapfile -d '' -t AGENT_DIRS_IN_USE < <(python3 "$AGENT_TMP_IN_USE" "$agent" "$root")
        if ! wait "$!"; then
            judge_extra=judge_agent_use_unavailable
            status=1
        fi
    fi
    sweep_dirs "$kind" "$judge_extra" "$@"
    return "$status"
}

cleanup_muse_dirs() {
    local dir
    local -a dirs=()
    for dir in "${TMP_ROOT}"/muse-*; do
        [[ "${dir##*/}" =~ ^muse-[0-9a-f]{12}$ ]] && dirs+=("$dir")
    done
    sweep_agent_dirs muse muse "$TMP_ROOT" "${dirs[@]}"
}

cleanup_claude_code_dirs() {
    local root dir
    local -a dirs=()
    root="${TMP_ROOT}/claude-$(id -u)"
    if [ ! -L "$root" ]; then
        for dir in "$root"/-*/* "$root"/s/*; do
            [ ! -L "${dir%/*}" ] || continue
            [[ "${dir#"$root"/}" =~ ^(-[^/]*/[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}|s/[0-9]+)$ ]] && dirs+=("$dir")
        done
    fi
    sweep_agent_dirs claude-code claude "$root" "${dirs[@]}"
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
    cleanup_muse_dirs || rc=1
    cleanup_claude_code_dirs || rc=1
    cleanup_stale_tmp_worktree_registrations || rc=1
    cleanup_yarn_cache || rc=1
    return "$rc"
}

main "$@"
