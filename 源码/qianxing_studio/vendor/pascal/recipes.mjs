/** 工坊配方入口。只接 JSON 数据，Pascal 原版负责约束、表达式、关节树、几何和扫参。 */
import { createInterface } from 'node:readline'
import { registerHooks } from 'node:module'
import { parseRecipe, evaluateRecipe, finitePoseFraction, motionTimeline, shapeBounds }
  from './packages/core/src/procedural-items/recipe.ts'
import { validateDesign, describeDesignSchema } from './packages/core/src/procedural-items/design.ts'
import { motionAxis } from './packages/core/src/procedural-items/joints.ts'
import { IDENTITY_POSE, composePoses, hingePose, eulerPose, posePoint, boundsOf, matrixEuler }
  from './packages/core/src/procedural-items/spatial.ts'

// 公共解析器已提供 Three 主模块，只有这个节点的两个 addons 别名需要附加映射。
const renderer = new URL('./packages/nodes/src/procedural-item/recipe.ts', import.meta.url)
const addons = new Map(['geometries/RoundedBoxGeometry.js', 'utils/BufferGeometryUtils.js']
  .map(s => ['three/addons/' + s, new URL('./deps/three/examples/jsm/' + s, import.meta.url).href]))
const hook = registerHooks({
  resolve(specifier, context, next) {
    if (context.parentURL === renderer.href && addons.has(specifier)) {
      return { shortCircuit: true, url: addons.get(specifier) }
    }
    return next(specifier, context)
  },
})
const { buildProceduralRecipe } = await import(renderer)
hook.deregister()

// placeParts 已计入各关节的静止值。只在生成的静态姿态上叠加相对增量。
function poseOf(evaluation, options) {
  const byId = new Map(evaluation.motions.map(m => [m.id, m]))
  const transforms = Object.create(null)
  const pivots = Object.create(null)
  const settings = options.pose ?? 0
  const timeline = motionTimeline(evaluation)
  const calculate = id => {
    if (id === undefined) return IDENTITY_POSE
    if (Object.hasOwn(transforms, id)) return transforms[id]
    const m = byId.get(id)
    if (!m) throw new Error('找不到关节组 ' + id)
    const parent = calculate(m.parent)
    const fraction = typeof settings === 'number' ? settings :
      settings[id] ?? settings[m.partId] ?? settings['*'] ?? 0
    if (!Number.isFinite(fraction) || fraction < 0 || fraction > 1)
      throw new Error(m.id + ' 的开合程度应为 0 到 1')
    const axis = motionAxis(m)
    const spin = m.kind === 'spin'
    const amount = options.time === undefined
      ? fraction * (spin ? Math.sign(m.amount) * 2 * Math.PI : m.amount)
      : (spin ? options.time * m.amount : m.amount * finitePoseFraction(m, options.time))
    let pivot = m.pivot
    const anchor = options.pivots?.[id] ?? options.pivots?.[m.partId]
    if (anchor) {
      if (m.kind === 'slide') throw new Error(id + ' 是滑轨，不需要门轴')
      const boxes = evaluation.shapes.filter(s => s.motionGroup === id &&
        (s.partId === m.partId || anchor.includeChildren) &&
        (!anchor.shape || s.id === anchor.shape || s.id.split(':')[2] === anchor.shape)).map(shapeBounds)
      if (!boxes.length) throw new Error(id + ' 的轴没有对应的子件')
      const box = boundsOf(boxes.flatMap(b => [b.min, b.max]))
      pivot = box.min.map((v, i) => v + box.dimensions[i] * anchor.at[i])
    }
    const increment = m.kind === 'slide'
      ? { r: IDENTITY_POSE.r, t: axis.map(v => v * amount) }
      : hingePose(pivot, axis, amount)
    const result = composePoses(parent, increment)
    pivots[id] = { rest: pivot, position: posePoint(parent, pivot), amount, axis }
    transforms[id] = result
    return result
  }
  for (const m of evaluation.motions) calculate(m.id)
  const shapes = evaluation.shapes.map(s =>
    composePoses(calculate(s.motionGroup), eulerPose(s.position, s.rotation)))
  const lights = evaluation.lights.map(l => posePoint(calculate(l.motionGroup), l.position))
  const surfaces = evaluation.surfaces.map(s => eulerPose(s.position, s.rotation))
  const rest = evaluation.shapes.map(s => eulerPose(s.position, s.rotation))
  return { shapes, lights, surfaces, transforms, pivots, timeline, rest }
}

function template(s, source) {
  if (s.primitive === 'box') return 'box'
  if (s.primitive === 'ellipsoid') return 'sphere'
  if (s.primitive !== 'cylinder' || s.open || s.segments !== undefined ||
      source.inner !== undefined || source.arc !== undefined) return null
  if (source.topScale === undefined || source.topScale === 1) return 'cylinder'
  if (source.topScale === 0) return 'cone'
  return null
}

function sourceShapes(recipe, evaluation) {
  const parts = new Map(recipe.parts.map(p => [p.id, new Map(p.shapes.map(s => [s.id, s]))]))
  return evaluation.shapes.map(s => template(s, parts.get(s.partId).get(s.id.split(':')[2])))
}

function pack(built, kinds, includeAll) {
  const meshes = Object.create(null)
  const indices = new Map(built.evaluation.shapes.map((s, index) => [s.id, index]))
  for (const batch of built.batches) {
    const encode = (key, begin, end) => {
      const attr = batch.geometry.getAttribute(key)
      const a = attr.array
      const stride = attr.itemSize * 3 * a.BYTES_PER_ELEMENT
      if (a.BYTES_PER_ELEMENT !== 4 || batch.geometry.index) throw new Error('原版网格布局变化')
      return Buffer.from(a.buffer, a.byteOffset + begin * stride, (end - begin) * stride).toString('base64')
    }
    let begin = 0
    for (const { shapeId, end } of batch.ranges) {
      if (includeAll || !kinds[indices.get(shapeId)]) {
        meshes[shapeId] = { count: end - begin, position: encode('position', begin, end),
          normal: encode('normal', begin, end), uv: encode('uv', begin, end) }
      }
      begin = end
    }
    batch.geometry.dispose()
    batch.motionGeometry?.dispose()
  }
  for (const group of built.rest ?? []) group.geometry.dispose()
  return meshes
}

function fit(recipe, parameters, options) {
  const evaluation = evaluateRecipe(recipe, parameters)
  const pose = poseOf(evaluation, options)
  const needs = evaluation.shapes.length + evaluation.lights.length
  if (needs > options.budget) throw new Error('这套配方需要 ' + needs + ' 件，超出预算 ' + (needs - options.budget) + ' 件')
  let bounds
  if (options.space) {
    const boxes = evaluation.shapes.map((s, i) => shapeBounds({ ...s,
      position: pose.shapes[i].t, rotation: matrixEuler(pose.shapes[i].r) }))
    bounds = boundsOf(boxes.flatMap(b => [b.min, b.max]))
    const dimensions = [bounds.dimensions[0], bounds.dimensions[2], bounds.dimensions[1]]
    for (let i = 0; i < 3; i++) {
      const excess = dimensions[i] - options.space[i]
      if (excess > 1e-9)
        throw new Error('XYZ'[i] + ' 方向需要 ' + dimensions[i].toPrecision(8) + ' 米，还差 ' +
          Number((excess * 1000).toPrecision(8)) + ' 毫米')
    }
  }
  return { evaluation, pose, bounds, needs }
}

// 约束、条件和重复都参与试算。按步长自大到小找，不能假定允许区间连续。
function maximum(recipe, parameters, options, key, deadline) {
  const p = recipe.parameters.find(item => item.id === key)
  if (!p) throw new Error('找不到参数 ' + key)
  const result = { id: key, label: p.label, min: p.min, max: p.max, step: p.step,
    unit: p.unit, requested: parameters[key] ?? p.default, trials: 0 }
  const n = Math.floor((p.max - p.min) / p.step + 1e-10)
  if (!Number.isSafeInteger(n)) return { ...result, status: 'precision' }
  let last = null
  for (let i = n + 1; i >= 0; i--) {
    if (performance.now() > deadline) return { ...result, status: 'timeout' }
    const value = i === n + 1 ? p.max : Math.max(p.min, Math.min(p.max,
      Number((p.min + p.step * i).toPrecision(15))))
    if (last === value) continue
    last = value
    result.trials++
    try {
      const { needs } = fit(recipe, { ...parameters, [key]: value }, options)
      return { ...result, status: 'feasible', maximum: value, needs }
    } catch (error) {
      result.limiting = String(error.message)
    }
  }
  return { ...result, status: 'none' }
}

function execute(request) {
  const { cmd, recipe: raw, parameters = {}, options = {} } = request
  if (cmd === 'schema') return describeDesignSchema()
  if (cmd === 'validate') return validateDesign(raw, { parameters })
  const recipe = parseRecipe(raw)
  if (cmd === 'parse') return recipe
  if (cmd === 'limit') {
    const until = performance.now() + 10000
    return request.keys.map(key => maximum(recipe, parameters, options, key, until))
  }
  if (cmd !== 'evaluate' && cmd !== 'build') throw new Error('未知的配方操作')
  const result = fit(recipe, parameters, options)
  const kinds = sourceShapes(recipe, result.evaluation)
  if (cmd === 'evaluate') return { ...result, kinds }
  if (!request.allMeshes && kinds.every(Boolean)) return { ...result, kinds, meshes: {} }
  const built = buildProceduralRecipe({ recipe, parameters })
  const meshes = pack(built, kinds, Boolean(request.allMeshes))
  return { ...result, kinds, meshes }
}

for await (const line of createInterface({ input: process.stdin, crlfDelay: Infinity })) {
  try {
    const value = execute(JSON.parse(line))
    process.stdout.write(JSON.stringify({ ok: true, value }) + '\n')
  } catch (error) {
    const message = error.issues ? error.issues.slice(0, 20)
      .map(issue => issue.path.join('.') + ' ' + issue.message).join(' · ') : String(error.message)
    process.stdout.write(JSON.stringify({ ok: false, message }) + '\n')
  }
}
