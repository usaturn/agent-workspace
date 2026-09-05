#!/bin/bash
#
# .devcontainer/cleanup-workspace.bash
#
# ディスクを圧迫する使い捨て debris を安全に掃除する（Issue #146）。
#   - /tmp/pr-review-* の残骸（pr-review スキルが作る使い捨てレビュー用ディレクトリ。
#     スキル自身は worktree・session state を自動削除しないため、
#     `git worktree remove` 済みで中身だけ残ったディレクトリが溜まる）
#   - yarn キャッシュ（#147 で npm に一本化したため不要）
#
# 安全条件（Issue #152 共有仕様 §4。すべて AND で判断する）:
#   - git worktree として登録済みの作業ツリーを含むものは削除しない
#   - 未コミット変更のある git 作業ツリーを含むものは削除しない
#   - 使用中（プロセスの cwd）と判定できるものは削除しない
#   - 経過日数のみを削除条件にしない
#   - 冪等に何度でも実行できる。削除した対象と件数を必ず出力する
#
# verify.sh のログ rotation はこのスクリプトの対象外（#150 の責務）。
#
# 環境変数（既定値はコンテナの実運用、テストでは差し替える）:
#   MAATLOG_CLEANUP_TMP_ROOT       pr-review-* を探すルート（既定 /tmp）
#   MAATLOG_CLEANUP_MIN_AGE_DAYS   最終更新からの最小経過日数。0 以下で無効化（既定 1）
#   MAATLOG_CLEANUP_YARN_CACHE_DIR yarn キャッシュのパス（既定 $HOME/.cache/yarn）
#   MAATLOG_CLEANUP_DRY_RUN        1 で実際には削除せず対象だけ表示する（既定 0）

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

# $1 配下に、登録済みまたは未コミット変更のある git 作業ツリーがあれば真を返す
# （＝削除してはいけない）。git 状態を確認できない場合も安全側に倒して真を返す。
git_worktree_blocks_removal() {
    local dir="$1" git_entry gitdir real_gitdir registered_paths wp real_wp
    while IFS= read -r -d '' git_entry; do
        gitdir="$(dirname "$git_entry")"

        if ! git -C "$gitdir" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
            # 壊れた/判定不能な git 状態は安全側に倒して削除しない。
            return 0
        fi

        real_gitdir="$(cd "$gitdir" && pwd -P)"
        registered_paths="$(git -C "$gitdir" worktree list --porcelain 2>/dev/null | awk '/^worktree /{ $1=""; sub(/^ /, ""); print }')"
        while IFS= read -r wp; do
            [ -n "$wp" ] || continue
            real_wp="$(cd "$wp" 2>/dev/null && pwd -P)" || continue
            if [ "$real_wp" = "$real_gitdir" ]; then
                return 0 # 登録済み worktree -> 削除しない
            fi
        done <<<"$registered_paths"

        if [ -n "$(git -C "$gitdir" status --porcelain 2>/dev/null)" ]; then
            return 0 # 未コミット変更あり -> 削除しない
        fi
    done < <(find "$dir" -mindepth 1 -maxdepth 3 -name .git -print0 2>/dev/null)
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

cleanup_pr_review_dirs() {
    local removed=0 skipped=0 dir

    for dir in "${TMP_ROOT}"/pr-review-*; do
        [ -d "$dir" ] || continue

        if path_is_in_use "$dir"; then
            echo "skip (in use by a running process): ${dir}"
            skipped=$((skipped + 1))
            continue
        fi

        if git_worktree_blocks_removal "$dir"; then
            echo "skip (registered or dirty git worktree inside): ${dir}"
            skipped=$((skipped + 1))
            continue
        fi

        if ! dir_is_old_enough "$dir"; then
            echo "skip (younger than ${MIN_AGE_DAYS}d): ${dir}"
            skipped=$((skipped + 1))
            continue
        fi

        if [ "$DRY_RUN" = "1" ]; then
            echo "dry-run: would remove pr-review debris: ${dir}"
            removed=$((removed + 1))
            continue
        fi

        if rm -rf -- "$dir"; then
            echo "removed pr-review debris: ${dir}"
            removed=$((removed + 1))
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
