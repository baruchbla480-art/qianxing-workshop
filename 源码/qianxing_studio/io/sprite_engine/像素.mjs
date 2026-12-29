// Interverse · 29932424 · GPL-3.0 · js/sprite-studio.js:68–422
// 原件 SHA256 b2b91cf74c59da3c048296d568c24cee9c0b11e75786cba79a4f2d1f32a4b626 · 工坊只将浏览器画布换成 RGBA 数组，增加管道入口。
// ---------- color similarity merging ----------
// Deterministic greedy palette merge: colors are histogrammed (5 bits per
// channel), visited from most to least frequent (ties by bucket key), and
// each bucket either joins the FIRST existing representative within
// `tolerance` (Euclidean RGB distance) or becomes a new one. Frequent
// colors therefore anchor the palette, similar shades collapse into them,
// and clearly different colors (sharp edges, outlines) stay separate.
// Transparency is untouched. A spatial hash over representatives keeps the
// pass fast on anti-aliased high-resolution sources.
export function mergeSimilarColors(pixels, tolerance) {
  const { width, height, data } = pixels;
  const out = new Uint8ClampedArray(data);
  if (!(tolerance > 0)) return { width, height, data: out };
  const buckets = new Map(); // 15-bit key -> [count, Σr, Σg, Σb]
  for (let i = 0; i < data.length; i += 4) {
    if (data[i + 3] < 128) continue;
    const key = (data[i] >> 3) << 10 | (data[i + 1] >> 3) << 5 | (data[i + 2] >> 3);
    let b = buckets.get(key);
    if (!b) buckets.set(key, b = [0, 0, 0, 0]);
    b[0]++; b[1] += data[i]; b[2] += data[i + 1]; b[3] += data[i + 2];
  }
  const entries = [...buckets.entries()]
    .map(([key, b]) => ({ key, n: b[0], r: b[1] / b[0], g: b[2] / b[0], b: b[3] / b[0] }))
    .sort((a, b) => b.n - a.n || a.key - b.key);
  const reps = [];
  const cells = new Map(); // spatial hash: color cell -> rep indices
  const cellOf = (r, g, b) =>
    `${Math.floor(r / tolerance)},${Math.floor(g / tolerance)},${Math.floor(b / tolerance)}`;
  const assign = new Map(); // bucket key -> rep index
  const t2 = tolerance * tolerance;
  for (const e of entries) {
    // candidates: reps in the 27 neighboring color cells; pick the LOWEST
    // rep index within tolerance (deterministic)
    let found = -1;
    const cr = Math.floor(e.r / tolerance), cg = Math.floor(e.g / tolerance), cb = Math.floor(e.b / tolerance);
    for (let dr = -1; dr <= 1; dr++) {
      for (let dg = -1; dg <= 1; dg++) {
        for (let db = -1; db <= 1; db++) {
          const list = cells.get(`${cr + dr},${cg + dg},${cb + db}`);
          if (!list) continue;
          for (const ri of list) {
            const rep = reps[ri];
            const xr = e.r - rep.r, xg = e.g - rep.g, xb = e.b - rep.b;
            if (xr * xr + xg * xg + xb * xb <= t2 && (found < 0 || ri < found)) found = ri;
          }
        }
      }
    }
    if (found < 0) {
      found = reps.length;
      reps.push(e);
      const ck = cellOf(e.r, e.g, e.b);
      if (!cells.has(ck)) cells.set(ck, []);
      cells.get(ck).push(found);
    }
    assign.set(e.key, found);
  }
  for (let i = 0; i < out.length; i += 4) {
    if (out[i + 3] < 128) continue;
    const key = (out[i] >> 3) << 10 | (out[i + 1] >> 3) << 5 | (out[i + 2] >> 3);
    const rep = reps[assign.get(key)];
    out[i] = Math.round(rep.r);
    out[i + 1] = Math.round(rep.g);
    out[i + 2] = Math.round(rep.b);
  }
  return { width, height, data: out };
}

// ---------- image optimizer ----------
// Web images of pixel sprites are usually upscaled (one logical pixel ≈
// k×k screen pixels — k is often FRACTIONAL after web resizing), padded
// with transparent margins, and dirtied by anti-aliased edges + noise.
//
// optimizeSpriteGroup(list) processes a set of SAME-SIZED frames (an
// animation sequence) together: one shared trim rectangle (the union of
// all frames' content) and one shared pixel grid, so every output frame
// has identical dimensions and alignment — no animation jitter.
//
// Grid estimation: sub-pixel edge peaks (weighted centroids of the
// edge-energy profile) are fitted with a continuous-period comb using
// circular statistics — the concentration R(k) of peak positions mod k
// is ≈1 exactly when the peaks lie on a lattice of spacing k, integer or
// not. The largest k with R ≥ 0.9 on the combined evidence wins.
// Reconstruction: one output pixel per grid cell, colored by the MODE
// (majority bucket) of the cell's center region — isolated noisy pixels
// and aliased borders are voted away.
export function optimizeSpriteGroup(list, options = {}) {
  if (!list.length) return null;
  const { width: w, height: h } = list[0];
  if (list.some((p) => p.width !== w || p.height !== h)) return null;
  const at = (x, y) => (y * w + x) * 4;

  // ---- 1) shared trim: union of every frame's visible bounding box ----
  let x0 = w, y0 = h, x1 = -1, y1 = -1;
  for (const { data } of list) {
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        if (data[at(x, y) + 3] >= 8) {
          if (x < x0) x0 = x;
          if (x > x1) x1 = x;
          if (y < y0) y0 = y;
          if (y > y1) y1 = y;
        }
      }
    }
  }
  if (x1 < 0) return null;
  const tw = x1 - x0 + 1, th = y1 - y0 + 1;

  // ---- 2) edge-energy profiles summed over ALL frames ----
  const NOISE_FLOOR = 60; // per-pair distance below this is in-pixel noise
  const Ex = new Float64Array(tw); // energy of the boundary LEFT of column x
  const Ey = new Float64Array(th);
  for (const { data } of list) {
    const solid = (i) => data[i + 3] >= 128;
    const dist = (i, j) => {
      const a = solid(i), b = solid(j);
      if (a !== b) return 400;
      if (!a) return 0;
      return Math.abs(data[i] - data[j]) + Math.abs(data[i + 1] - data[j + 1])
        + Math.abs(data[i + 2] - data[j + 2]);
    };
    for (let y = y0; y <= y1; y++) {
      for (let x = x0 + 1; x <= x1; x++) {
        const d = dist(at(x - 1, y), at(x, y));
        if (d > NOISE_FLOOR) Ex[x - x0] += d;
      }
    }
    for (let x = x0; x <= x1; x++) {
      for (let y = y0 + 1; y <= y1; y++) {
        const d = dist(at(x, y - 1), at(x, y));
        if (d > NOISE_FLOOR) Ey[y - y0] += d;
      }
    }
  }

  // ---- 3) continuous grid fit (per axis) ----
  // Sub-pixel edge peaks: clusters of adjacent high-energy boundaries
  // collapse to their weighted centroid (anti-aliasing splits one edge
  // across two boundaries — the centroid recovers its true position).
  const peaksOf = (E, len) => {
    let maxE = 0;
    for (let i = 1; i < len; i++) if (E[i] > maxE) maxE = E[i];
    if (!maxE) return [];
    const thr = 0.08 * maxE;
    const peaks = [];
    let i = 1;
    while (i < len) {
      if (E[i] > thr) {
        let sw = 0, sp = 0;
        while (i < len && E[i] > thr) { sw += E[i]; sp += i * E[i]; i++; }
        peaks.push({ p: sp / sw, w: sw });
      } else i++;
    }
    return peaks;
  };
  // Circular concentration of peak positions modulo k: R ≈ 1 ⇔ all peaks
  // sit on a lattice with (possibly fractional) spacing k.
  const ring = (peaks, k) => {
    let sr = 0, si = 0, sw = 0;
    for (const { p, w: wt } of peaks) {
      const a = (2 * Math.PI * p) / k;
      sr += wt * Math.cos(a);
      si += wt * Math.sin(a);
      sw += wt;
    }
    return {
      R: sw ? Math.hypot(sr, si) / sw : 0,
      phase: ((Math.atan2(si, sr) / (2 * Math.PI)) * k + k) % k,
    };
  };
  // ---- grid cells (real-valued boundaries → integer sample spans) ----
  // NOTE: per-boundary "elastic" snapping to edge peaks was tried and
  // REJECTED — under heavy blur peaks merge and mislead the snap, costing
  // more accuracy than the fractional-k drift it was meant to absorb.
  const cellsOf = (g, len) => {
    if (!g || g.k === 1) {
      return Array.from({ length: len }, (_, i) => [i, i + 1]);
    }
    const { k, phase } = g;
    let b = ((phase % k) + k) % k;
    if (b > 0) b -= k; // leading partial cell
    const out = [];
    for (; b < len; b += k) {
      const lo = Math.max(0, Math.round(b));
      const hi = Math.min(len, Math.round(b + k));
      // keep even thin edge cells — aliasing fringes are semi-transparent
      // and vote themselves away; empty output borders are cropped later
      if (hi - lo >= Math.max(1, k * 0.2)) out.push([lo, hi]);
    }
    return out;
  };

  const fitGrid = (peaks, len) => {
    if (peaks.length < 3) return null;
    const kMax = Math.min(64, len / 2);
    // coarse multiplicative scan, then fine refinement around the LARGEST
    // strong candidate (divisors of the true k also score 1 — skip them)
    let best = null;
    for (let k = 1.6; k <= kMax; k *= 1.012) {
      const { R } = ring(peaks, k);
      if (R >= 0.9 && (!best || k > best.k)) best = { k, R };
    }
    if (!best) return null;
    // the acceptance threshold creates a plateau whose TOP edge overshoots
    // the true period (especially with few peaks) — hunt the R maximum in
    // a window reaching well below the plateau top
    let refined = { k: best.k, R: ring(peaks, best.k).R };
    for (let k = best.k / 1.2; k <= best.k * 1.05; k += best.k * 0.001) {
      const r = ring(peaks, k);
      if (r.R > refined.R + 1e-9) refined = { k, R: r.R };
    }
    const { phase } = ring(peaks, refined.k);
    return { k: refined.k, phase, R: refined.R };
  };

  const px = peaksOf(Ex, tw);
  const py = peaksOf(Ey, th);
  let gx = null, gy = null;
  const forced = options.forceK > 1 ? options.forceK : 0;
  if (forced) {
    // manual override: trust the user's pixel size, fit only the phase
    gx = { k: forced, phase: px.length ? ring(px, forced).phase : 0 };
    gy = { k: forced, phase: py.length ? ring(py, forced).phase : 0 };
  } else {
    gx = fitGrid(px, tw);
    gy = fitGrid(py, th);
    // axes of one sprite share the pixel size: harmonize near-equal
    // results, and borrow the found axis when the other lacks evidence
    if (gx && gy && Math.abs(gx.k - gy.k) < 0.12 * Math.max(gx.k, gy.k)) {
      const k = (gx.k + gy.k) / 2;
      gx = { k, phase: ring(px, k).phase };
      gy = { k, phase: ring(py, k).phase };
    } else if (gx && !gy) {
      gy = { k: gx.k, phase: py.length ? ring(py, gx.k).phase : 0 };
    } else if (gy && !gx) {
      gx = { k: gy.k, phase: px.length ? ring(px, gy.k).phase : 0 };
    }
  }
  const kx = gx?.k ?? 1, ky = gy?.k ?? 1;
  const isNoop = kx === 1 && ky === 1
    && x0 === 0 && y0 === 0 && tw === w && th === h;
  if (isNoop) return null;
  const cx = cellsOf(gx, tw);
  const cy = cellsOf(gy, th);
  const w2 = cx.length, h2 = cy.length;
  if (!w2 || !h2) return null;

  // ---- 5) mode-color reconstruction per frame on the SHARED grid ----
  const frames = list.map(({ data }) => {
    const solid = (i) => data[i + 3] >= 128;
    const out = new Uint8ClampedArray(w2*h2*4);
    const vote = (sx0, sx1, sy0, sy1, o) => {
      let nOp = 0, nTr = 0;
      const buckets = new Map(); // 4-bit/channel bucket -> [n, Σr, Σg, Σb]
      for (let y = sy0; y < sy1; y++) {
        for (let x = sx0; x < sx1; x++) {
          const i = at(x, y);
          if (!solid(i)) { nTr++; continue; }
          nOp++;
          const key = (data[i] >> 4) << 8 | (data[i + 1] >> 4) << 4 | (data[i + 2] >> 4);
          let b = buckets.get(key);
          if (!b) buckets.set(key, b = [0, 0, 0, 0]);
          b[0]++; b[1] += data[i]; b[2] += data[i + 1]; b[3] += data[i + 2];
        }
      }
      if (nOp === 0 && nTr === 0) return false;
      if (nOp > nTr) {
        let best = null;
        for (const b of buckets.values()) if (!best || b[0] > best[0]) best = b;
        out[o] = Math.round(best[1] / best[0]);
        out[o + 1] = Math.round(best[2] / best[0]);
        out[o + 2] = Math.round(best[3] / best[0]);
        out[o + 3] = 255; // crisp pixel-art alpha
      }
      return true;
    };
    for (let by = 0; by < h2; by++) {
      for (let bx = 0; bx < w2; bx++) {
        const [gx0, gx1] = cx[bx];
        const [gy0, gy1] = cy[by];
        const o = (by * w2 + bx) * 4;
        // centre sample first (aliased borders live at cell edges),
        // full cell as fallback
        const ix = gx1 - gx0 >= 4 ? Math.max(1, Math.floor((gx1 - gx0) * 0.25)) : 0;
        const iy = gy1 - gy0 >= 4 ? Math.max(1, Math.floor((gy1 - gy0) * 0.25)) : 0;
        if (!vote(x0 + gx0 + ix, x0 + gx1 - ix, y0 + gy0 + iy, y0 + gy1 - iy, o)) {
          vote(x0 + gx0, x0 + gx1, y0 + gy0, y0 + gy1, o);
        }
      }
    }
    return { width: w2, height: h2, data: out };
  });

  // ---- 6) crop empty output borders (union across frames, so every
  // frame keeps identical dimensions and alignment) ----
  let ox0 = w2, oy0 = h2, ox1 = -1, oy1 = -1;
  for (const f of frames) {
    for (let y = 0; y < h2; y++) {
      for (let x = 0; x < w2; x++) {
        if (f.data[(y * w2 + x) * 4 + 3] > 0) {
          if (x < ox0) ox0 = x;
          if (x > ox1) ox1 = x;
          if (y < oy0) oy0 = y;
          if (y > oy1) oy1 = y;
        }
      }
    }
  }
  if (ox1 < 0) return null;
  const fw = ox1 - ox0 + 1, fh = oy1 - oy0 + 1;
  const cropped = (fw === w2 && fh === h2) ? frames : frames.map((f) => {
    const data=new Uint8ClampedArray(fw*fh*4);
    for(let y=0;y<fh;y++){
      const start=4*((y+oy0)*w2+ox0);
      data.set(f.data.subarray(start,start+4*fw),4*y*fw);
    }
    return {width:fw,height:fh,data};
  });

  const kAvg = (kx + ky) / 2;
  return {
    frames: cropped,
    k: kAvg,
    kLabel: Math.abs(kAvg - Math.round(kAvg)) < 0.05
      ? String(Math.round(kAvg))
      : kAvg.toFixed(2),
    trim: { x: x0, y: y0 },
    // map a point in ORIGINAL image coordinates to output-pixel coordinates
    // (used to carry custom pivots across the optimization)
    mapPoint: (mx, my) => {
      const lx = mx - x0, ly = my - y0;
      const ix = cx.findIndex(([lo, hi]) => lx >= lo && lx < hi);
      const iy = cy.findIndex(([lo, hi]) => ly >= lo && ly < hi);
      const rx = ix >= 0 ? ix : Math.round((lx - cx[0][0]) / kx);
      const ry = iy >= 0 ? iy : Math.round((ly - cy[0][0]) / ky);
      return {
        x: Math.max(0, Math.min(fw, rx - ox0)),
        y: Math.max(0, Math.min(fh, ry - oy0)),
      };
    },
  };
}

// single-image convenience wrapper (kept for API compatibility)
export function optimizeSpritePixels(pixels, options = {}) {
  const r = optimizeSpriteGroup([pixels], options);
  return r && { pixels: r.frames[0], k: r.k, kLabel: r.kLabel, trim: r.trim, mapPoint: r.mapPoint };
}


import {readFileSync} from 'node:fs';
const {width,height,frames,tolerance,grid,pivot}=JSON.parse(readFileSync(0,'utf8'));
const list=frames.map(s=>({width,height,data:new Uint8ClampedArray(Buffer.from(s,'base64'))}));
const optimized=grid ? optimizeSpriteGroup(list,{forceK:grid}) : null;
const result=(optimized?.frames??list).map(p=>mergeSimilarColors(p,tolerance));
process.stdout.write(JSON.stringify({width:result[0].width,height:result[0].height,grid:optimized?.k??1,
  pivot:pivot&&optimized?optimized.mapPoint(...pivot):null,
  frames:result.map(p=>Buffer.from(p.data).toString('base64'))}));
