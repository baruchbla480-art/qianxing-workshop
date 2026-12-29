// Original GPLv3 rect-optimizer.js by 模型转千星 29932424, supplied unmodified.
// stdin: one JSON header, then little-endian opaque RGB or -1 for transparent
import { readFileSync } from 'node:fs'
import { makeGrid, optimizeRects, DEFAULT_OPTIMIZER_CONFIG } from './rect-optimizer.mjs'
const payload=readFileSync(0), i=payload.indexOf(10)
const {width,height,mode,config}=JSON.parse(payload.subarray(0,i).toString('ascii'))
if(payload.length-i-1!==width*height*4)throw Error('bad dimensions')
if(mode==='pixel-perfect'){
  // 图片转图元新版 20aa5cb8，原件及 MIT 许可见 pixel-perfect.js 和 pixel-perfect.LICENSE。
  const {default: pixel}=await import('./pixel-perfect.js')
  const rgba=new Uint8Array(width*height*4)
  for(let j=0;j<rgba.length;j+=4){
    const color=payload.readInt32LE(i+1+j)
    if(color<0)continue
    rgba[j]=color>>>16
    rgba[j+1]=(color>>>8)&255
    rgba[j+2]=color&255
    rgba[j+3]=255
  }
  const pieces=pixel.rectangles(rgba,width,height)
  process.stdout.write(JSON.stringify(pieces.map(([x,y,w,h,r,g,b])=>[(r<<16)|(g<<8)|b,x,y,x+w,y+h])))
}else{
const grid=makeGrid(width,height)
let p=i+1
for(let y=0;y<height;y++)for(let x=0;x<width;x++,p+=4){
  const val=payload.readInt32LE(p)
  grid.rows[y][x]=val<0?0:0xff000000+val
}
const rects=optimizeRects(grid,mode,{...DEFAULT_OPTIMIZER_CONFIG,...config})
process.stdout.write(JSON.stringify(rects.map(r=>[r.color&0xffffff,r.x,r.y,r.x+r.w,r.y+r.h])))
}
