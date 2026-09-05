#!/bin/bash
#
# .devcontainer/cleanup-workspace.bash
#
# ディスクを圧迫する使い捨て debris を安全に掃除する（Issue #146）。
#   - /tmp/pr-review-* の残骸（pr-review スキルが `worktree` サブディレクトリに
#     git worktree を作り、レビュー終了後も worktree・session state を自動削除
#     しないために溜まる。したがって残骸の大半は「登録されたままの worktree」で、
#     単純な rm -rf は git 側の worktree 登録と不整合を起こすため使えない）
#   - yarn キャッシュ（#147 で npm に一本化したため不要）
#
# 安全条件（Issue #152 共有仕様 §4。すべて AND で判断する）:
#   - 未コミット変更のある git 作業ツリーを含むものは削除しない
#   - 使用中（プロセスの cwd）と判定できるものは削除しない
#   - 経過日数のみを削除条件にしない
#   - 冪等に何度でも実行できる。削除した対象と件数を必ず出力する
#   - git worktree として登録済みのものは、上記の安全条件を満たす場合に限り
#     `git worktree remove --force`（1 回。locked worktree は外さない）で
#     git 管理と整合させて撤去する。submodule を update --init した worktree は
#     --force 無しでは `working trees containing submodules cannot be moved or
#     removed` で失敗するため。--force は dirty も消すので、status --porcelain が
#     取得できて空のときにだけ呼ぶ。status 失敗は判定不能として残す。
#     撤去後に残った親ディレクトリ（session.json 等）を削除する
#   - 同じ PR 番号の pr-review-<PR>-* ディレクトリが他に 1 つも残っていない
#     場合に限り、対になる loose なセッション状態（pr-review-<PR>-*.patch /
#     *session.env 等、/tmp 直下に置かれるもの）も、ディレクトリと同じ
#     MIN_AGE_DAYS を満たすものだけ削除する。1 つでも残っていれば、
#     他インスタンスがまだ参照し得るため一切触らない
#
# verify.sh のログ rotation はこのスクリプトの対象外（#150 の責務）。
#
# 環境変数（既定値はコンテナの実運用、テストでは差し替える）:
#   MAATLOG_CLEANUP_TMP_ROOT       pr-review-* を探すルート（既定 /tmp）
#   MAATLOG_CLEANUP_MIN_AGE_DAYS   最終更新からの最小経過日数。0 以下で無効化（既定 1）
#   MAATLOG_CLEANUP_YARN_CACHE_DIR yarn キャッシュのパス（既定 $HOME/.cache/yarn）
#   MAATLOG_CLEANUP_DRY_RUN        1 で実際には削除・git worktree remove をせず
#                                  対象だけ表示する（既定 0）

set -u

readonly TMP_ROOT="${MAATLOG_CLEANUP_TMP_ROOT:-/tmp}"
readonly MIN_AGE_DAYS="${MAATLOG_CLEANUP_MIN_AGE_DAYS:-1}"
readonly YARN_CACHE_DIR="${MAATLOG_CLEANUP_YARN_CACHE_DIR:-${HOME:-/root}/.cache/yarn}"
readonly DRY_RUN="${MAATLOG_CLEANUP_DRY_RUN:-0}"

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

# $1 配下に見つかった git 作業ツリーをすべて検査する。
#   - git 状態が判定不能、または未コミット変更がある -> 1 を返す（呼び出し元は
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

# $1 = 削除した（または dry-run で削除対象とした）pr-review-<PR>-<rand> ディレクトリ。
# 同じ PR 番号のディレクトリが他に 1 つも残っていなければ、対になる可能性のある
# loose なセッション状態ファイル（例: pr-review-<PR>-diff.patch,
# pr-review-<PR>-session.env）のうち MIN_AGE_DAYS を満たすものも削除する。
# 1 つでも残っていれば、その残存インスタンスがまだ参照しているかもしれないため一切触らない。
cleanup_orphaned_pr_session_files() {
    local removed_dir="$1" base pr_number remaining loose

    base="$(basename "$removed_dir")"
    case "$base" in
        pr-review-*-*) : ;;
        *) return 0 ;;
    esac
    pr_number="${base#pr-review-}"
    pr_number="${pr_number%%-*}"
    case "$pr_number" in
        '' | *[!0-9]*) return 0 ;; # PR 番号が数字だけと確認できない場合は対象外
    esac

    for remaining in "${TMP_ROOT}/pr-review-${pr_number}-"*; do
        [ -d "$remaining" ] || continue
        [ "$remaining" = "$removed_dir" ] && continue
        return 0 # 他のインスタンスが残っている -> loose ファイルには触れない
    done

    for loose in "${TMP_ROOT}/pr-review-${pr_number}-"*; do
        [ -f "$loose" ] || continue
        dir_is_old_enough "$loose" || continue
        if [ "$DRY_RUN" = "1" ]; then
            echo "dry-run: would remove orphaned session file: ${loose}"
            continue
        fi
        if rm -f -- "$loose"; then
            echo "removed orphaned session file: ${loose}"
        else
            echo "failed to remove orphaned session file: ${loose}" >&2
        fi
    done
}

cleanup_pr_review_dirs() {
    local removed=0 skipped=0 dir

    for dir in "${TMP_ROOT}"/pr-review-*; do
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

        # 上のステップで登録済み worktree はすべて git worktree remove 済み
        # （dry-run なら未実施）。残りは非 git な debris のみのはずなので、
        # 親ディレクトリごとまとめて削除する。
        if [ "$DRY_RUN" = "1" ]; then
            echo "dry-run: would remove pr-review debris: ${dir}"
            removed=$((removed + 1))
            cleanup_orphaned_pr_session_files "$dir"
            continue
        fi

        if rm -rf -- "$dir"; then
            echo "removed pr-review debris: ${dir}"
            removed=$((removed + 1))
            cleanup_orphaned_pr_session_files "$dir"
        else
            echo "failed to remove: ${dir}" >&2
            skipped=$((skipped + 1))
        fi
    done

    echo "pr-review cleanup: removed=${removed} skipped=${skipped}"
}

cleanup_yarn_cache() {
    if [ -d "$YARN_CACHE_DIR" ]; then
        local size
        size="$(du -sh "$YARN_CACHE_DIR" 2>/dev/null | cut -f1)"
        if [ "$DRY_RUN" = "1" ]; then
            echo "dry-run: would remove yarn cache: ${YARN_CACHE_DIR} (${size:-unknown size})"
            return 0
        fi
        if rm -rf -- "$YARN_CACHE_DIR"; then
            echo "removed yarn cache: ${YARN_CACHE_DIR} (${size:-unknown size})"
        else
            echo "failed to remove yarn cache: ${YARN_CACHE_DIR}" >&2
        fi
    else
        echo "yarn cache cleanup: nothing to remove at ${YARN_CACHE_DIR}"
    fi
}

main() {
    echo "=== workspace cleanup: $(date -u +%Y-%m-%dT%H:%M:%SZ) (root=${TMP_ROOT}) ==="
    cleanup_pr_review_dirs
    cleanup_yarn_cache
}

main "$@"
