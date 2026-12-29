// Blender Z 向上米制世界坐标 ↔ Pascal e5520a9f2 的右手系局部标注平面。
// 原版完整校验、投影、排版、圆弧、短弧、文字格式、图纸联动由 packages/ 提供。
import { createInterface } from 'node:readline'
import { pathToFileURL } from 'node:url'
import {
  ConstructionDimensionNode, constructionDimensionRequiredAnchorCount,
} from './packages/core/src/schema/nodes/construction-dimension.ts'
import {
  resolveConstructionDimensionLayout, resolveCircularConstructionDimensionLayout,
} from './packages/nodes/src/construction-dimension/geometry.ts'
import { resolveConstructionDimensionForDrawing } from './packages/nodes/src/construction-dimension/drawing-coordination.ts'
import { buildConstructionDimensionFloorplan } from './packages/nodes/src/construction-dimension/floorplan.ts'
import { formatConstructionLength } from './packages/nodes/src/shared/construction-length.ts'

const PLUS = (a,b) => a.map((x,i)=>x+b[i])
const DELTA = (a,b) => a.map((x,i)=>x-b[i])
const SCALE = (a,f) => a.map(x=>x*f)
const DOT = (a,b) => a.reduce((s,x,i)=>s+x*b[i],0)
const LEN = a => Math.hypot(...a)
const UNIT = a => {
  const d = LEN(a)
  if (d <= 1e-9) throw new Error('两个标注点重合，或基准线方向为零')
  return SCALE(a,1/d)
}
const idOf = value => value?.startsWith('construction-dimension_') ? value : 'construction-dimension_' + value
const validateVector = p => {
  if (!Array.isArray(p) || p.length!==3 || !p.every(Number.isFinite)) {
    throw new Error('锚点或基准线不是有效的三维坐标')
  }
  return p
}

function parseNode(request) {
  const {settings,points,id} = request
  const data = {...settings, type:'construction-dimension', id:idOf(id || 'workshop'),anchors:points}
  if (data.baseline) {
    // 先在三维空间核方向，降到局部平面后基准线始终是横轴。
    validateVector(data.baseline.origin)
    UNIT(validateVector(data.baseline.direction))
    data.baseline = {origin:[0,0],direction:[1,0]}
  } else {
    delete data.baseline
  }
  if (data.controllingDimensionId) data.controllingDimensionId=idOf(data.controllingDimensionId)
  const checked=ConstructionDimensionNode.safeParse(data)
  if (!checked.success) {
    const issue=checked.error.issues[0]
    throw new Error('Pascal 拒绝此标注参数 ' + issue.path.join('.') + '。' + issue.message)
  }
  return checked.data
}

function plane(origin, axis, towards) {
  const u=UNIT(axis)
  const tangent = a => DELTA(a,SCALE(u,DOT(a,u)))
  let v = tangent(towards || [0,0,1])
  if (LEN(v)<1e-8) v = tangent(Math.abs(u[0])<.75 ? [1,0,0] : [0,1,0])
  v=UNIT(v)
  return {
    project(p) {
      const d=DELTA(p,origin)
      return [DOT(d,u),0,DOT(d,v)]
    },
    world(p) {
      return PLUS(origin,PLUS(SCALE(u,p[0]),SCALE(v,p[1])))
    },
  }
}

function indices(node) {
  const count=constructionDimensionRequiredAnchorCount(node.mode)
  const continuous=node.chainMode==='continuous'
  const size=node.anchors.length
  if (size<count) throw new Error('圆弧和角度需要三点，中间点是圆心')
  if (node.mode==='coordinate') return node.anchors.slice(1).map((a,i)=>[0,i+1])
  if ((continuous ? (size-1)%(count-1) : size%count)!==0) {
    throw new Error('末组锚点不足，每组需要 '+count+' 点，连续标注要共用端点')
  }
  if (count===2) {
    const chain=resolveConstructionDimensionLayout(node,node.anchors)
    return chain.segments.map((_,i)=>continuous ? [i,i+1] : [2*i,2*i+1])
  }
  const result=[]
  for (let i=0;i+2<size;i+=continuous?2:3) result.push([i,i+1,i+2])
  return result
}

function makeSegment(node,world,base,unit,index) {
  const [a,b,c]=world
  const mode=node.mode
  const arc=mode==='arc-length' || mode==='angular'
  const line=mode==='linear' || mode==='chord'
  const origin=arc?b:line && base?base.origin:a
  const axis=arc?DELTA(a,b):line && base?base.direction:DELTA(b,a)
  const projection=plane(origin,axis,arc?DELTA(c,b):undefined)
  const points=world.map(projection.project)
  const circle=!line && mode!=='coordinate' ? resolveCircularConstructionDimensionLayout(mode,points) : null
  let offset=[0,0]
  if (arc) {
    if (!circle || LEN(DELTA(c,b))<1e-9 || Math.abs(circle.sweep)<1e-6) {
      throw new Error('圆心不能与端点重合，两条边不能重叠')
    }
    const mid=circle.startAngle+circle.sweep/2
    const radius=mode==='angular' ? Math.min(circle.radius,LEN(DELTA(c,b)))*.55 : circle.radius
    offset=[radius*Math.cos(mid),radius*Math.sin(mid)]
    if (base) {
      const projected=projection.project(base.origin)
      offset=[projected[0],projected[2]]
    }
  }
  const local={...node,anchors:points,baseline:{origin:offset,direction:[1,0]},
               metadata:{...node.metadata,suppressedDimensionSegmentIndexes:[]}}
  const context={nodes:{},viewState:{selected:false,unit,palette:{}},resolve(id){return this.nodes[id]}}
  const drawing=buildConstructionDimensionFloorplan(local,context)
  if (!drawing) throw new Error('Pascal 无法用这组锚点构造标注')
  const first=kind=>drawing.children.find(el=>el.kind===kind)
  const segment={value:0,label:'',path:[],center:null,witness:[],index}
  if (line) {
    const raw=resolveConstructionDimensionLayout(local,points).segments[0]
    const shown=first('dimension-string')?.segments[0]
    if (!shown || raw.value<=1e-9) throw new Error('两个点在基准线上的投影重合')
    segment.value=raw.value
    segment.label=shown.text
    segment.path=[raw.dimensionStart,raw.dimensionEnd].map(projection.world)
    for (const [i,p] of segment.path.entries()) {
      const step=DELTA(p,world[i])
      if (LEN(step)>Math.max(1.e-9,node.extensionStartGap)) {
        const dir=UNIT(step)
        segment.witness.push([PLUS(world[i],SCALE(dir,node.extensionStartGap)),
                              PLUS(p,SCALE(dir,node.extensionOvershoot))])
      }
    }
  } else if (mode==='coordinate') {
    const vector=DELTA(b,a)
    segment.path=[a,b]
    segment.value=vector
    const format=v=>formatConstructionLength(v,unit,'editor',node)
    const text='P'+(index+1)+' · '+vector.map((v,i)=>'XYZ'[i]+' '+format(v)).join(' · ')
    segment.label=node.prefix+(node.textOverride??text)+node.suffix
    segment.center=a
  } else {
    if (!circle) throw new Error('圆的直径不能为零')
    if (node.showCenterMark || mode==='center-mark') segment.center=projection.world(circle.center)
    if (mode==='center-mark') {
      segment.value=circle.radius
    } else if (!arc) {
      const dim=first('dimension')
      segment.path=[dim.dimensionStart,dim.dimensionEnd].map(projection.world)
      segment.value=mode==='radius'?circle.radius:circle.chordLength
      segment.label=dim.text
    } else {
      const rendered=first('path')
      const label=first('dimension-label')
      const m=rendered?.d.match(/\bA\s+([0-9.eE+-]+)/)
      if (!m || !Number.isFinite(Number(m[1]))) throw new Error('上游圆弧路径已变，请检查标注')
      const radius=Number(m[1])
      for (let i=0;i<=48;i++) {
        const angle=circle.startAngle+circle.sweep*i/48
        segment.path.push(projection.world([circle.center[0]+radius*Math.cos(angle),circle.center[1]+radius*Math.sin(angle)]))
      }
      const lines=drawing.children.filter(p=>p.kind==='line')
      segment.witness=lines.slice(0,base?3:2).map(p=>[
        projection.world([p.x1,p.y1]),projection.world([p.x2,p.y2]),
      ])
      segment.value=mode==='angular'?Math.abs(circle.sweep)*180/Math.PI:circle.arcLength
      if (base) segment.labelPoint=projection.world([label.cx,label.cy])
      segment.label=label.text
    }
  }
  // 原图纸的毫米默认不印单位。工坊可让米、毫米混排，所以在数值后注明。
  if (unit==='metric' && node.metricNotation==='millimeters' && !node.textOverride &&
      !['angular','center-mark'].includes(mode)) segment.label+=' mm'
  if (node.textOverride && segment.label) segment.label+=' *'
  return segment
}

export function measure(request) {
  const initial=parseNode(request)
  const nodes = {[initial.id]:initial}
  const drawingType = request.drawing || initial.drawingType
  if (request.controller) {
    const control=parseNode(request.controller)
    nodes[control.id]=control
  }
  const node=resolveConstructionDimensionForDrawing({node:initial,nodes,drawingType})
  if (!node) return []
  const skip=new Set(node.metadata?.suppressedDimensionSegmentIndexes||[])
  const unit=request.settings?.unit || 'metric'
  if (unit!=='metric' && unit!=='imperial') throw new Error('请使用公制或英制')
  const baseline=node.anchors===initial.anchors ? request.settings?.baseline : request.controller?.settings?.baseline
  const result=[]
  for (const [index,ids] of indices(node).entries()) {
    if (!skip.has(index)) result.push(makeSegment(node,ids.map(i=>node.anchors[i]),baseline,unit,index))
  }
  return result
}

if (process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href) {
  const lines=createInterface({input:process.stdin,crlfDelay:Infinity})
  for await (const line of lines) {
    try {
      const value=measure(JSON.parse(line))
      process.stdout.write(JSON.stringify({ok:true,value})+'\n')
    } catch (error) {
      process.stdout.write(JSON.stringify({ok:false,message:String(error?.message||error)})+'\n')
    }
  }
}
