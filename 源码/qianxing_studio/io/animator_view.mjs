// 本地 Interverse/miliastra-animator 的无窗口视图接口。原版模块由宿主从本机按名单加载。
// 不构造浏览器控件，不触发界面事件。工程里只有原生 ui.graph 能保存曲线视图。
// 参数用 [] 或 [{...}]，时间用秒，坐标和宽高用画布逻辑像素。
export const VIEW_COMMANDS = Object.freeze([
  'timeline.view', 'timeline.rows', 'timeline.keyRange', 'timeline.fitTimeRange',
  'timeline.rangeVisible', 'timeline.frameAnimation', 'timeline.frameAll', 'timeline.frameSelected',
  'timeline.selectAllKeys', 'timeline.xOf', 'timeline.timeAt', 'timeline.rowAt', 'timeline.yOfRow',
  'timeline.keyAt', 'timeline.locate', 'timeline.snap', 'timeline.snapDelta',
  'timeline.keysInBox', 'timeline.selectBox',
  'graph.state', 'graph.groups', 'graph.visibleChannels', 'graph.toggleSet', 'graph.unitText',
  'graph.view', 'graph.saveView', 'graph.resetView', 'graph.frameAll', 'graph.frameSelected',
  'graph.frameChannels', 'graph.frameClip', 'graph.rangeOf', 'graph.fitView', 'graph.applyRange',
  'graph.xOf', 'graph.timeAt', 'graph.yOf', 'graph.valueAt', 'graph.norm', 'graph.niceStep',
  'graph.axisLabel', 'graph.snapTime', 'graph.snapValue', 'graph.snapDelta', 'graph.remapRef',
  'graph.sampleChannel', 'graph.points', 'graph.hitPoint', 'graph.curveAt',
  'graph.pointsInBox', 'graph.selectBox', 'graph.selectAllVisible'
])

function check(ok, message) {
  if (!ok) throw new Error(message)
}
function object(v, name) {
  check(v && typeof v === 'object' && !Array.isArray(v), name + ' 需要对象')
  return v
}
function num(v, name) {
  check(Number.isFinite(v), name + ' 需要有限数值')
  return v
}
function positive(v, name) {
  check(num(v, name) > 0, name + ' 必须大于零')
  return v
}
function flag(v, fallback = false) {
  if (v === undefined) return fallback
  check(typeof v === 'boolean', '开关需要 true 或 false')
  return v
}
function id(v) {
  check(typeof v === 'string' && v.length, '请给出节点、通道或关键点的标识')
  return v
}
function ids(v) {
  check(Array.isArray(v), 'ids 需要通道标识列表')
  return v.map(id)
}
function box(a) {
  return ['x0', 'y0', 'x1', 'y1'].map(k => num(a[k], k))
}
function span(range, graph = false) {
  const r = object(range, 'range')
  check(num(r.t0, 't0') <= num(r.t1, 't1'), '时间范围逆序')
  if (graph) check(num(r.v0, 'v0') <= num(r.v1, 'v1'), '数值范围逆序')
  return r
}
function viewport(a) {
  return a.view === undefined ? {} : object(a.view, 'view')
}
function skipPaint() {}   // 仅去掉画布重绘。适配、范围、选择等仍调用本地原型。

export async function makeView(editor, load) {
  const { Timeline } = await load('ui/timeline')
  const { GraphEditor } = await load('ui/graph-editor')
  const time = await load('ui/timeline-fit')
  const plot = await load('ui/graph-geom')
  const clips = await load('anim/clips')
  const curves = await load('anim/curves')
  const current = () => clips.activeClip(editor.project)
  const ui = () => editor.outlinerState().graph

  // Timeline 的缩放和纵向滚动没有原生工程字段。每次都从本次参数或原版自动适配开始。
  function sheet(a) {
    const view = viewport(a)
    const tl = Object.create(Timeline.prototype)
    const scroll = num(a.scrollY ?? view.scrollY ?? 0, 'scrollY')
    check(scroll >= 0, 'scrollY 不得小于零')
    Object.assign(tl, { editor, draw: skipPaint, mode: 'dope', rows: [], scrollY: scroll })
    return tl
  }

  function fitSheet(tl, a) {
    const view = viewport(a)
    tl.w = positive(a.width ?? view.width, 'width')
    tl.maybeAutoFrame()
    check(!tl.frameWhenSized, '时间轴过窄，请留出标签外至少 40 像素的关键帧区域')
    tl.t0 = num(a.t0 ?? view.t0 ?? tl.t0, 't0')
    tl.pxPerSec = positive(a.pxPerSec ?? view.pxPerSec ?? tl.pxPerSec, 'pxPerSec')
    tl.scrollY = a.scrollY ?? view.scrollY ?? tl.scrollY
  }

  function sheetView(tl) {
    return { width: tl.w, t0: tl.t0, pxPerSec: tl.pxPerSec, scrollY: tl.scrollY }
  }
  function middle(tl, i) {
    return (tl.yOfRow(i) + tl.yOfRow(i + 1)) / 2
  }
  function sheetSelection(tl, clip, a) {
    // 原生行布局与 allKeys 提供所有候选，汇总行和节点行选中的同一帧只返回一次。
    const rect = box(a)
    if (!clip) return []
    const summary = tl.rows.findIndex(row => row.kind === 'summary')
    const rowByNode = new Map()
    tl.rows.forEach((row, i) => { if (row.node) rowByNode.set(row.node.id, i) })
    const keys = []
    for (const k of clips.allKeys(clip)) {
      const ref = clips.keyRef(k.nodeId, k.channel, k.t)
      const x = tl.xOf(k.t)
      for (const i of [summary, rowByNode.get(k.nodeId)]) {
        if (i >= 0) keys.push({ x, y: middle(tl, i), ref })
      }
    }
    return [...new Set(plot.pointsInBox(keys, ...rect).map(k => k.ref))]
  }

  function timeline(op, a) {
    const tl = sheet(a)
    const clip = current()
    const full = () => time.keyRange(clip)
    const snap = t => flag(a.free) ? clips.snapTime(t) : tl.snap(t)
    switch (op) {
      case 'timeline.selectAllKeys':
        tl.selectAllKeys()
        return [...editor.selectedKeys]
      case 'timeline.keyRange': return full()
      case 'timeline.snap': return snap(num(a.t, 't'))
      case 'timeline.snapDelta': {
        const dt = num(a.dt, 'dt')
        return flag(a.free) ? clips.snapTime(dt) : tl.snapDelta(dt)
      }
    }
    tl.buildRows()
    switch (op) {
      case 'timeline.rows':
        return tl.rows.map((r, row) => ({
          row, kind: r.kind, id: r.node?.id ?? null, label: r.node?.name ?? r.label,
          depth: r.depth ?? 0, y: tl.yOfRow(row), centerY: middle(tl, row),
          pos: r.tr?.pos.length ?? 0, rot: r.tr?.rot.length ?? 0
        }))
      case 'timeline.yOfRow': {
        check(Number.isInteger(a.row) && a.row >= 0 && a.row < tl.rows.length, '时间轴行号越界')
        return tl.yOfRow(a.row)
      }
      case 'timeline.rowAt': return tl.rowAt(num(a.y, 'y'))
    }
    fitSheet(tl, a)
    const width = tl.w - tl.xOf(tl.t0)
    switch (op) {
      case 'timeline.frameAnimation': tl.frameAnimation(); break
      case 'timeline.frameAll': tl.frameAll(); break
      case 'timeline.frameSelected': tl.frameSelected(); break
      case 'timeline.view': break
      case 'timeline.fitTimeRange': {
        const options = {}
        for (const field of ['defaultSpan', 'minSpan', 'zoomMin', 'zoomMax']) {
          if (a[field] !== undefined) options[field] = positive(a[field], field)
        }
        if (a.pad !== undefined) options.pad = num(a.pad, 'pad')
        Object.assign(tl, time.fitTimeRange(a.range === undefined ? full() : span(a.range), width, options))
        break
      }
      case 'timeline.rangeVisible':
        return time.rangeVisible(a.range === undefined ? full() : span(a.range), tl, width,
          a.margin === undefined ? undefined : num(a.margin, 'margin'))
      case 'timeline.xOf': return tl.xOf(num(a.t, 't'))
      case 'timeline.timeAt': return tl.timeAt(num(a.x, 'x'))
      case 'timeline.keyAt': return tl.keyAt(num(a.x, 'x'), num(a.y, 'y'))
      case 'timeline.locate': {
        check([a.t, a.frame, a.x].filter(v => v !== undefined).length === 1, '定位只需 t、frame、x 中的一项')
        const t = a.x !== undefined ? tl.timeAt(num(a.x, 'x')) :
          a.frame !== undefined ? editor.timeOfFrame(num(a.frame, 'frame')) : num(a.t, 't')
        const result = { t, frame: editor.frameOf(t), x: tl.xOf(t), snapped: snap(t) }
        if (a.row !== undefined) {
          check(Number.isInteger(a.row) && tl.rows[a.row], '时间轴行号越界')
          result.y = middle(tl, a.row)
          result.hit = tl.keyAt(result.x, result.y)
        }
        return result
      }
      case 'timeline.keysInBox':
      case 'timeline.selectBox': {
        const refs = sheetSelection(tl, clip, a)
        if (op === 'timeline.selectBox' && clip) editor.selectKeys(refs, flag(a.add) ? 'add' : 'replace')
        return refs
      }
      default: throw new Error('不支持的时间轴命令')
    }
    return sheetView(tl)
  }

  function graphContext(a) {
    const g = Object.create(GraphEditor.prototype)
    const options = a.snap === undefined ? {} : object(a.snap, 'snap')
    Object.assign(g, {
      editor, draw: skipPaint, selChannels: new Set(ids(a.ids ?? [])),
      activePoint: a.activePoint == null ? null : id(a.activePoint),
      snap: { frames: flag(options.frames, true), keys: flag(options.keys), values: flag(options.values) },
      view: {}
    })
    return g
  }
  function graphView(g, a) {
    const v = viewport(a)
    // 上游 GraphEditor 以图内宽高 w/h 保存像素换算，外部 width/height 包含标尺。
    const left = num(v.left ?? 46, 'view.left')
    const top = num(v.top ?? 22, 'view.top')
    g.W = positive(a.width ?? (v.w + left), 'width')
    g.H = positive(a.height ?? (v.h + top), 'height')
    g.view = { left, top, w: positive(g.W - left, '绘图区宽度'), h: positive(g.H - top, '绘图区高度') }
    g.maybeAutoFrame()
    for (const k of ['t0', 'vCenter', 'pxPerSec', 'pxPerUnit']) {
      const value = a[k] ?? v[k] ?? g.view[k]
      g.view[k] = k.startsWith('px') ? positive(value, k) : num(value, k)
    }
  }
  function channels(g) {
    return g.groups.flatMap(row => row.channels)
  }
  function channel(g, raw) {
    const wanted = id(raw)
    const found = channels(g).find(c => c.id === wanted)
    check(found, '当前动作中没有通道 ' + wanted)
    return found
  }
  function channelData(g, c) {
    return { ...c, label: g.channelLabel(c), color: g.colorOf(c), active: g.ui.active === c.id }
  }
  function dataFor(g, ch) {
    const keys = current().tracks[ch.nodeId][ch.ch]
    const euler = ch.ch === 'rot' ? curves.trackEuler(keys) : null
    return { keys, euler, norm: g.norm(ch, keys, euler) }
  }
  function inView(g) {
    const list = g.visibleChannels()
    const active = list.find(ch => ch.id === g.ui.active)
    return active ? [...list.filter(ch => ch !== active), active] : list
  }
  function samples(g, ch, a) {
    const { keys, euler, norm } = dataFor(g, ch)
    const v = g.view
    const start = num(a.tStart ?? (plot.timeAt(v, v.left) - 0.5), 'tStart')
    const end = num(a.tEnd ?? (plot.timeAt(v, g.W) + 0.5), 'tEnd')
    check(start <= end, '采样时间范围逆序')
    const raw = plot.sampleChannel(keys, ch.ch, ch.comp, euler, start, end, v.pxPerSec)
    return raw.map(s => ({ ...s, x: plot.xOf(v, s.t), y: plot.yOf(v, norm.map(s.v)) }))
  }
  function points(g) {
    const result = []
    for (const ch of inView(g)) {
      const { keys, euler, norm } = dataFor(g, ch)
      for (const [index, key] of keys.entries()) {
        const x = plot.xOf(g.view, key.t)
        // 与本地 GraphEditor 的点拾取区域一致，保留两边各八像素的半露点。
        if (x < g.view.left - 8 || x > g.W + 8) continue
        const v = curves.keyValue(key, ch.ch, ch.comp, euler?.[index])
        const ref = curves.pointRef(ch.nodeId, ch.ch, key.t, ch.comp)
        const selected = editor.isPointSelected(clips.keyRef(ch.nodeId, ch.ch, key.t), ch.comp)
        result.push({ id: ch.id, ref, selected, unit: ch.unit, t: key.t, v, x, y: plot.yOf(g.view, norm.map(v)) })
      }
    }
    return result
  }

  function graph(op, a) {
    const g = graphContext(a)
    switch (op) {
      case 'graph.state': return ui()
      case 'graph.toggleSet':
        check(a.which === 'hidden' || a.which === 'collapsed', 'which 需要 hidden 或 collapsed')
        g.toggleSet(a.which, id(a.id))
        return ui()
      case 'graph.niceStep':
        return plot.niceStep(positive(a.pxPerUnit ?? a.view?.pxPerUnit, 'pxPerUnit'),
          a.minPx === undefined ? undefined : positive(a.minPx, 'minPx'))
      case 'graph.axisLabel': return g.axisLabel(num(a.value, 'value'), positive(a.step, 'step'))
      case 'graph.snapTime': return g.snapTime(num(a.t, 't'))
      case 'graph.snapValue':
        check(a.unit === 'm' || a.unit === 'deg', 'unit 需要 m 或 deg')
        return g.snapValue(num(a.value, 'value'), a.unit)
      case 'graph.snapDelta':
        if (g.snap.keys && g.activePoint) {
          const p = curves.parsePointRef(g.activePoint)
          check(current() && editor.keyOf(p.keyRef) && [0, 1, 2].includes(p.comp), 'activePoint 不是当前动作的曲线点')
          const px = a.pxPerSec ?? a.view?.pxPerSec
          if (px === undefined) graphView(g, a)
          else g.view.pxPerSec = positive(px, 'pxPerSec')
        }
        return g.snapDelta(num(a.dt, 'dt'))
      case 'graph.remapRef': {
        const ref = id(a.ref)
        const p = curves.parsePointRef(ref)
        check(p.nodeId && ['pos', 'rot'].includes(p.ch) && Number.isFinite(p.t) &&
          [0, 1, 2].includes(p.comp), 'ref 需要曲线点标识')
        return g.remapRef(ref, num(a.dt, 'dt'))
      }
    }
    g.buildGroups()
    switch (op) {
      case 'graph.selectAllVisible':
        g.selectAllVisible()
        return editor.selectedPoints()
      case 'graph.visibleChannels': return g.visibleChannels().map(c => channelData(g, c))
      case 'graph.unitText': return g.unitText()
      case 'graph.groups': {
        const visible = new Set(g.visibleChannels().map(c => c.id))
        return g.groups.map(row => ({
          nodeId: row.nodeId, name: row.node?.name ?? row.nodeId, driven: row.driven?.id ?? null,
          collapsed: g.ui.collapsed.has(row.nodeId),
          channels: row.channels.map(c => ({ ...channelData(g, c), visible: visible.has(c.id) }))
        }))
      }
      case 'graph.rangeOf': {
        const list = a.ids === undefined ? g.visibleChannels() : ids(a.ids).map(c => channel(g, c))
        return g.rangeOf(list, { selectedOnly: flag(a.selectedOnly) })
      }
      case 'graph.norm': {
        const { norm } = dataFor(g, channel(g, a.id))
        const out = { scale: norm.scale }
        if (a.value !== undefined) out.mapped = norm.map(num(a.value, 'value'))
        if (a.mapped !== undefined) out.value = norm.unmap(num(a.mapped, 'mapped'))
        return out
      }
    }
    graphView(g, a)
    const v = g.view
    switch (op) {
      case 'graph.view': break
      case 'graph.saveView': g.saveView(); break
      case 'graph.resetView': g.resetView(); break
      case 'graph.frameAll': g.frameAll(); break
      case 'graph.frameSelected': g.frameSelected(); break
      case 'graph.frameChannels': g.frameChannels(ids(a.ids)); break
      case 'graph.frameClip': g.frameClip(); break
      case 'graph.applyRange': g.applyRange(span(a.range, true)); break
      case 'graph.fitView': {
        const opts = {}
        if (a.marginPx !== undefined) opts.marginPx = num(a.marginPx, 'marginPx')
        if (a.minSpan !== undefined) opts.minSpan = positive(a.minSpan, 'minSpan')
        return plot.fitView(v, span(a.range, true), opts)
      }
      case 'graph.xOf': return plot.xOf(v, num(a.t, 't'))
      case 'graph.timeAt': return plot.timeAt(v, num(a.x, 'x'))
      case 'graph.yOf': {
        const value = num(a.value, 'value')
        return plot.yOf(v, a.id === undefined ? value : dataFor(g, channel(g, a.id)).norm.map(value))
      }
      case 'graph.valueAt': {
        const value = plot.valueAt(v, num(a.y, 'y'))
        return a.id === undefined ? value : dataFor(g, channel(g, a.id)).norm.unmap(value)
      }
      case 'graph.sampleChannel': return samples(g, channel(g, a.id), a)
      case 'graph.curveAt': {
        g.curves = inView(g).map(ch => ({ ch, poly: samples(g, ch, {}) }))
        const hit = g.curveAt(num(a.x, 'x'), num(a.y, 'y'), positive(a.tol ?? 6, 'tol'))
        return hit ? channelData(g, hit.ch) : null
      }
      case 'graph.points': return points(g)
      case 'graph.hitPoint':
        return plot.hitPoint(points(g), num(a.x, 'x'), num(a.y, 'y'), positive(a.r ?? 6, 'r'))
      case 'graph.pointsInBox':
      case 'graph.selectBox': {
        const found = plot.pointsInBox(points(g), ...box(a))
        if (op === 'graph.selectBox' && current()) {
          editor.selectCurvePoints(found.map(p => p.ref), flag(a.add) ? 'add' : 'replace')
          if (found.length) editor.setGraphUI({ active: found[0].id })
          return found.map(p => p.ref)
        }
        return found
      }
      default: throw new Error('不支持的曲线视图命令')
    }
    return { ...g.view }
  }

  return (op, args = []) => {
    check(VIEW_COMMANDS.includes(op), '没有开放这个视图命令')
    check(Array.isArray(args) && args.length <= 1, '视图参数为 [] 或 [{…}]')
    const params = args.length ? object(args[0], 'args[0]') : {}
    return op.startsWith('timeline.') ? timeline(op, params) : graph(op, params)
  }
}
