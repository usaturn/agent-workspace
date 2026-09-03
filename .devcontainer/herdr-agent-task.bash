#!/bin/bash
# herdr Agents 向け task title / state reporter
# pane メタデータに $task トークンと state label を投稿する。
# HERDR_AGENT_TASK_DRY_RUN=1 のときは投稿せず TSV を stdout に出す。
#
# Herdr の agent 種別と agent_status は Herdr 自身の自動判定に任せる。
# report-agent（lifecycle authority の奪取）は使わない。

set -euo pipefail

readonly SOURCE_ID="maatlog-agent-task"
readonly TOKEN_NAME="task"
readonly EXIT_USAGE=64

TTL_MS="${HERDR_AGENT_TASK_TTL_MS:-86400000}"
TITLE_MAX_LEN="${HERDR_AGENT_TASK_TITLE_MAX_LEN:-36}"
HERDR_BIN="${HERDR_BIN:-herdr}"

# truncate は文字数で行う。素の C ロケールでは ${#var} がバイト数になり、
# 日本語のタスク名が途中で壊れる。候補ロケールを実際に試して確認する。
ensure_utf8_locale() {
    local probe="あ"
    if [ "${#probe}" -eq 1 ]; then
        return 0
    fi
    local candidate
    for candidate in C.UTF-8 C.utf8 en_US.UTF-8 en_US.utf8; do
        export LC_ALL="$candidate"
        probe="あ"
        if [ "${#probe}" -eq 1 ]; then
            return 0
        fi
    done
    unset LC_ALL
    return 0
}

usage() {
    cat >&2 <<'USAGE'
Usage:
  herdr-agent-task set <title> [--state <state>] [--pane <pane-id>]
  herdr-agent-task clear [--pane <pane-id>]
  herdr-agent-task show [--pane <pane-id>]

States: working (default) | waiting | reviewing | completed | idle
  attention は指定できない。ユーザ入力待ちは Herdr が blocked として自動検出する。

Pane id defaults to $HERDR_PANE_ID.
USAGE
}

die_usage() {
    printf 'herdr-agent-task: %s\n' "$1" >&2
    usage
    exit "$EXIT_USAGE"
}

truncate_title() {
    local title="$1" max="$2"
    if ! [[ "$max" =~ ^[0-9]+$ ]] || [ "$max" -lt 2 ]; then
        printf '%s' "$title"
        return 0
    fi
    if [ "${#title}" -le "$max" ]; then
        printf '%s' "$title"
        return 0
    fi
    printf '%s…' "${title:0:$((max - 1))}"
}

resolve_pane() {
    local pane="${1:-}"
    if [ -n "$pane" ]; then
        printf '%s' "$pane"
        return 0
    fi
    if [ -n "${HERDR_PANE_ID:-}" ]; then
        printf '%s' "$HERDR_PANE_ID"
        return 0
    fi
    return 1
}

emit_tsv() {
    local pane="$1"
    shift
    local field
    for field in "$@"; do
        printf '%s\t%s\n' "$pane" "$field"
    done
}

# stdout: state_label lines and/or clear_state_labels marker via nameref arrays is messy in bash;
# instead print TSV fragments to stdout when DRY_RUN, or collect args.
validate_state() {
    case "$1" in
        working|waiting|reviewing|completed|idle) return 0 ;;
        attention)
            die_usage "attention cannot be set manually; Herdr detects blocked automatically"
            ;;
        *)
            die_usage "unknown state: $1"
            ;;
    esac
}

state_to_ops() {
    # prints lines: state_label<TAB>STATUS=TEXT  OR  clear_state_labels
    # 呼び出し前に validate_state 済みであること
    case "$1" in
        working)
            printf 'state_label\tworking=Working\n'
            ;;
        waiting)
            printf 'state_label\tworking=Waiting\n'
            ;;
        reviewing)
            printf 'state_label\tworking=Reviewing\n'
            ;;
        completed)
            printf 'state_label\tidle=Completed\n'
            ;;
        idle)
            printf 'clear_state_labels\n'
            ;;
    esac
}

cmd_set() {
    local title="" state="working" pane_arg=""
    while [ "$#" -gt 0 ]; do
        case "$1" in
            --state)
                [ "$#" -ge 2 ] || die_usage "--state requires a value"
                state="$2"
                shift 2
                ;;
            --pane)
                [ "$#" -ge 2 ] || die_usage "--pane requires a value"
                pane_arg="$2"
                shift 2
                ;;
            --*)
                die_usage "unknown option: $1"
                ;;
            *)
                if [ -n "$title" ]; then
                    die_usage "unexpected argument: $1"
                fi
                title="$1"
                shift
                ;;
        esac
    done
    [ -n "$title" ] || die_usage "set requires a title"
    validate_state "$state"

    local pane
    pane="$(resolve_pane "$pane_arg")" || die_usage "pane id required (--pane or \$HERDR_PANE_ID)"

    ensure_utf8_locale
    title="$(truncate_title "$title" "$TITLE_MAX_LEN")"

    local -a ops=()
    local line kind value
    while IFS= read -r line; do
        [ -n "$line" ] || continue
        kind="${line%%$'\t'*}"
        if [ "$kind" = "clear_state_labels" ]; then
            ops+=("clear_state_labels")
        else
            value="${line#*$'\t'}"
            ops+=("state_label:$value")
        fi
    done < <(state_to_ops "$state")

    if [ "${HERDR_AGENT_TASK_DRY_RUN:-}" = "1" ]; then
        emit_tsv "$pane" "source	${SOURCE_ID}" "ttl_ms	${TTL_MS}" "token	${TOKEN_NAME}	${title}"
        local op
        for op in "${ops[@]}"; do
            case "$op" in
                clear_state_labels)
                    emit_tsv "$pane" "clear_state_labels"
                    ;;
                state_label:*)
                    emit_tsv "$pane" "state_label	${op#state_label:}"
                    ;;
            esac
        done
        return 0
    fi

    if ! command -v "$HERDR_BIN" >/dev/null 2>&1; then
        return 0
    fi

    local -a args=(
        pane report-metadata "$pane"
        --source "$SOURCE_ID"
        --ttl-ms "$TTL_MS"
        --token "${TOKEN_NAME}=${title}"
    )
    local op
    for op in "${ops[@]}"; do
        case "$op" in
            clear_state_labels)
                args+=(--clear-state-labels)
                ;;
            state_label:*)
                args+=(--state-label "${op#state_label:}")
                ;;
        esac
    done
    "$HERDR_BIN" "${args[@]}" >/dev/null
}

cmd_clear() {
    local pane_arg=""
    while [ "$#" -gt 0 ]; do
        case "$1" in
            --pane)
                [ "$#" -ge 2 ] || die_usage "--pane requires a value"
                pane_arg="$2"
                shift 2
                ;;
            --*)
                die_usage "unknown option: $1"
                ;;
            *)
                die_usage "unexpected argument: $1"
                ;;
        esac
    done

    local pane
    pane="$(resolve_pane "$pane_arg")" || die_usage "pane id required (--pane or \$HERDR_PANE_ID)"

    if [ "${HERDR_AGENT_TASK_DRY_RUN:-}" = "1" ]; then
        emit_tsv "$pane" "source	${SOURCE_ID}" "clear_token	${TOKEN_NAME}" "clear_state_labels"
        return 0
    fi

    if ! command -v "$HERDR_BIN" >/dev/null 2>&1; then
        return 0
    fi

    "$HERDR_BIN" pane report-metadata "$pane" \
        --source "$SOURCE_ID" \
        --clear-token "$TOKEN_NAME" \
        --clear-state-labels \
        >/dev/null
}

cmd_show() {
    local pane_arg=""
    while [ "$#" -gt 0 ]; do
        case "$1" in
            --pane)
                [ "$#" -ge 2 ] || die_usage "--pane requires a value"
                pane_arg="$2"
                shift 2
                ;;
            --*)
                die_usage "unknown option: $1"
                ;;
            *)
                die_usage "unexpected argument: $1"
                ;;
        esac
    done

    local pane
    pane="$(resolve_pane "$pane_arg")" || die_usage "pane id required (--pane or \$HERDR_PANE_ID)"

    if [ "${HERDR_AGENT_TASK_DRY_RUN:-}" = "1" ]; then
        emit_tsv "$pane" "show"
        return 0
    fi

    if ! command -v "$HERDR_BIN" >/dev/null 2>&1; then
        return 0
    fi

    "$HERDR_BIN" pane get "$pane"
}

ensure_utf8_locale

if [ "$#" -lt 1 ]; then
    die_usage "subcommand required"
fi

sub="$1"
shift
case "$sub" in
    set) cmd_set "$@" ;;
    clear) cmd_clear "$@" ;;
    show) cmd_show "$@" ;;
    -h|--help|help) usage; exit 0 ;;
    *) die_usage "unknown subcommand: $sub" ;;
esac
