/* Local, bounded PNG optimization. No upload or external dependency. */
(() => {
    "use strict";
    const MAX_PIXELS = 4000000;
    const crcTable = Uint32Array.from({length: 256}, (_, i) => {
        let c = i;
        for (let j = 0; j < 8; j++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
        return c >>> 0;
    });
    function chunk(name, data) {
        const out = new Uint8Array(data.length + 12);
        const view = new DataView(out.buffer);
        view.setUint32(0, data.length);
        for (let i = 0; i < 4; i++) out[4+i] = name.charCodeAt(i);
        out.set(data, 8);
        let crc = 0xffffffff;
        for (let i = 4; i < out.length - 4; i++) crc = crcTable[(crc ^ out[i]) & 255] ^ (crc >>> 8);
        view.setUint32(out.length - 4, (crc ^ 0xffffffff) >>> 0);
        return out;
    }
    function paeth(a, b, c) {
        const p = a+b-c, da = Math.abs(p-a), db = Math.abs(p-b), dc = Math.abs(p-c);
        return da <= db && da <= dc ? a : db <= dc ? b : c;
    }
    async function optimize(canvas, baseline) {
        const w = canvas.width, h = canvas.height;
        if (!w || !h || w*h > MAX_PIXELS || typeof CompressionStream !== "function") return baseline;
        try {
            const ctx = canvas.getContext("2d");
            const rgba = ctx.getImageData(0, 0, w, h).data;
            let bpp = 3;
            for (let i = 3; i < rgba.length; i += 4) {
                if (rgba[i] !== 255) { bpp = 4; break; }
            }
            const stride = w*bpp;
            const filtered = new Uint8Array((stride+1)*h);
            let prev = new Uint8Array(stride), row = new Uint8Array(stride);
            const candidates = Array.from({length: 5}, () => new Uint8Array(stride));
            const predictors = new Uint8Array(5);
            for (let y = 0; y < h; y++) {
                for (let x = 0; x < w; x++) {
                    const src = (y*w+x)*4;
                    for (let c = 0; c < bpp; c++) row[x*bpp+c] = rgba[src+c];
                }
                const scores = [0,0,0,0,0];
                for (let i = 0; i < stride; i++) {
                    const a = i >= bpp ? row[i-bpp] : 0;
                    const b = prev[i], c = i >= bpp ? prev[i-bpp] : 0, v = row[i];
                    predictors[1] = a; predictors[2] = b; predictors[3] = (a+b)>>>1; predictors[4] = paeth(a,b,c);
                    for (let f = 0; f < 5; f++) {
                        const d = (v-predictors[f]) & 255;
                        candidates[f][i] = d;
                        scores[f] += Math.min(d, 256-d);
                    }
                }
                let best = 0;
                for (let f = 1; f < 5; f++) if (scores[f] < scores[best]) best = f;
                const off = y*(stride+1);
                filtered[off] = best;
                filtered.set(candidates[best], off+1);
                [row, prev] = [prev, row];
                if (y % 128 === 127) await new Promise(resolve => setTimeout(resolve, 0));
            }
            const compressed = new Uint8Array(await new Response(
                new Blob([filtered]).stream().pipeThrough(new CompressionStream("deflate"))
            ).arrayBuffer());
            const ihdr = new Uint8Array(13), view = new DataView(ihdr.buffer);
            view.setUint32(0,w); view.setUint32(4,h);
            ihdr[8] = 8; ihdr[9] = bpp === 3 ? 2 : 6;
            const result = new Blob([
                new Uint8Array([137,80,78,71,13,10,26,10]),
                chunk("IHDR",ihdr), chunk("sRGB",new Uint8Array([0])),
                chunk("IDAT",compressed), chunk("IEND",new Uint8Array(0))
            ], {type:"image/png"});
            return result.size < baseline.size ? result : baseline;
        } catch (_) {
            return baseline;
        }
    }
    globalThis.instaDrOptimizePng = optimize;
})();
