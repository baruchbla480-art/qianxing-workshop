// Keep Pascal node identities while editing a candidate. Blender assigns the new copy's IDs.
import { createInterface } from 'node:readline'
import { FenceNode, initializeWallLayout, registerBuiltinEditRules } from '@pascal-app/core'
import { applyMutation, describeVariant, mulberry32 } from './packages/mcp/src/tools/variants/mutations.ts'
import { createFenceParts, createFencePartGeometry, generateFenceSlotGeometries } from './packages/nodes/src/fence/geometry-parts.ts'

registerBuiltinEditRules()
const choices = new Set(['wall-thickness','wall-height','zone-labels','room-proportions','open-plan','door-positions','fence-style'])

function fenceParts(input) {
  const fence = FenceNode.parse(input)
  const result = []
  const reports = {}
  const attributes = (geo) => {
    geo.computeBoundingBox()
    return { min: geo.boundingBox.min.toArray(), max: geo.boundingBox.max.toArray(),
             count: geo.getAttribute('position').count }
  }
  if (fence.features?.length) throw Error('带闸门时需按开启范围单独摆放')
  for (const [slot, parts] of Object.entries(createFenceParts(fence))) {
    for (const part of parts) {
      const geo = createFencePartGeometry(part)
      const vertices = geo.getAttribute('position')
      const unique = new Map()
      for (let i=0;i<vertices.count;i++) {
        const xyz = [vertices.getX(i),vertices.getY(i),vertices.getZ(i)]
        if (!xyz.every(Number.isFinite)) throw Error('围栏原几何出现非有限值')
        unique.set(xyz.join(','),xyz)
      }
      const {geometry, ...properties} = part
      result.push({slot, ...properties, points:Array.from(unique.values())})
      geo.dispose()
    }
  }
  for (const [slot,geo] of Object.entries(generateFenceSlotGeometries(fence))) {
    // 工坊 2026-12-27。Pascal 未使用的栏杆槽返回空 BufferGeometry。
    // 只允许原始零件清单同样为空的槽没有顶点，避免漏件被当成空槽。
    if (!geo.getAttribute('position')?.count) {
      if (result.some(part => part.slot === slot)) throw Error('围栏有零件但缺少槽顶点 ' + slot)
      reports[slot] = { count: 0, min: null, max: null }
    } else {
      reports[slot] = attributes(geo)
    }
    geo.dispose()
  }
  return {parts:result,reports}
}

function run(r) {
  if (r.action==='fence') return fenceParts(r.fence)
  const {graph,count=3,vary=['wall-thickness','wall-height'],seed=0,fresh=false}=r
  if (!Number.isSafeInteger(seed) || !Number.isInteger(count) || count<1 || count>10) throw Error('请给 1 到 10 个变体和整数种子')
  if (!Array.isArray(vary)||!vary.length||vary.some(k=>!choices.has(k))) throw Error('请核对允许变化的部位')
  if (!graph?.nodes || !Array.isArray(graph.rootNodeIds)) throw Error('缺少节点或根部位')
  if (fresh) initializeWallLayout(Object.values(graph.nodes))
  const variants=[]
  // A seed can pick the same dimensions as its predecessor. Keep each actual
  // seed so an individual result is reproducible in isolation.
  const seen=new Set([JSON.stringify(graph)])
  for (let i=0;i<Math.max(32,count*8) && variants.length<count;i++) {
    // The upstream Park–Miller first sample barely varies for consecutive
    // seeds. Stratify it while preserving the user's first seed exactly.
    const choice=i===0 ? seed : (Math.abs(seed)%2147483647+i*2654435761)%2147483647
    let candidate=structuredClone(graph)
    const rng=mulberry32(choice)
    for (const kind of vary) candidate=applyMutation(candidate,rng,kind)
    const nodes=Object.values(candidate.nodes)
    const signature=JSON.stringify(candidate)
    if (seen.has(signature)) continue
    seen.add(signature)
    variants.push({index:variants.length,seed:choice,graph:candidate,nodeCount:nodes.length,description:describeVariant(candidate,vary)})
  }
  return variants
}
for await (const line of createInterface({input:process.stdin,crlfDelay:Infinity})) {
  try {process.stdout.write(JSON.stringify({ok:true,value:run(JSON.parse(line))})+'\n')}
  catch(e) {process.stdout.write(JSON.stringify({ok:false,message:e.message})+'\n')}
}
