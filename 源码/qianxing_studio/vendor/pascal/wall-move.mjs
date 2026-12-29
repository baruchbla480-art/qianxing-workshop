// 用 Pascal 的墙体编辑事务计算移动几何。只处理安装包里的模块和每行 JSON。
import { createInterface } from 'node:readline'
import { initializeWallLayout, registerBuiltinEditRules } from './core.mjs'
import { registerHooks } from 'node:module'
// 工坊底稿没有楼板节点，楼层取原稿的实际高度。只隔离编辑器专用的图形界面和 Zustand 楼板宿主查询。
const editor=new URL('./packages/core/src/commands/structure/wall-edit.ts',import.meta.url).href
registerHooks({resolve(specifier, context, next) {
  if ((specifier==='./terrain-source' && context.parentURL?.startsWith(new URL('./packages/core/src/lib/',import.meta.url).href)) ||
      (context.parentURL===editor && ['../../hooks/spatial-grid/support-host-patch','../../procedural-items'].includes(specifier)))
    return {shortCircuit:true,url:new URL('./level-floor.mjs',import.meta.url).href}
  return next(specifier,context)
}})
const {readWallLevel,planWallLines,wallDoubledBy}=await import(editor)
import { applyToScratch } from './packages/core/src/commands/structure/shared.ts'
registerBuiltinEditRules()
function plan({walls, targets, doors=[]}) {
  const level = {id:'level_current', type:'level', object:'node', parentId:null, children:walls.map(w=>w.id)}
  for (const n of walls) {
    n.parentId=level.id
    n.type='wall'
    n.children=doors.filter(d=>d.parentId===n.id).map(d=>d.id)
  }
  const nodes=Object.fromEntries([level,...walls,...doors].map(n=>[n.id,n]))
  initializeWallLayout(Object.values(nodes))
  const state=readWallLevel(nodes,level.id)
  const {changes,stuck}=planWallLines(state,new Map(Object.entries(targets)))
  const doubled=wallDoubledBy(state,changes)
  if (stuck?.needs) throw Error('墙移动后会挤占门洞 '+stuck.needs.id)
  if (stuck || changes.delete.length) throw Error('相邻墙会消失，请先调整位置或拆开')
  if (doubled) throw Error('目标位置已有墙 '+doubled.id)
  const result=applyToScratch(nodes,changes)
  return {walls:Object.values(result).filter(n=>n.type==='wall'),doors:Object.values(result).filter(n=>n.type==='door')}
}
for await(const line of createInterface({input:process.stdin,crlfDelay:Infinity})) {
  try {process.stdout.write(JSON.stringify({ok:true,value:plan(JSON.parse(line))})+'\n')}
  catch(e) {process.stdout.write(JSON.stringify({ok:false,message:e.message})+'\n')}
}

