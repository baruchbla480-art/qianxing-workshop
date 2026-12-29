// 本地 CPU 调用。只收标准输入的尺寸、参数和 RGBA，不加载用户脚本或文件。
'use strict';
const Core = require('./splat-core.js');
const input = require('node:fs').readFileSync(0);
const cut = input.indexOf(10);
const {width, height, seed, options, initial} = JSON.parse(input.toString('utf8', 0, cut));
const bytes = input.subarray(cut + 1, cut + 1 + width*height*4);
if (bytes.length !== width * height * 4) throw new Error('RGBA size');
const {resolution, count, iterations, refine_steps, redistribute_every, anneal_to, fixed_scale} = options;
const lr = {...Core.LR, ...options.lr};
if (fixed_scale) lr.scale = 0;
const factor = Math.min(1, resolution / Math.max(width, height));
const w = Math.max(1, Math.round(width * factor)), h = Math.max(1, Math.round(height * factor));
// 按 mw_splat preprocess_blur_{h,v}.wesl 先横后竖处理预乘色。各像素用自己的核宽。
function blurred(src) {
    if (!options.blur_sha256) return src;
    const map = input.subarray(cut + 1 + width*height*4);
    if (map.length !== width*height*2) throw new Error('blur map');
    for (const [stride,len] of [[1,width],[width,height]]) {
        const out = new Float64Array(src.length);
        for (let q=0;q<width*height;q++) {
            const radius=Math.min(len-1,map.readUInt16LE(2*q)>>1);
            const x=stride===1?q%width:Math.floor(q/width);
            let sum=0;
            for(let t=-radius;t<=radius;t++) {
                const weight=radius ? Math.exp(-4.5*(t/radius)**2) : 1;
                const k=q+stride*(Math.min(len-1,Math.max(0,x+t))-x);
                for(let c=0;c<4;c++)out[4*q+c]+=weight*src[4*k+c];
                sum+=weight;
            }
            for(let c=0;c<4;c++)out[4*q+c]/=sum;
        }
        src=out;
    }
    return src;
}
const target = Core.downsample(blurred(Core.premultiply(bytes)), width, height, w, h);
function unpack(splats) {
    if (splats.length !== count) throw new Error('IR count');
    const p = new Float64Array(Core.STRIDE * count);
    splats.forEach((s,i) => p.set([s.pos[0]*w, h-s.pos[1]*h, s.size[0]*w, s.size[1]*h,
                                    -s.rot, ...s.color, ...s.scale], Core.STRIDE*i));
    return p;
}
const init = initial ? {params: unpack(initial.splats), background: initial.background}
                     : Core.initialize(target, w, h, count, seed, fixed_scale);
const fit = Core.createFitter(target, w, h, init.params.slice(), init.background, {lr});
const main = iterations - refine_steps, initial_loss = fit.loss(), schedule = [];
// 与 tests/splat/parity/cases.cjs 的 runPort 同序。逐步调用以保留实际转移数量。
for (let i = 0; i < main; i++) {
    fit.step();
    if (Core.moveDue(i, main, redistribute_every, true)) {
        const args = Core.redistribution(w, h, count, i, main, seed);
        const moved = fit.redistribute(...args);
        schedule.push({step: i + 1, cell: args[0], requested: args[1], moved});
    }
}
for (let i = 0; i < refine_steps; i++) fit.step(Core.annealed(1, anneal_to, i, refine_steps));
fit.sync();
const splats = Core.paramsToIr(fit.params, count, w, h);
const ir = {aspect_ratio: w/h, background: Array.from(init.background), splats};
// 回放可交给其他工具的 IR，计入导出单精度和反归一化的误差。
const p = unpack(splats);
const replay = Core.createFitter(target, w, h, p, ir.background);
const stats = {...options, lr, seed, training_size: [w,h], source_size:[width,height],
    node: process.version, main_steps: main, schedule, initial_loss, training_loss: fit.lastLoss, loss: replay.loss()};
process.stdout.write(JSON.stringify({ir,stats}, (key,v) => {
    if (typeof v === 'number' && !Number.isFinite(v)) throw new Error('invalid fit');
    return v;
}) + '\n');
process.stdout.write(Buffer.from(Core.toRGBA8(replay.render(),w,h)));

