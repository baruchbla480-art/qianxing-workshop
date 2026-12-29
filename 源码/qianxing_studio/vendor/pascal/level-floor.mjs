// 工坊的变体当前只允许墙、门、围栏和纯平面信息。没有 slab 时原版的默认支撑即当前楼层。
export function resolveMovedWallSupportSlabPatch(wall,nodes) {
  if (wall.supportSlabId || Object.values(nodes).some(n=>n.type==='slab'))
    throw Error('此变体有独立楼板，不能沿当前层自动移墙')
  return {supportSlabId:undefined}
}
export { evaluateRecipe } from './packages/core/src/procedural-items/recipe.ts'
export { isProceduralItem, proceduralLocalPose } from './packages/core/src/procedural-items/node-frames.ts'
export * from './packages/core/src/lib/terrain-source-persisted.ts'
export { persistedTerrainFieldOf as terrainFieldOf } from './packages/core/src/lib/terrain-source-persisted.ts'
