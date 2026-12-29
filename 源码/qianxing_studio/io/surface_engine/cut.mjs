// Fixed, local-only adapter. No paths, executable input or eval.
import {readFileSync} from 'node:fs';
import {buildRegionMap, segmentTriangle} from '../reduction/模型转千星/engine/convert/color-regions.js';
import {pixelPerfect} from '../reduction/模型转千星/engine/convert/pixelperfect.js';
import {colorToRgbInt} from '../reduction/模型转千星/engine/convert/color.js';
import {v3,sub,len,dot,cross} from '../reduction/模型转千星/engine/convert/vec3.js';
const {width,height,rgba,xyz,uv,options,holes,thin} = JSON.parse(readFileSync(0,'utf8'));
const texture={width,height,data:Buffer.from(rgba,'base64'),flipY:false};
if(texture.data.length!==width*height*4)throw Error('贴图字节数不符');
const mesh={texture};
const tris=xyz.map((q,i)=>({p:q.map(v=>v3(...v)),uv:uv[i],mesh,i}));
const rgb=c=>'#'+colorToRgbInt(c).toString(16).toUpperCase().padStart(6,'0');
function smart(){
  const {tolerance,depth}=options;
  const map=buildRegionMap(texture,tolerance,.5);
  const stats={regions:map.regionCount,segments:map.segs.length,transparentSkipped:0};
  const out=[];
  const opts={base:[255,255,255],budget:100001,minArea:1e-8,maxSubdiv:depth,tolerance};
  const protect=new Set(thin);
  for(const tri of tris){
    const local=[];
    segmentTriangle(tri,texture,map,protect.has(tri.i)?{...opts,tolerance:1}:opts,local,stats);
    const [a,b,c]=tri.p,u=sub(b,a),v=sub(c,a),n=cross(u,v),den=dot(n,n);
    if(den<=1e-24)throw Error('原面退化');
    // Recover per-loop UVs from affine 3D barycentrics, without changing the upstream solver.
    const coords=p=>{
      const d=sub(p,a),s=dot(cross(d,v),n)/den,t=dot(cross(u,d),n)/den;
      return [0,1].map(i=>(1-s-t)*tri.uv[0][i]+s*tri.uv[1][i]+t*tri.uv[2][i]);
    };
    for(const item of local){
      out.push({face:tri.i,color:rgb(item.color),points:item.p.map(p=>[p.x,p.y,p.z]),uv:item.p.map(coords)});
      if(out.length>100000)throw Error('智能分色超过十万片，请分部位处理');
    }
  }
  return {triangles:out,stats};
}
function pixel(){
  let inflate=holes?0:.0005;
  // Avoid closing sub-mm slots or covering adjacent texel centres.
  for(const t of tris)for(let j=0;j<3;j++){
    const k=(j+1)%3,span=Math.hypot((t.uv[j][0]-t.uv[k][0])*width,(t.uv[j][1]-t.uv[k][1])*height);
    if(span>0)inflate=Math.min(inflate,.2*len(sub(t.p[j],t.p[k]))/span);
  }
  const pairGuard=(a,b,c,d)=>{
    const u=sub(a.p[c.bi],a.p[c.ai]),v=sub(a.p[c.ci],a.p[c.ai]);
    if(Math.abs(dot(u,v))>1e-8*len(u)*len(v))return false;
    if(len(sub(sub(b.p[d.ai],a.p[c.bi]),v))>1e-8)return false;
    if(len(sub(a.p[c.bi],b.p[d.ci]))>1e-8||len(sub(a.p[c.ci],b.p[d.bi]))>1e-8)return false;
    for(const k of [0,1]){
      const A=a.uv[c.ai][k],B=a.uv[c.bi][k],C=a.uv[c.ci][k],D=b.uv[d.ai][k];
      if(Math.abs(B-b.uv[d.ci][k])>1e-8||Math.abs(C-b.uv[d.bi][k])>1e-8||
         Math.abs(B+C-A-D)>1e-8)return false;
      const size=k?height:width;
      if([A,B,C,D].some(x=>Math.abs(x*size-Math.round(x*size))>1e-4))return false;
      if(Math.min(Math.abs(A-B),Math.abs(A-C))*size>1e-4)return false;
      if(Math.max(Math.abs(A-B),Math.abs(A-C))*size<.9999)return false;
    }
    return true;
  };
  const {placements,rest,texels,transparent}=pixelPerfect(tris,{pairGuard,inflate,overdraw:options.overdraw,
    weldEps:1e-8,alphaCutoff:.5,maxTexelsPerFace:options.max_texels,mergeTolerance:options.tolerance});
  const planes=placements.map(({origin:o,position:p,rotation:r,scale:s,color})=>{
    const points=[[-1,-1],[1,-1],[1,1],[-1,1]].map(([u,v])=>
      [p.x,p.y,p.z].map((x,i)=>x+(r[i][2]*s.z*u+r[i][0]*s.x*v)/2));
    return {points,color:rgb(color),faces:o.faces,layer:o.layer,base:o.isBg};
  });
  return {planes,rest:rest.map(t=>t.i),stats:{texels,transparent,inflate_mm:inflate*1000}};
}
process.stdout.write(JSON.stringify(options.mode==='smart'?smart():pixel()));
