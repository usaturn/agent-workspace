/**
 * pi-superagents の子 Pi が --models のモデルに解決できなかったら、要求を送る前に終了する（#765）。
 *
 * 子 Pi は --models を、資格情報のある（利用できる）モデルの中からしか解決しない。解決できないと
 * 警告だけを出して既定の選び方で別の provider のモデルに要求を送り、終了コード 0 で終わる。名指しの
 * provider が使えないと、別の provider にある同じ文字列の ID に警告なしで解決することもある。
 * ランチャーの起動前の確認（pi-superagents-exec.zsh）は auth.json の key の !command を実行しないので、
 * コマンドが子 Pi で失敗する・空を出す場合を見られない。この拡張は子 Pi の中で、Pi が --models を
 * 解決した結果（ctx.scopedModels）を見る。Pi は !command の結果をプロセス内でキャッシュし、この拡張は
 * 資格情報を解決し直さないので、コマンドの実行は増えない。
 *
 * pi-superagents は子 Pi を --no-extensions で起動し、tier 設定の superagents.extensions に挙げた
 * 拡張だけを読み込ませる。リポジトリの tier 設定（.devcontainer/pi-superagents/<launcher>.json）が
 * このファイルを挙げ、scripts/setup_pi_superagents.zsh が ~/.pi/agent/extensions/subagent.d/ に置く。
 *
 * print モードの Pi には、拡張から実行を止める手段が無い（ハンドラの例外は報告されるだけで処理が続き、
 * ctx.shutdown は対話モードでしか効かない）。session_start は最初の要求より前に待たれるので、ここで
 * 理由を stderr に書いて終了コード 1 で終わる。pi-superagents は子の stderr をエラーとして親に返す。
 * 同じ理由で、確かめる途中の例外（Pi の更新で API が変わり、読み取りが投げるものなど）は自分で捕まえて
 * 止める。捕まえないと、Pi は報告するだけで要求を送る（#773）。
 */

// pi-superagents-exec.zsh の起動前の確認と同じ、Pi の thinking level。
const LEVELS = new Set(["off", "minimal", "low", "medium", "high", "xhigh", "max"]);
const UPDATE_HINT = "Pi の更新で API が変わった場合は、pi-superagents-tier-guard.ts を新しい Pi に合わせる必要があります。";

type ModelRef = { provider: string; id: string };

const same = (left: string, right: string) => left.toLowerCase() === right.toLowerCase();
const label = (model: ModelRef) => `${model.provider}/${model.id}`;

// Pi の引数の解析（dist/cli/args.js）と同じく、-- で止め、後の --models が勝ち、カンマで分ける。
function modelPatterns(argv: readonly string[]): string[] | undefined {
    let patterns: string[] | undefined;
    for (let index = 0; index < argv.length; index++) {
        if (argv[index] === "--") break;
        if (argv[index] === "--models" && index + 1 < argv.length) {
            index += 1;
            patterns = argv[index]
                .split(",")
                .map((pattern) => pattern.trim())
                .filter((pattern) => pattern.length > 0);
        }
    }
    return patterns;
}

// glob でなく、最初の / の前が Pi の知っている provider のパターンを、provider と ID に分ける。
// 末尾の :<thinking level> は外す（level でない接尾辞は ID の一部として残す）。
function namedModel(pattern: string, providers: ReadonlySet<string>): ModelRef | undefined {
    if (/[*?[]/u.test(pattern)) return undefined;
    const slash = pattern.indexOf("/");
    const provider = pattern.slice(0, slash).trim();
    let id = pattern.slice(slash + 1).trim();
    if (slash === -1 || !provider || !id || !providers.has(provider.toLowerCase())) return undefined;
    const colon = id.lastIndexOf(":");
    if (colon !== -1 && LEVELS.has(id.slice(colon + 1))) id = id.slice(0, colon);
    return { provider, id };
}

function stop(patterns: readonly string[], reasons: readonly string[]): never {
    const lines = [
        "[pi-superagents-tier-guard] ERROR: 子 Pi は --models のモデルを使えません。別のモデルに切り替えて要求を送らないよう、終了します。",
        `  --models: ${patterns.join(",")}`,
        ...reasons.map((reason) => `  ${reason}`),
        "  主な原因: auth.json の key のコマンド（!command）の失敗・空出力・timeout、子 Pi の環境に資格情報が無い（起動した後の /logout、環境変数の違い）、モデル ID の誤り。",
        "  素の pi で pi --list-models <provider> を実行すると、利用できるモデルを確かめられます。",
    ];
    process.stderr.write(lines.map((line) => `${line}\n`).join(""));
    process.exit(1);
}

function readModels(value: unknown): ModelRef[] | undefined {
    if (!Array.isArray(value)) return undefined;
    const models = value.map((model) => model as Partial<ModelRef> | undefined);
    return models.every((model) => typeof model?.provider === "string" && typeof model.id === "string")
        ? (models as ModelRef[])
        : undefined;
}

// Pi が --models を解決した結果を確かめ、止める理由を返す（使えるなら undefined）。ctx の値はそれぞれ
// 1 回だけ読み、形を確かめた値をそのまま使う。
function stopReasons(ctx: any, patterns: readonly string[]): string[] | undefined {
    const entries: unknown = ctx.scopedModels;
    const registry = ctx.modelRegistry;
    const scoped = Array.isArray(entries)
        ? readModels(entries.map((entry: { model?: unknown } | undefined) => entry?.model))
        : undefined;
    const all = typeof registry?.getAll === "function" ? readModels(registry.getAll()) : undefined;
    if (!scoped || !all) {
        return ["Pi の API（ctx.scopedModels・ctx.modelRegistry.getAll）から、--models を解決した結果を読めません。", UPDATE_HINT];
    }
    const providers = new Set(all.map((model) => model.provider.toLowerCase()));
    const missing = patterns
        .map((pattern) => namedModel(pattern, providers))
        .filter((model): model is ModelRef => model !== undefined)
        .filter((wanted) => !scoped.some((model) => same(model.provider, wanted.provider) && same(model.id, wanted.id)));
    if (scoped.length > 0 && missing.length === 0) return undefined;
    return [
        ...missing.map((model) => `${label(model)} は、利用できるモデルにありません。`),
        scoped.length === 0
            ? "どのパターンも、利用できるモデルに解決できません（Pi は警告だけを出して、既定の選び方で別のモデルを使います）。"
            : `Pi が解決したモデル: ${scoped.map(label).join(", ")}`,
    ];
}

export default function (pi: { on(event: "session_start", handler: (event: unknown, ctx: any) => Promise<void>): void }) {
    pi.on("session_start", async (_event, ctx) => {
        const patterns = modelPatterns(process.argv.slice(2));
        if (patterns === undefined) return;
        let reasons: string[] | undefined;
        try {
            reasons = stopReasons(ctx, patterns);
        } catch {
            // 例外の本文は秘密（資格情報やコマンドの文字列）を含みうるので、表示しない。
            reasons = [
                "Pi の API（ctx.scopedModels・ctx.modelRegistry.getAll）から --models を解決した結果を確かめる途中で、例外が起きました（例外の内容は、秘密を含みうるので表示しません）。",
                UPDATE_HINT,
            ];
        }
        if (reasons !== undefined) stop(patterns, reasons);
    });
}
