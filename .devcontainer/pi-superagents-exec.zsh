#
# pi-superagents のランチャー別 model tier 設定を Pi に見せるための共通ヘルパ。
#
# pi-superagents は設定を os.homedir()/.pi/agent/extensions/subagent/config.json
# から読む。このパスは拡張のソースに直接書かれており、環境変数による override が
# 無い。そこで bwrap の mount namespace を使い、ランチャー固有のディレクトリを
# その共有パスへプロセスツリー単位で重ねる。
#
#   - HOME を変えないので git / ssh の設定の見え方には影響しない
#   - 共有ファイルをコピー・上書きしないので、同時起動でも競合しない
#   - mount namespace はプロセスツリー固有なので、別ランチャーからは見えない
#   - 子 Pi は namespace を継承するので、親子で同じ tier を見る
#
# ただし bwrap は no_new_privs を立てるため、このヘルパ経由で起動した Pi の
# 配下では sudo / su などの setuid バイナリが使えない。
#
# tier config の bind 先は必ず HOME から組み立てる。PI_CODING_AGENT_DIR は Pi 本体の設定
# ディレクトリを移すだけで、拡張の読み先は動かないため、ここで使うと bind 先が
# 実際の読み先とずれる。
#
# 前提が欠けたときは共有 config へ暗黙にフォールバックせず、起動を止める。
# 黙って落ちると tier が警告なく混線するため。tier のモデルも、起動の前に子 Pi と
# 同じ材料で解決できるかを確かめる（pi_superagents_require_tier_models）。子 Pi は
# 解決できないと警告だけを出して別の provider のモデルで動き、成功として終わるため。
# 子 Pi の中でも、拡張（pi-superagents-tier-guard.ts）が同じ解決を確かめて止める。
# --repair-opendesign-go-reasoning を付けると、tier のモデルを確かめる前に OpenDesign Go の
# 推論拡張を確認する。不足があれば、読み込んだヘルパの checkout、または setup が記録した
# 配置元（ダイジェストが一致する場合）から修復する。現在この指定を使うランチャーはない（#1591）。
#
# PI_SUPERAGENTS_LAUNCHER_DRY_RUN=1 のときは exec せず、実行予定の argv を
# 1 行 1 要素で出力する。テスト用。auth.json の読み取りと tier の確認はしない。
#

typeset -g _pi_superagents_helper_dir="${${(%):-%x}:A:h}"

# OpenDesign Go の推論拡張専用。import なし・同期の factory・型注釈の除去だけで動く
# 書き方を前提にする（Pi が一般に受け付ける拡張を検査するものではない）。
pi_opendesign_go_reasoning_loads() {
    node --input-type=module -e '
import { pathToFileURL } from "node:url";
const mod = await import(pathToFileURL(process.argv[1]).href);
if (typeof mod.default !== "function") process.exit(1);
let registered = 0;
mod.default({ on(name, handler) { if (name === "before_provider_request" && typeof handler === "function") registered += 1; } });
process.exit(registered > 0 ? 0 : 1);
' "$1" >/dev/null 2>&1
}

# 引数: <tier 設定> <拡張の絶対パス>。子 Pi の cwd に依存する相対パスは一致としない。
pi_superagents_config_lists_extension() {
    node --input-type=module -e '
import { readFileSync } from "node:fs";
import path from "node:path";
const [configPath, home, target] = process.argv.slice(1);
try {
    const extensions = JSON.parse(readFileSync(configPath, "utf8"))?.superagents?.extensions;
    if (!Array.isArray(extensions) || !extensions.some(entry => {
        if (typeof entry !== "string") return false;
        const expanded = entry.startsWith("~/") ? path.join(home, entry.slice(2)) : entry;
        return path.isAbsolute(expanded) && path.resolve(expanded) === path.resolve(target);
    })) process.exit(1);
} catch { process.exit(1); }
' "$1" "${HOME}" "$2" >/dev/null 2>&1
}

# 修復で実行・配置するファイルを、相対パスと内容の両方で照合する。
pi_superagents_repair_digest() {
    local digest
    digest="$(node -e '
const { createHash } = require("node:crypto");
const { lstatSync, readdirSync, readFileSync } = require("node:fs");
const path = require("node:path");
const root = process.argv[1];
const tierDir = ".devcontainer/pi-superagents";
try {
    // setup は自分の物理パスを基準に材料を読む。ディレクトリの symlink も辿らない。
    for (const dir of ["scripts", ".devcontainer", tierDir]) {
        if (!lstatSync(path.join(root, dir)).isDirectory()) process.exit(1);
    }
    const tiers = readdirSync(path.join(root, tierDir))
        .filter(name => !name.startsWith(".") && name.endsWith(".json"))
        .sort();
    if (tiers.length === 0) process.exit(1);
    const files = [
        "scripts/setup_pi_superagents.zsh",
        "scripts/setup_pi_opendesign_go.zsh",
        ".devcontainer/pi-superagents-exec.zsh",
        ".devcontainer/pi-superagents-tier-guard.ts",
        ".devcontainer/pi-opendesign-go-reasoning.ts",
        ...tiers.map(name => `${tierDir}/${name}`),
    ];
    const hash = createHash("sha256");
    for (const relative of files) {
        const file = path.join(root, relative);
        if (!lstatSync(file).isFile()) process.exit(1);
        const content = readFileSync(file);
        // パス・内容ともバイト長を先に入れ、ファイル名や内容で境界を変えられないようにする。
        hash.update(`${Buffer.byteLength(relative)}:`).update(relative);
        hash.update(`${content.length}:`).update(content);
    }
    console.log(hash.digest("hex"));
} catch {
    process.exit(1);
}
' -- "$1" 2>/dev/null)" || return 1
    [[ "${digest}" =~ '^[0-9a-f]{64}$' ]] || return 1
    print -r -- "${digest}"
}

pi_superagents_write_source_record() (
    local root="${1:A}" digest temp
    local target="${HOME}/.local/bin/pi-superagents-source.json"
    digest="$(pi_superagents_repair_digest "${root}")" || return 1
    temp="$(mktemp -- "${target}.XXXXXX")" || return 1
    trap 'rm -f -- "${temp:?}"' EXIT
    node -e '
const [root, digest] = process.argv.slice(1);
console.log(JSON.stringify({ root, digest }));
' -- "${root}" "${digest}" > "${temp}" || return 1
    mv -fT -- "${temp}" "${target}"
)

# 呼び出し側は local -a reply を宣言しておく。
pi_superagents_read_source_record() {
    local record
    reply=()
    record="$(node -e '
const { readFileSync, statSync } = require("node:fs");
const { isAbsolute } = require("node:path");
const file = process.argv[1];
try {
    if (!statSync(file).isFile()) process.exit(1);
    const record = JSON.parse(readFileSync(file, "utf8"));
    const { root, digest } = record;
    if (Object.keys(record).length !== 2 || typeof root !== "string" || !isAbsolute(root) || root.includes("\0") ||
        typeof digest !== "string" || !/^[0-9a-f]{64}$/.test(digest)) process.exit(1);
    process.stdout.write(`${root}\n${digest}`);
} catch {
    process.exit(1);
}
' -- "${HOME}/.local/bin/pi-superagents-source.json" 2>/dev/null)" || return 1
    # 最後の改行で区切る。root に空白や改行があってもそのまま返す。
    reply=("${record%$'\n'*}" "${record##*$'\n'}")
}

pi_openai_codex_require_oauth() {
    local agent_dir="${PI_CODING_AGENT_DIR:-${HOME}/.pi/agent}"
    if [[ "${agent_dir}" == "~" ]]; then
        agent_dir="${HOME}"
    elif [[ "${agent_dir}" == "~/"* ]]; then
        agent_dir="${HOME}/${agent_dir#'~/'}"
    fi
    local auth_file="${agent_dir}/auth.json"

    if [[ -f "${auth_file}" ]] && node -e '
const fs = require("node:fs");
let credential;
try {
    credential = JSON.parse(fs.readFileSync(process.argv[1], "utf8"))["openai-codex"];
} catch {
    process.exit(1);
}
process.exit(credential?.type === "oauth" &&
    typeof credential.access === "string" && credential.access.length > 0 &&
    typeof credential.refresh === "string" && credential.refresh.length > 0 &&
    typeof credential.expires === "number" ? 0 : 1);
' "${auth_file}" >/dev/null 2>&1; then
        return 0
    fi

    print -ru2 -- "OpenAI Codex OAuth authentication is not configured."
    print -ru2 -- ""
    print -ru2 -- "Run:"
    print -ru2 -- "  pi"
    print -ru2 -- ""
    print -ru2 -- "and execute:"
    print -ru2 -- "  /login openai-codex"
    return 1
}

pi_xai_require_oauth() {
    local agent_dir="${PI_CODING_AGENT_DIR:-${HOME}/.pi/agent}"
    if [[ "${agent_dir}" == "~" ]]; then
        agent_dir="${HOME}"
    elif [[ "${agent_dir}" == "~/"* ]]; then
        agent_dir="${HOME}/${agent_dir#'~/'}"
    fi
    local auth_file="${agent_dir}/auth.json"

    if [[ -f "${auth_file}" ]] && node -e '
const fs = require("node:fs");
let credential;
try {
    credential = JSON.parse(fs.readFileSync(process.argv[1], "utf8"))["xai"];
} catch {
    process.exit(1);
}
process.exit(credential?.type === "oauth" &&
    typeof credential.access === "string" && credential.access.length > 0 &&
    typeof credential.refresh === "string" && credential.refresh.length > 0 &&
    typeof credential.expires === "number" ? 0 : 1);
' "${auth_file}" >/dev/null 2>&1; then
        return 0
    fi

    print -ru2 -- "xAI subscription authentication is not configured."
    print -ru2 -- ""
    print -ru2 -- "Run:"
    print -ru2 -- "  pi"
    print -ru2 -- ""
    print -ru2 -- "and execute:"
    print -ru2 -- "  /login xai"
    print -ru2 -- ""
    print -ru2 -- "Then sign in with:"
    print -ru2 -- "  SuperGrok or X Premium"
    return 1
}

# Vertex ランチャーの一覧と、起動前に bundled catalog で確かめる exact model ID は
# ここだけで定義する。ID は親 Pi の --model と、.devcontainer/pi-superagents/<launcher>.json
# の tier が使う google-vertex のモデルに合わせる。Vertex ランチャーなら ID を reply に
# 入れて 0 を返し、それ以外は 1 を返す。呼び出し側は local -a reply を宣言しておく。
pi_google_vertex_models() {
    case "$1" in
        pigemf) reply=(gemini-3.8-flash) ;;
        pigemp) reply=(gemini-3.8-flash gemini-3.1-pro-preview) ;;
        *) return 1 ;;
    esac
}

# メタデータだけを読む。Pi CLI / provider availability API は認証を調べるため
# 使わない。npm で配置された Pi の実体から bundled catalog を探す。
pi_google_vertex_require_models() {
    local launcher="$1"
    local -a reply
    pi_google_vertex_models "${launcher}" || return 1
    if ! node -e '
const fs = require("node:fs");
const path = require("node:path");
try {
    let dir = path.dirname(fs.realpathSync(process.argv[1]));
    let catalog;
    while (true) {
        const file = path.join(dir, "node_modules/@earendil-works/pi-ai/dist/providers/data/google-vertex.json");
        if (fs.existsSync(file)) {
            catalog = JSON.parse(fs.readFileSync(file, "utf8"))["google-vertex"];
            break;
        }
        const parent = path.dirname(dir);
        if (parent === dir) throw new Error();
        dir = parent;
    }
    for (const id of process.argv.slice(2)) {
        const model = catalog?.[`chat:${id}`];
        if (model?.id !== id || model.provider !== "google-vertex" || model.api !== "google-vertex") {
            throw new Error();
        }
    }
} catch {
    process.exit(1);
}
' "$(command -v pi)" "${reply[@]}" >/dev/null 2>&1; then
        print -ru2 -- "[${launcher}] ERROR: Vertex model catalog が無いか、必要な exact model ID がありません。Pi を更新してください。"
        return 1
    fi
}

# auth.json は設定としてだけ読む。credential の検証、!command の実行、ADC の
# 探索はしない。出力は呼び出し元が変数に取り込み、pipe FD で bwrap に渡す。
pi_google_vertex_auth_overlay() {
    node -e '
const fs = require("node:fs");
try {
    let auth = {};
    try {
        auth = JSON.parse(fs.readFileSync(process.argv[1], "utf8").replace(/^\uFEFF/, ""));
    } catch (error) {
        if (error.code !== "ENOENT") throw error;
        // bwrap は存在しない mount 先を host に空ファイルとして作る。そのままだと
        // 次の素の Pi が JSON を読めないため、未作成時だけ空の設定を一括で置く。
        // link は既存ファイルを置き換えず、同時起動でも先に作られた設定を尊重する。
        const path = require("node:path");
        const dir = path.dirname(process.argv[1]);
        fs.mkdirSync(dir, { recursive: true });
        const staging = fs.mkdtempSync(path.join(dir, ".pi-vertex-mount-"));
        try {
            const empty = path.join(staging, "auth.json");
            fs.writeFileSync(empty, "{}\n", { mode: 0o600 });
            try {
                fs.linkSync(empty, process.argv[1]);
            } catch (linkError) {
                if (linkError.code !== "EEXIST") throw linkError;
            }
        } finally {
            fs.rmSync(staging, { recursive: true, force: true });
        }
        auth = JSON.parse(fs.readFileSync(process.argv[1], "utf8").replace(/^\uFEFF/, ""));
    }
    if (!auth || typeof auth !== "object" || Array.isArray(auth)) throw new Error();
    const adcPath = auth["google-vertex"]?.env?.GOOGLE_APPLICATION_CREDENTIALS;
    // Pi は起動時やモデル切替時にも OAuth を更新する。readonly の snapshot では
    // 更新後の token を保存できないため、期限にかかわらず OAuth entry を外す。
    for (const [provider, credential] of Object.entries(auth)) {
        if (credential?.type === "oauth") delete auth[provider];
    }
    // Pi native google-vertex API はこの marker を API key ではなく ADC と扱う。
    auth["google-vertex"] = { type: "api_key", key: "gcp-vertex-credentials" };
    if (typeof adcPath === "string" && adcPath.length > 0) {
        auth["google-vertex"].env = { GOOGLE_APPLICATION_CREDENTIALS: adcPath };
    }
    process.stdout.write(JSON.stringify(auth));
} catch {
    // JSON parser の例外には秘密が含まれる可能性があるので表示しない。
    process.stderr.write("ERROR: auth.json の設定を読み取れません。起動を中止します。\n");
    process.exit(1);
}
' "$1"
}

# pi-superagents は tier のモデルを --models <provider>/<id>:<thinking> で子 Pi に渡す。
# 子 Pi は資格情報のある（利用できる）モデルの中からしか探さず、見つからないと警告だけを
# 出して別の provider のモデルで動き、終了コード 0 で終わる（#758）。そこで起動の前に、
# pi-superagents が子に渡す各 tier のモデルを Pi の SDK（ModelRuntime）に子と同じ models.json・
# 保存済みのカタログ・資格情報で解決させ、利用できる一覧に provider と ID が完全に一致する
# モデルが無ければ止める。部分一致は別のモデルへの切り替えなので通さない。thinking が
# Pi の level でないときも、子は警告だけで既定の thinking にするので止める。
#
# 確かめる tier は、配置済みの tier 設定の tier と、設定に無いため pi-superagents が同梱の
# default-config.json の値で補う tier（#764。拡張は {...同梱, ...配置済み} で補う）。同梱の設定は、
# 親 Pi が読み込む pi-superagents を Pi の SDK の package の解決（DefaultPackageManager）で探して読む。
# project の package は trust で読み込みが変わるので、trust あり・なしの両方で見つけた候補をすべて
# 確かめる。見つからない・読めないときは、子に渡る tier が分からないので止める。
#
# 外部へ通信しない（ModelRuntime の既定。OAuth の更新もカタログの取得もしない。package の解決は
# 欠けた package を導入しない）。子プロセスを起動しない（package の解決が起動しうる npm root -g を塞ぐ）。
# 資格情報は有無だけを見る。保存済みの key の !command は実行せず、$VAR は参照する
# 環境変数の有無で決める（Pi が key を解決した結果と同じ有無になる）。値と例外の本文は
# 表示せず、ファイル（lock を含む）を作らない。Pi の SDK を読み込めない・渡した資格情報と
# カタログを使わない・設定を読めないときも、確かめられないので止める。
#
# 保存済みの key の !command は上のとおり実行しないので、コマンドが子 Pi で失敗する・空を
# 出すと、子 Pi だけが資格情報を得られず、別のモデルへ黙って切り替わる（#765）。tier の
# provider にその key があるときは、子 Pi で止める拡張を tier 設定の superagents.extensions が
# 読み込む（ファイルがある）ことを求め、無ければ起動しない。
#
# 引数: <launcher> <tier 設定> <agent dir> <auth.json のパス、または標準入力の overlay を表す ->
#       <tier guard の配置先の絶対パス>
pi_superagents_require_tier_models() {
    node --input-type=module -e '
import childProcess from "node:child_process";
import fs from "node:fs";
import { syncBuiltinESMExports } from "node:module";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";

// 子プロセスを起動しない。Pi の package の解決は、user の npm の package が標準の配置先に無いと、旧 global の
// 配置を npm root -g（settings の npmCommand など）で探し、npm は ~/.npm/_logs/ にログを作る。SDK を読み込む前に
// 起動系の関数を塞ぎ、ESM の名前付き import にも反映する（Pi はこの探索の失敗を標準の配置先として扱う）。
for (const name of ["spawn", "spawnSync", "exec", "execSync", "execFile", "execFileSync", "fork"]) {
    childProcess[name] = () => {
        throw new Error("child processes are disabled");
    };
}
syncBuiltinESMExports();

const [piBin, launcher, configFile, agentDir, authSource, guardFile] = process.argv.slice(1);
const overlay = authSource === "-";
// overlay は早く終わるときも読み切り、書き手を SIGPIPE で落とさない。
const overlayText = overlay ? fs.readFileSync(0, "utf8") : undefined;
// 自由記述（tier 名・model の文字列など）の制御文字・行区切りで出力の行の形（修復の記録の行など）を
// 作れないよう、書き出す各行の C0・U+007F・C1・U+2028・U+2029 を空白に置き換える。
// 正しい出力の行はこれらを含まないので、表示は変わらない。
const say = (lines) =>
    process.stderr.write(lines.map((line) => `${line.replace(/[\u0000-\u001f\u007f-\u009f\u2028\u2029]/gu, " ")}\n`).join(""));
const SDK_HINTS = [
    "Pi の更新で API が変わった場合は、pi-superagents-exec.zsh の確認を新しい Pi に合わせる必要があります。",
    "素の pi はこの確認をしません。",
];
const unverifiable = (reason, hints = []) => {
    say([
        `[${launcher}] ERROR: pi-superagents の tier のモデルを確かめられません。`,
        `  ${reason}`,
        ...hints.map((hint) => `  ${hint}`),
        "子 Pi が警告だけで別のモデルに切り替わるのを防ぐため、起動しません。",
    ]);
    process.exit(1);
};
const isObject = (value) => typeof value === "object" && value !== null && !Array.isArray(value);
const same = (left, right) =>
    typeof left === "string" && typeof right === "string" && left.toLowerCase() === right.toLowerCase();
// 例外は呼び出し側で捨てる（JSON の例外の本文は中身を引用しうる）。空は Pi と同じく空の object。
const parse = (text) => {
    const body = text.replace(/^\uFEFF/u, "");
    return body.trim() ? JSON.parse(body) : {};
};
const readJson = (file) => parse(fs.readFileSync(file, "utf8"));
// Pi の設定値の $NAME・${NAME} が参照する環境変数名（$$ と $! は文字そのもの）。
const envNames = (value) => {
    const names = [];
    for (let index = value.indexOf("$"); index !== -1; index = value.indexOf("$", index + 1)) {
        const rest = value.slice(index + 1);
        if (rest.startsWith("$") || rest.startsWith("!")) {
            index += 1;
            continue;
        }
        const match = /^(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))/u.exec(rest);
        if (match) names.push(match[1] ?? match[2]);
    }
    return names;
};
const present = (name, credential) => Boolean((isObject(credential.env) && credential.env[name]) || process.env[name]);

let tiers;
let extensions;
try {
    const superagents = readJson(configFile).superagents;
    tiers = superagents?.modelTiers ?? {};
    extensions = superagents?.extensions;
} catch {
    unverifiable(`tier 設定を JSON として読み取れません: ${configFile}`);
}
if (!isObject(tiers)) unverifiable(`tier 設定の superagents.modelTiers が object ではありません: ${configFile}`);

let packageDir;
try {
    let dir = path.dirname(fs.realpathSync(piBin));
    for (;;) {
        try {
            if (readJson(path.join(dir, "package.json")).name === "@earendil-works/pi-coding-agent") {
                packageDir = dir;
                break;
            }
        } catch {
            // package.json が無い・読めない階層は飛ばす
        }
        const parent = path.dirname(dir);
        if (parent === dir) break;
        dir = parent;
    }
} catch {
    packageDir = undefined;
}
if (!packageDir) {
    unverifiable(`pi の実体から Pi のパッケージ（@earendil-works/pi-coding-agent）が見つかりません: ${piBin || "pi が PATH にありません"}`);
}
let sdk;
try {
    const manifest = readJson(path.join(packageDir, "package.json"));
    const exported = manifest.exports?.["."];
    const entry = (typeof exported === "string" ? exported : exported?.import) ?? manifest.main;
    sdk = await import(pathToFileURL(path.join(packageDir, entry)).href);
} catch {
    sdk = undefined;
}
const { ModelRuntime, SettingsManager, DefaultPackageManager, CONFIG_DIR_NAME } = sdk ?? {};
if (typeof SettingsManager?.fromStorage !== "function" || typeof DefaultPackageManager !== "function" ||
    typeof CONFIG_DIR_NAME !== "string") {
    unverifiable(`Pi の設定と拡張の API（SettingsManager・DefaultPackageManager）を読み込めません: ${packageDir}`, SDK_HINTS);
}
// 組み込みの provider の API キーの環境変数名は、Pi の文書の表にある（案内だけに使う）。
let providersDoc;
if (fs.existsSync(path.join(packageDir, "docs", "providers.md"))) providersDoc = path.join(packageDir, "docs", "providers.md");

// 親 Pi が読み込む pi-superagents を、Pi と同じ package の解決（settings の packages・自動探索・フィルタ）で探す。
// 拡張は入口から上へ辿って最初に default-config.json を持つディレクトリを自分の root とし、そこの同梱の設定を使う。
const SUPERAGENTS = "@teelicht/pi-superagents";
const superagentsRoot = (entry) => {
    let dir;
    try {
        const real = fs.realpathSync(entry);
        dir = fs.statSync(real).isDirectory() ? real : path.dirname(real);
    } catch {
        return undefined; // builtin: など、ファイルではない入口
    }
    for (;;) {
        if (fs.existsSync(path.join(dir, "default-config.json"))) {
            try {
                return readJson(path.join(dir, "package.json")).name === SUPERAGENTS ? dir : undefined;
            } catch {
                return undefined;
            }
        }
        const parent = path.dirname(dir);
        if (parent === dir) return undefined;
        dir = parent;
    }
};
// settings は lock を取らずに読む（Pi の file storage は読むときも lock を作る）。書き込みは捨てる。
const settingsStorage = {
    withLock: (scope, fn) => {
        const file = scope === "global"
            ? path.join(agentDir, "settings.json")
            : path.join(process.cwd(), CONFIG_DIR_NAME, "settings.json");
        let content;
        try {
            content = fs.readFileSync(file, "utf8");
        } catch (error) {
            if (error?.code !== "ENOENT") throw error;
        }
        fn(content);
    },
};
const roots = [];
let resolved = true;
try {
    // project の package は trust があるときだけ読み込まれ、同じ package の user の entry を置き換える。
    // trust は起動した後に決まることがあるので、どちらで読み込まれる候補もすべて確かめる。
    for (const projectTrusted of [true, false]) {
        const settingsManager = SettingsManager.fromStorage(settingsStorage, { projectTrusted });
        const packageManager = new DefaultPackageManager({ cwd: process.cwd(), agentDir, settingsManager });
        // 欠けた・版の合わない package は導入しない（外部に通信しない）。Pi は起動のときに導入しうる。
        const found = await packageManager.resolve(async () => "skip");
        for (const resource of found.extensions) {
            if (!resource.enabled) continue;
            const root = superagentsRoot(resource.path);
            if (root && !roots.includes(root)) roots.push(root);
        }
    }
} catch {
    resolved = false;
}
if (!resolved) unverifiable("Pi の package の解決（DefaultPackageManager）で、親 Pi が読み込む拡張を探せません。", SDK_HINTS);
if (roots.length === 0) {
    unverifiable(`親 Pi が読み込む pi-superagents（${SUPERAGENTS}）が見つかりません（Pi の設定の packages と拡張の自動探索）。`, [
        "pi-superagents は tier 設定に無い tier を同梱の既定値で補うため、子 Pi に渡る tier を確かめられません。",
        `pi list で導入先を確かめ、未導入なら pi install --approve npm:${SUPERAGENTS} を実行してください。`,
    ]);
}
const bundled = [];
for (const root of roots) {
    const file = path.join(root, "default-config.json");
    let defaults;
    try {
        defaults = readJson(file).superagents ?? {};
    } catch {
        defaults = undefined;
    }
    if (!isObject(defaults) || !isObject(defaults.modelTiers ?? {})) {
        unverifiable(`pi-superagents の同梱の設定（superagents.modelTiers）を読み取れません: ${file}`);
    }
    bundled.push({ file, tiers: defaults.modelTiers ?? {}, extensions: defaults.extensions });
}

// tier は "provider/id" の文字列か {model, thinking}。pi-superagents は model に :<接尾辞> が無ければ
// :<thinking> を付けて子 Pi に渡す（空と "off" は付けない）。子 Pi は末尾が Pi の thinking level なら
// 外して解決する。level でない接尾辞は、ID の一部として見つからなければ外したモデルに解決し、
// 警告だけを出して既定の thinking にする（黙った変化なので、確かめるときは止める）。
const LEVELS = new Set(["off", "minimal", "low", "medium", "high", "xhigh", "max"]);
const parseTier = (tier, value) => {
    const text = typeof value === "string" ? value : isObject(value) ? value.model : undefined;
    if (typeof text !== "string" || !text.trim()) return { tier, label: "(model なし)", cause: "no-model" };
    const label = text.trim();
    const thinking = isObject(value) && typeof value.thinking === "string" ? value.thinking : "";
    const colon = label.lastIndexOf(":");
    let pattern = (colon !== -1 && colon < label.length - 1) || !thinking || thinking === "off" ? label : `${label}:${thinking}`;
    let suffix;
    const last = pattern.lastIndexOf(":");
    if (last !== -1 && LEVELS.has(pattern.slice(last + 1))) {
        pattern = pattern.slice(0, last);
    } else if (last !== -1) {
        suffix = pattern.slice(last + 1);
    }
    const slash = pattern.indexOf("/");
    if (slash <= 0 || slash === pattern.length - 1) return { tier, label, cause: "no-provider" };
    const id = pattern.slice(slash + 1);
    const base = suffix === undefined ? "" : id.slice(0, id.length - suffix.length - 1);
    return { tier, label, provider: pattern.slice(0, slash), id, base: base || undefined, suffix };
};
// pi-superagents は {...同梱の modelTiers, ...tier 設定の modelTiers} を子に渡す。tier 設定にある tier は同梱の値を
// 使わず、無い tier は同梱の値になる（from に同梱の設定のパスを残す）。同じ tier・同じ値は候補が複数でも 1 回にする。
const entries = Object.entries(tiers).map(([tier, value]) => ({ tier, value }));
const filled = new Set();
for (const { file, tiers: defaultTiers } of bundled) {
    for (const [tier, value] of Object.entries(defaultTiers)) {
        const key = JSON.stringify([tier, value]);
        if (Object.hasOwn(tiers, tier) || filled.has(key)) continue;
        filled.add(key);
        entries.push({ tier, value, from: file });
    }
}
const wanted = entries.map(({ tier, value, from }) => ({ ...parseTier(tier, value), from }));

let auth = {};
let modelsConfig = {};
let runtime;
let available = [];
if (wanted.some((item) => !item.cause)) {
    if (typeof ModelRuntime?.create !== "function") {
        unverifiable(`Pi のモデルの API（ModelRuntime）を読み込めません: ${packageDir}`, SDK_HINTS);
    }

    try {
        if (overlay) {
            auth = parse(overlayText);
        } else {
            try {
                auth = readJson(authSource);
            } catch (error) {
                if (error?.code !== "ENOENT") throw error;
                auth = {};
            }
        }
    } catch {
        auth = undefined;
    }
    if (!isObject(auth)) {
        unverifiable(overlay ? "子 Pi に渡す auth.json の overlay を読み取れません。" : `auth.json を JSON として読み取れません: ${authSource}`);
    }
    let catalogs = {};
    try {
        catalogs = readJson(path.join(agentDir, "models-store.json"));
    } catch {
        // 無い・読めない保存済みのカタログは使わない（Pi も読めないカタログのモデルを足さない）
    }
    if (!isObject(catalogs)) catalogs = {};
    try {
        modelsConfig = readJson(path.join(agentDir, "models.json")).providers ?? {};
    } catch {
        // 案内の環境変数名を探すだけなので、読めなければ使わない（判定は Pi が models.json を読む）
    }

    // Pi の AuthStorage は保存済みの key の $VAR を展開し、空なら key を持たない。
    // !command は実行せず、key があるものとして渡す。
    const stored = (providerId) => {
        const credential = auth[providerId];
        if (!isObject(credential)) return undefined;
        const copy = structuredClone(credential);
        if (copy.type === "api_key" && typeof copy.key === "string" && !copy.key.startsWith("!") &&
            envNames(copy.key).some((name) => !present(name, copy))) {
            delete copy.key;
        }
        return copy;
    };
    // Pi が渡した資格情報とカタログを使ったことを記録する。create のオプション名が変わると、Pi は黙って
    // 既定の auth.json（Vertex では overlay ではない実際のファイル）と models-store.json を読む。
    const used = new Set();
    const credentials = {
        read: async (providerId) => {
            used.add("credentials");
            return stored(providerId);
        },
        list: async () => {
            used.add("credentials");
            return Object.entries(auth)
                .filter(([, credential]) => isObject(credential))
                .map(([providerId, credential]) => ({ providerId, type: credential.type }));
        },
        modify: async () => {
            throw new Error("read-only");
        },
        delete: async () => {
            throw new Error("read-only");
        },
    };
    const modelsStore = {
        read: async (providerId) => {
            used.add("catalogs");
            return isObject(catalogs[providerId]) ? structuredClone(catalogs[providerId]) : undefined;
        },
        write: async () => {},
        delete: async () => {},
    };
    try {
        runtime = await ModelRuntime.create({ credentials, modelsStore, modelsPath: path.join(agentDir, "models.json") });
        available = await runtime.getAvailable();
    } catch {
        available = undefined;
    }
    if (!Array.isArray(available) || !used.has("credentials") || !used.has("catalogs") ||
        !available.every((model) => typeof model?.provider === "string" && typeof model?.id === "string")) {
        unverifiable("Pi のモデルの API（ModelRuntime）で、渡した資格情報とカタログからモデルの一覧を作れません。", SDK_HINTS);
    }
}

const has = (models, provider, id) => models.some((model) => same(model.provider, provider) && same(model.id, id));
const failures = [];
for (const item of wanted) {
    if (item.cause) {
        failures.push(item);
        continue;
    }
    if (has(available, item.provider, item.id)) continue;
    const failure = { ...item, providerId: item.provider, cause: "unavailable" };
    try {
        const provider = runtime.getProviders().find((entry) => same(entry.id, item.provider));
        if (!provider) {
            failure.cause = "no-such-provider";
        } else {
            failure.providerId = provider.id;
            failure.oauth = Boolean(provider.auth?.oauth);
            failure.apiKey = Boolean(provider.auth?.apiKey);
            // level でない接尾辞は、ID の一部として無ければ子 Pi が外して解決する
            const defined = runtime.getModels(provider.id);
            const target = !has(defined, provider.id, item.id) && item.base && has(defined, provider.id, item.base)
                ? item.base
                : item.id;
            if (!has(defined, provider.id, target)) {
                failure.cause = "no-such-model";
                failure.refreshable = typeof provider.refreshModels === "function";
            } else if (!(await runtime.checkAuth(provider.id))) {
                failure.cause = "no-credentials";
            } else if (target !== item.id) {
                failure.cause = "bad-thinking";
            }
        }
    } catch {
        // 原因を分けられなくても、子 Pi がこのモデルを使えないことは分かっている
    }
    failures.push(failure);
}

// 保存済みの !command の key を使う tier の provider（auth.json の entry の名前ごとに tier 名を集める）。
// コマンドは実行できないので、子 Pi で止める拡張を tier 設定が読み込むことを求める。
const commandKeys = new Map();
for (const item of wanted) {
    if (!item.provider) continue;
    for (const [name, credential] of Object.entries(auth)) {
        if (!same(name, item.provider) || !isObject(credential)) continue;
        if (credential.type !== "api_key" || typeof credential.key !== "string" || !credential.key.startsWith("!")) continue;
        const names = commandKeys.get(name) ?? [];
        if (!names.includes(item.tier)) names.push(item.tier);
        commandKeys.set(name, names);
    }
}
// ~/ は pi-superagents と同じく os.homedir() で展開する。相対パスは子 Pi の cwd で変わるので一致としない。
const resolveEntry = (entry) => {
    if (typeof entry !== "string") return undefined;
    if (entry.startsWith("~/")) return path.resolve(path.join(os.homedir(), entry.slice(2)));
    return path.isAbsolute(entry) ? path.resolve(entry) : undefined;
};
// pi-superagents の superagents.extensions は置き換え（tier 設定 ?? 同梱 ?? []）。候補が複数ならどれでも読み込むことを求める。
const extensionLists = extensions != null ? [extensions] : bundled.map((entry) => entry.extensions ?? []);
const guardListed = extensionLists.every((list) =>
    Array.isArray(list) && list.some((entry) => resolveEntry(entry) === path.resolve(guardFile)));
const guardExists = fs.existsSync(guardFile) && fs.statSync(guardFile).isFile();
const guardMissing = commandKeys.size > 0 && !(guardListed && guardExists);
if (failures.length === 0 && !guardMissing) process.exit(0);

// 資格情報が無い provider の案内に使う、空の環境変数の名前と、それを参照する設定。
const variablesFor = (providerId) => {
    const credential = auth[providerId];
    if (isObject(credential)) {
        if (credential.type !== "api_key" || typeof credential.key !== "string" || credential.key.startsWith("!")) return undefined;
        const names = envNames(credential.key).filter((name) => !present(name, credential));
        return names.length ? { source: "auth.json の key", names } : undefined;
    }
    const apiKey = Object.entries(isObject(modelsConfig) ? modelsConfig : {})
        .find(([name]) => same(name, providerId))?.[1]?.apiKey;
    if (typeof apiKey !== "string" || apiKey.startsWith("!")) return undefined;
    const names = envNames(apiKey).filter((name) => !process.env[name]);
    return names.length ? { source: "models.json の apiKey", names } : undefined;
};
// models.json に provider の定義を反映する setup スクリプトの表。pi-models.json に models.json だけで
// 定義する provider を足したら、ここにもスクリプトを足すこと。opencode-go は組み込みの provider
// （カタログを取り直せる）で、そのスクリプトは auth.json に資格情報を書くので載せないこと。
const SETUP_SCRIPTS = new Map([
    ["opendesign-go", "setup_pi_opendesign_go.zsh"],
    ["alibaba", "setup_pi_alibaba.zsh"],
    ["commandcode", "setup_pi_commandcode_goat.zsh"],
    ["deepinfra", "setup_pi.zsh"],
]);
const setupScript = (providerId) => {
    for (const [name, script] of SETUP_SCRIPTS) {
        if (same(name, providerId)) return script;
    }
    return undefined;
};
const definedInModelsJson = (providerId) =>
    Object.keys(isObject(modelsConfig) ? modelsConfig : {}).some((name) => same(name, providerId));
const explain = (failure) => {
    const { providerId, id } = failure;
    switch (failure.cause) {
        case "no-model":
            return ["model がありません。", "provider/ID の形で model を書いてください。"];
        case "no-provider":
            return [
                "provider/ID の形ではありません。",
                "provider を付けてください（付けないと、同じ ID を持つ別の provider に解決されることがあります）。",
            ];
        case "no-such-provider": {
            const script = setupScript(failure.provider);
            if (script !== undefined) {
                return [
                    `provider "${failure.provider}" がありません（Pi の組み込みにも models.json の定義にもありません）。`,
                    "リポジトリのルートで次の setup スクリプトを実行し、models.json に provider の定義を反映してください。",
                    `setup スクリプト: zsh scripts/${script}`,
                    "この provider を使わないなら、tier 設定を直してください。",
                ];
            }
            return [
                `provider "${failure.provider}" がありません（Pi の組み込みにも models.json の定義にもありません）。`,
                "models.json に provider の定義を反映する setup スクリプトを実行するか、tier 設定を直してください。",
            ];
        }
        case "no-such-model": {
            if (failure.refreshable) {
                return [
                    `provider "${providerId}" にモデル "${id}" がありません（Pi の同梱のカタログにも、保存済みのカタログ（models-store.json）にも、models.json にもありません）。`,
                    `保存済みのカタログが古い可能性があります。pi update --models でカタログを更新してから、pi --list-models ${providerId} で確かめてください。`,
                    "カタログを更新しても無ければ、ID を確かめて tier 設定を直すか、Pi を更新してください。",
                    "models.json で定義するモデルなら、setup スクリプトで定義を反映してください。",
                ];
            }
            const script = setupScript(providerId);
            if (script !== undefined) {
                return [
                    `provider "${providerId}" にモデル "${id}" がありません（この provider は models.json だけで定義していて、models.json の定義にこのモデルがありません）。`,
                    "リポジトリのルートで次の setup スクリプトを実行し、リポジトリの .devcontainer/pi-models.json の定義を models.json に反映してください。",
                    `setup スクリプト: zsh scripts/${script}`,
                    `反映しても無ければ、pi --list-models ${providerId} で ID を確かめて tier 設定を直してください。`,
                ];
            }
            if (definedInModelsJson(providerId)) {
                const entry = Object.entries(isObject(modelsConfig) ? modelsConfig : {})
                    .find(([name]) => same(name, providerId))?.[1];
                const models = isObject(entry) && Array.isArray(entry.models) ? entry.models : [];
                const defined = models.some((model) => isObject(model) && same(model.id, id));
                return [
                    `provider "${providerId}" にモデル "${id}" がありません（この provider は models.json だけで定義していて、models.json の定義にこのモデルがありません）。`,
                    defined
                        ? `models.json の "${providerId}" の models に定義があります。pi --list-models ${providerId} で ID を確かめて tier 設定を直してください。`
                        : `models.json の "${providerId}" の models に定義がありません。定義を足すか、pi --list-models ${providerId} で ID を確かめて tier 設定を直してください。`,
                ];
            }
            return [
                `provider "${providerId}" にモデル "${id}" がありません（Pi のモデルカタログにも models.json にもありません）。`,
                `pi --list-models ${providerId} で ID を確かめて tier 設定を直すか、Pi を更新してください。`,
                "models.json で定義するモデルなら、setup スクリプトで定義を反映してください。",
            ];
        }
        case "no-credentials": {
            const variables = variablesFor(providerId);
            if (variables) {
                const names = variables.names.join("・");
                return [
                    `provider "${providerId}" の資格情報がありません（${variables.source} が参照する環境変数 ${names} が空です）。`,
                    `${names} を export してください。`,
                ];
            }
            if (isObject(auth[providerId])) {
                return [
                    `provider "${providerId}" の資格情報がありません（auth.json の "${providerId}" の entry では認証できません）。`,
                    `素の pi で /login ${providerId} をやり直すか、auth.json のその entry を直す・消してください。`,
                ];
            }
            const keyHint = `API キーを環境変数で渡してください（変数名は ${providersDoc ?? "Pi の docs/providers.md"} の表にあります）`;
            if (overlay && failure.oauth) {
                return [
                    `provider "${providerId}" の資格情報がありません（このランチャー（Vertex）は auth.json の OAuth を子 Pi に渡しません）。`,
                    failure.apiKey
                        ? `${keyHint}。または tier 設定を直してください。`
                        : "OAuth だけで認証する provider は、このランチャーの tier に使えません。tier 設定を直してください。",
                ];
            }
            if (failure.oauth && !failure.apiKey) {
                return [
                    `provider "${providerId}" の資格情報がありません（auth.json に OAuth の認証がありません）。`,
                    `素の pi で /login ${providerId} を実行してください。`,
                ];
            }
            return [
                `provider "${providerId}" の資格情報がありません（auth.json の保存済みの認証も、API キーの環境変数もありません）。`,
                `素の pi で /login ${providerId} を実行するか、${keyHint}。`,
            ];
        }
        case "bad-thinking":
            return [
                `thinking "${failure.suffix}" は Pi の thinking level ではありません（子 Pi は警告だけを出して、モデル "${failure.base}" を既定の thinking で使います）。`,
                "thinking を off・minimal・low・medium・high・xhigh・max のどれかにするか、model を直してください。",
            ];
        default:
            return [
                `provider "${providerId}" の資格情報では、モデル "${id}" を使えません。`,
                `pi --list-models ${providerId} で使えるモデルを確かめ、tier 設定を直してください。`,
            ];
    }
};
const home = os.homedir();
const guardShown = guardFile.startsWith(`${home}/`) ? `~/${guardFile.slice(home.length + 1)}` : guardFile;
const lines = [];
if (failures.length > 0) {
    lines.push(`[${launcher}] ERROR: pi-superagents の子 Pi が tier のモデルを使えません。`, `  tier 設定: ${configFile}`);
    for (const failure of failures) {
        // tier 名の先頭の空白は取り除いて出す（表示だけ。照合には元の名前を使う）。
        // tier 名で修復の記録の行と同じ形の行を作れないようにする。say が空白に置き換える
        // 制御文字（C0・U+007F・C1）も先頭からまとめて除く。\s だけだと U+0001〜U+0008・
        // U+000E〜U+001F・U+0085 などが先頭に残り、say の置き換えで空白が戻って記録の行になる。
        lines.push("", `  ${failure.tier.replace(/^[\s\u0000-\u001f\u007f-\u009f]+/u, "")}: ${failure.label}`);
        if (failure.from) {
            lines.push(
                `    tier 設定に無いため、pi-superagents が同梱の既定値（${failure.from}）で補う tier です。`,
                "    tier 設定にこの tier を書くと置き換えられます。",
            );
        }
        lines.push(...explain(failure).map((line) => `    ${line}`));
    }
}
let loadError;
try {
    loadError = runtime?.getError();
} catch {
    loadError = undefined;
}
if (loadError) {
    lines.push("", "Pi がモデルの設定の読み込みでエラーを報告しました（内容は表示しません。pi --list-models で確かめられます）。");
}
if (failures.length > 0) {
    lines.push(
        "",
        "子 Pi はモデルを解決できないと、警告だけを出して別のモデルで動くため、起動しません。",
        `tier 設定は上のファイルを直すか、リポジトリの .devcontainer/pi-superagents/${launcher}.json を直してから`,
        "  zsh scripts/setup_pi_superagents.zsh",
        "で置き直してください（それまでの設定は退避されます）。",
    );
}
if (guardMissing) {
    if (lines.length > 0) lines.push("");
    lines.push(
        `[${launcher}] ERROR: pi-superagents の子 Pi で tier のモデルを確かめる拡張を、tier 設定が読み込みません。`,
        `  tier 設定: ${configFile}`,
    );
    for (const [name, tierNames] of commandKeys) {
        lines.push(`  auth.json の "${name}" の key はコマンド（!command）です（tier: ${tierNames.join(", ")}）。`);
    }
    if (!guardListed) lines.push(`  superagents.extensions に ${guardShown} がありません。`);
    else lines.push(`  拡張のファイルがありません: ${guardFile}`);
    lines.push(
        "  起動前の確認はコマンドを実行しないため、コマンドが子 Pi で失敗する・空を出すと、子 Pi は警告だけで別のモデルに切り替わります。",
        "  次のどれかをしてください。",
        "  - リポジトリのルートで zsh scripts/setup_pi_superagents.zsh を実行し、tier 設定と拡張を置き直す（それまでの設定は退避されます）",
        `  - 上の tier 設定の superagents.extensions に "${guardShown}" を加える（拡張のファイルは zsh scripts/setup_pi_superagents.zsh --if-absent で置けます）`,
        "  - auth.json の key をコマンドではなく、環境変数の参照（\"$NAME\"）か値にする",
    );
}
say(lines);
process.exit(1);
' "$(command -v pi)" "$@"
}

# 配置済みの tier だけを見る。設定が読めない場合は既存の tier の確認に任せる。
# 呼び出し側の reply に不足の種類を、修復する順に返す。
pi_superagents_reasoning_shortages() {
    local config="$1" extension="$2"
    reply=()
    if ! node -e '
const { readFileSync } = require("node:fs");
const isObject = value => typeof value === "object" && value !== null && !Array.isArray(value);
try {
    const tiers = JSON.parse(readFileSync(process.argv[1], "utf8"))?.superagents?.modelTiers;
    const targeted = isObject(tiers) && Object.values(tiers).some(value => {
        const model = isObject(value) ? value.model : value;
        return typeof model === "string" && /^opendesign-go\//i.test(model.trim());
    });
    process.exit(targeted ? 0 : 1);
} catch { process.exit(1); }
' -- "${config}" >/dev/null 2>&1; then
        return 0
    fi
    if [[ ! -f "${extension}" ]] || ! pi_opendesign_go_reasoning_loads "${extension}"; then
        reply+=(extension)
    fi
    if ! pi_superagents_config_lists_extension "${config}" "${extension}"; then
        reply+=(registration)
    fi
}

pi_superagents_has_repair_materials() {
    local root="$1" launcher="$2" relative
    for relative in scripts .devcontainer .devcontainer/pi-superagents; do
        [[ -d "${root}/${relative}" && ! -L "${root}/${relative}" ]] || return 1
    done
    for relative in scripts/setup_pi_opendesign_go.zsh scripts/setup_pi_superagents.zsh \
        ".devcontainer/pi-superagents/${launcher}.json" .devcontainer/pi-opendesign-go-reasoning.ts; do
        [[ -f "${root}/${relative}" && ! -L "${root}/${relative}" ]] || return 1
    done
}

# 呼び出し側の reply に、成功時は root を、失敗時は理由を返す。起動時の cwd は修復元にしない。
pi_superagents_repair_root() {
    local launcher="$1" root="${_pi_superagents_helper_dir:h}" digest
    if [[ "${_pi_superagents_helper_dir:t}" == .devcontainer ]] && pi_superagents_has_repair_materials "${root}" "${launcher}"; then
        reply=("${root}")
        return 0
    fi
    if ! pi_superagents_read_source_record; then
        reply=("修復に使うワークスペースが見つかりません（配置元の記録がないか、読み取れません）。")
        return 1
    fi
    root="${reply[1]:A}"
    if ! pi_superagents_has_repair_materials "${root}" "${launcher}"; then
        reply=("記録されたワークスペースに修復の材料がそろっていません。")
        return 1
    fi
    if ! digest="$(pi_superagents_repair_digest "${root}")" || [[ "${digest}" != "${reply[2]}" ]]; then
        reply=("配置元の修復の材料が記録と一致しません。")
        return 1
    fi
    reply=("${root}")
}

pi_superagents_reasoning_repair_failed() {
    local launcher="$1" config="$2" extension="$3" reason="$4" log_file="$5" shortage
    shift 5
    if [[ "$1" == extension ]]; then
        print -ru2 -- "[${launcher}] 子 Pi 用の拡張を読み込めません: ${(V)extension}"
    else
        print -ru2 -- "[${launcher}] tier 設定を読めないか、子 Pi 用の拡張が指定されていません: ${(V)config}"
    fi
    print -ru2 -- "  自動修復を中止しました: ${reason}"
    if [[ -n "${log_file}" ]]; then
        print -ru2 -- "  setup のログ: ${(V)log_file}"
    fi
    print -ru2 -- "  手動で直すには、更新済みのワークスペースのルートで次を実行してください:"
    for shortage in "$@"; do
        case "${shortage}" in
            extension) print -ru2 -- "  zsh scripts/setup_pi_opendesign_go.zsh --extension-only" ;;
            registration) print -ru2 -- "  zsh scripts/setup_pi_superagents.zsh" ;;
        esac
    done
}

# stdout には成功の要約だけを返す。ロックの FD はこのサブシェルの終了で閉じる。
pi_superagents_repair_reasoning() (
    local launcher="$1" config="$2" extension="${HOME}/.local/bin/pi-opendesign-go-reasoning.ts"
    local -a reply repaired
    pi_superagents_reasoning_shortages "${config}" "${extension}"
    (( ${#reply} )) || return 0

    local lock="${HOME}/.pi/agent/extensions/subagent.d/.pi-opendesign-go-reasoning-repair.lock" lock_fd
    if ! { zmodload zsh/system && : >> "${lock}"; } 2>/dev/null; then
        print -ru2 -- "[${launcher}] 子 Pi 用の推論拡張の修復に使うロックを用意できませんでした。"
        return 1
    fi
    if ! zsystem flock -t 60 -f lock_fd "${lock}" 2>/dev/null; then
        print -ru2 -- "[${launcher}] 別の起動が子 Pi 用の推論拡張を修復中のため、修復を始められませんでした。その修復が終わってから起動し直してください。"
        return 1
    fi
    pi_superagents_reasoning_shortages "${config}" "${extension}"
    (( ${#reply} )) || return 0

    local -a shortages=("${reply[@]}")
    if ! pi_superagents_repair_root "${launcher}"; then
        pi_superagents_reasoning_repair_failed "${launcher}" "${config}" "${extension}" "${reply[1]}" "" "${shortages[@]}"
        return 1
    fi
    local root="${reply[1]}" log_dir log_file shortage script status_code
    if ! log_dir="$(mktemp -d 2>/dev/null)"; then
        pi_superagents_reasoning_repair_failed "${launcher}" "${config}" "${extension}" "ログの保存先を作れません。" "" "${shortages[@]}"
        return 1
    fi
    log_file="${log_dir}/repair.log"

    local -a setup_args
    for shortage in "${shortages[@]}"; do
        case "${shortage}" in
            extension) setup_args=(setup_pi_opendesign_go.zsh --extension-only) ;;
            registration) setup_args=(setup_pi_superagents.zsh) ;;
        esac
        script="${setup_args[1]}"
        if { zsh "${root}/scripts/${script}" "${setup_args[@]:1}" </dev/null >> "${log_file}" 2>&1; } 2>/dev/null; then
            repaired+=("${shortage}")
        else
            status_code=$?
            pi_superagents_reasoning_repair_failed "${launcher}" "${config}" "${extension}" \
                "${script} が終了コード ${status_code} で止まりました。" "${log_file}" "${shortages[@]:${#repaired}}"
            return 1
        fi
    done

    pi_superagents_reasoning_shortages "${config}" "${extension}"
    if (( ${#reply} )); then
        pi_superagents_reasoning_repair_failed "${launcher}" "${config}" "${extension}" \
            "置き直した後も不足が残っています。" "${log_file}" "${reply[@]}"
        return 1
    fi

    if ! { rm -f -- "${log_file:?}" && rmdir -- "${log_dir:?}"; } 2>/dev/null; then
        print -r -- "${launcher}: 一時ログの保存先を片付けられませんでした: ${(V)log_dir}"
    fi
    for shortage in "${repaired[@]}"; do
        case "${shortage}" in
            extension) print -r -- "${launcher}: 読み込めなかった推論拡張を setup_pi_opendesign_go.zsh --extension-only で置き直しました。" ;;
            registration) print -r -- "${launcher}: 推論拡張の登録がなかったため setup_pi_superagents.zsh で tier 設定を置き直しました（以前の設定は .bak.<日時> に退避）。" ;;
        esac
    done
)

pi_superagents_exec() {
    local repair_reasoning=0
    if [[ "$1" == --repair-opendesign-go-reasoning ]]; then
        repair_reasoning=1
        shift
    fi
    local launcher="$1"
    shift

    # HOME に残った旧ランチャーから、Vertex の認証保護なしで Pi が起動するのを防ぐ。
    if [[ "$launcher" == pigema ]]; then
        print -ru2 -- "[${launcher}] ERROR: pigema は廃止しました。Vertex では pigemf または pigemp を使ってください。"
        return 1
    fi

    local shared_dir="${HOME}/.pi/agent/extensions/subagent"
    local launcher_dir="${HOME}/.pi/agent/extensions/subagent.d/${launcher}"
    local config="${launcher_dir}/config.json"
    # setup が置く場所。tier 設定の superagents.extensions が参照する。bind 先と同じく HOME から組み立てる。
    local tier_guard="${HOME}/.pi/agent/extensions/subagent.d/pi-superagents-tier-guard.ts"

    if ! command -v bwrap >/dev/null 2>&1; then
        print -ru2 -- "[${launcher}] ERROR: bwrap (bubblewrap) が見つかりません。"
        print -ru2 -- ""
        print -ru2 -- "pi-superagents の model tier をランチャーごとに分離するために必要です。"
        print -ru2 -- ""
        print -ru2 -- "  sudo apt install -y bubblewrap"
        return 1
    fi

    if [[ ! -f "${config}" ]]; then
        print -ru2 -- "[${launcher}] ERROR: pi-superagents の設定が見つかりません:"
        print -ru2 -- "  ${config}"
        print -ru2 -- ""
        print -ru2 -- "リポジトリのルートで setup スクリプトを一度実行してください:"
        print -ru2 -- ""
        print -ru2 -- "  zsh scripts/setup_pi_superagents.zsh"
        return 1
    fi

    # 注: zsh では $@ は特殊配列 argv に他ならないため、ローカル変数を argv と
    # 名付けると位置パラメータを影(shadow)にしてしまう。args_ などの別名で
    # 宣言して、pi への引数引き継ぎ(下の "$@")が空にならないようにする。
    local -a args_
    args_=(
        bwrap
        --dev-bind / /
        --die-with-parent
    )

    # Pi と同じく PI_CODING_AGENT_DIR の ~ と ~/ を HOME へ展開する。tier の確認も
    # Vertex の overlay も、この agent dir の models.json・auth.json を読む。
    local agent_dir="${PI_CODING_AGENT_DIR:-${HOME}/.pi/agent}" auth_file vertex=0
    if [[ "${agent_dir}" == "~" ]]; then
        agent_dir="${HOME}"
    elif [[ "${agent_dir}" == "~/"* ]]; then
        agent_dir="${HOME}/${agent_dir#'~/'}"
    fi
    agent_dir="${agent_dir:A}"
    auth_file="${agent_dir}/auth.json"

    local -a reply
    if pi_google_vertex_models "${launcher}"; then
        vertex=1
        # 子 Pi の cwd が変わっても同じ設定と overlay を読むよう絶対パスにする。
        export PI_CODING_AGENT_DIR="${agent_dir}"

        # auth のファイルだけを重ねる。settings / sessions とそれらの lock は
        # 元のディレクトリに残し、素の Pi や別ランチャーとの永続化・排他を保つ。
        args_+=(--ro-bind-data 3 "${auth_file}")
    fi

    args_+=(
        --bind "${launcher_dir}" "${shared_dir}"
        --
        # Pi 1.0.0 の fullscreen 既定を避け、Herdr の通常のスクロール履歴を残す。
        pi --tui-mode regular "$@"
    )

    if [[ "${PI_SUPERAGENTS_LAUNCHER_DRY_RUN:-}" == "1" ]]; then
        printf '%s\n' "${args_[@]}"
        return 0
    fi

    local repair_notes="" tier_status=0
    if (( repair_reasoning )); then
        # 判定と setup にプロンプトを読ませず、修復の要約は tier の確認より後に出す。
        repair_notes="$(pi_superagents_repair_reasoning "${launcher}" "${config}" </dev/null)" || return 1
    fi

    if (( vertex )); then
        pi_google_vertex_require_models "${launcher}" || return 1
        local auth_overlay
        auth_overlay="$(pi_google_vertex_auth_overlay "${auth_file}")" || return 1
        if [[ -z "${GOOGLE_APPLICATION_CREDENTIALS:-}" ]]; then
            local saved_adc
            # marker の key 分岐は saved env を SDK に渡さないため実効環境へ移す。
            # 同じ snapshot を stdin で読み、末尾の改行も失わないよう点を付ける。
            saved_adc="$(printf '%s' "${auth_overlay}" | node -e '
const fs = require("node:fs");
try {
    const auth = JSON.parse(fs.readFileSync(0, "utf8"));
    process.stdout.write((auth["google-vertex"].env?.GOOGLE_APPLICATION_CREDENTIALS ?? "") + ".");
} catch {
    process.stderr.write("ERROR: ADC パスの設定を読み取れません。起動を中止します。\n");
    process.exit(1);
}
')" || return 1
            saved_adc="${saved_adc%.}"
            if [[ -n "${saved_adc}" ]]; then
                export GOOGLE_APPLICATION_CREDENTIALS="${saved_adc}"
            fi
        fi
        # 子 Pi は overlay を auth.json として読むので、tier も同じ資格情報で確かめる。
        # <(...) は pipe。here-string / 一時ファイルや argv に秘密を置かず、
        # Pi の TUI 用 stdin は元の端末のままにする。FD 3 は bwrap が消費する。
        pi_superagents_require_tier_models "${launcher}" "${config}" "${agent_dir}" - "${tier_guard}" \
            < <(printf '%s' "${auth_overlay}") || tier_status=1
    else
        pi_superagents_require_tier_models "${launcher}" "${config}" "${agent_dir}" "${auth_file}" "${tier_guard}" || tier_status=1
    fi
    if (( tier_status )); then
        [[ -z "${repair_notes}" ]] || print -ru2 -- "${repair_notes}"
        return 1
    fi
    if (( vertex )); then
        exec 3< <(printf '%s' "${auth_overlay}")
        unset auth_overlay
    fi

    # bwrap は bind 先が存在することを要求する。dry-run に副作用を残さないよう、
    # 実際に起動するときだけ用意する。
    mkdir -p "${shared_dir}"

    [[ -z "${repair_notes}" ]] || print -ru2 -- "${repair_notes}"
    exec "${args_[@]}"
}
