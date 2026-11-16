/**
 * OpenDesign Go へ、過去の assistant の思考を `reasoning_content` という項目名で送り直す（#1047）。
 *
 * OpenDesign Go（provider `opendesign-go`）は、過去の assistant メッセージの思考を `reasoning_content`
 * でしか受け付けない。Pi 1.5.2 は provider から受け取った思考を `reasoning` という項目名で保持し、
 * 次の要求でもその名前のまま再送するため、`piodg` の対話では Pi が受け取った思考が黙って捨てられる。
 * この拡張は、provider が `opendesign-go` のときだけ、`reasoning_content` を持たない assistant
 * メッセージの文字列の `reasoning` を `reasoning_content` へ付け替える。ほかの provider への送信内容は
 * 変えない。
 *
 * `piodg` は Pi を起動する前にこのファイルを Node で読み込み、`before_provider_request` の
 * ハンドラを登録することを確かめてから `--extension` で渡す。そのため import を書かず、既定の
 * エクスポートは同期の関数にし、型注釈の除去だけで動く構文だけを使う。
 *
 * Pi 本体が `opencode-go` 限定の付け替えを一般化したら、この拡張は外せる。外すときは、このファイル
 * だけを消さずに、`piodg` の事前確認と `--extension` の付与、setup（scripts/setup_pi_opendesign_go.zsh）
 * と `.devcontainer/install_beforehand.bash` の `~/.local/bin/` への配置もまとめて外す（ファイルだけを
 * 消すと `piodg` が setup を案内して起動しなくなる）。
 */
export default function (pi: any): void {
    pi.on("before_provider_request", (event: any, ctx: any) => {
        if (ctx.model?.provider !== "opendesign-go") return undefined;
        const payload = event.payload;
        if (typeof payload !== "object" || payload === null || !Array.isArray(payload.messages)) return undefined;
        let changed = false;
        for (const message of payload.messages) {
            if (
                message?.role !== "assistant" ||
                typeof message.reasoning !== "string" ||
                message.reasoning_content !== undefined
            ) {
                continue;
            }
            message.reasoning_content = message.reasoning;
            delete message.reasoning;
            changed = true;
        }
        return changed ? payload : undefined;
    });
}
