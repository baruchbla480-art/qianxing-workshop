// 本机固定入口。只读 stdin 中的数值数组，不接受命令、路径或脚本。
import {readFileSync} from 'node:fs';
import {MeshoptSimplifier as opt} from './meshoptimizer/js/meshopt_simplifier.js';
import {mergeCoplanarTriangles} from './模型转千星/engine/convert/mesh-ops.js';
import {pairIntoSquares} from './模型转千星/engine/convert/squares.js';
import {v3} from './模型转千星/engine/convert/vec3.js';

const {vertices,faces,locked,bound,rgb}=JSON.parse(readFileSync(0,'utf8'));
const config={weldEps:1e-8,colorTolerance:0,planarAngleDeg:1e-5,snapDeg:1e-6};
const points=vertices.map(v=>v3(...v));
function tri(a,b,c) {
    return {p:[points[a],points[b],points[c]],color:rgb};
}
function pack(triangles) {
    const {squares,rest}=pairIntoSquares(triangles,config);
    const polygons=rest.map(t=>t.p.map(v=>[v.x,v.y,v.z]));
    for(const square of squares) {
        const {position:p,rotation:r,scale:s}=square;
        // JS 的 +Y 是正面，工作面两轴按 z、x 取出。实际 GIA 朝向仍由工坊统一换算。
        polygons.push([[-1,-1],[1,-1],[1,1],[-1,1]].map(([u,v])=>
            [p.x,p.y,p.z].map((t,i)=>t+(r[i][2]*s.z*u+r[i][0]*s.x*v)/2)));
    }
    return {triangles:triangles.length,paired:squares.length,polygons};
}
const result={};
const soup=faces.map(f=>tri(...f));
result.mergeCoplanarTriangles=pack(mergeCoplanarTriangles(soup,config));
if(bound>0) {
    if(!opt.supported) throw Error('当前 Node 未启用 WebAssembly');
    await opt.ready;
    const indices=new Uint32Array(faces.flat());
    const pos=new Float32Array(vertices.flat());
    const mask=new Uint8Array(vertices.length);
    for(const k of locked) mask[k]=1;
    const flags=['LockBorder','ErrorAbsolute','PreserveFolds'];
    const [out,error]=opt.simplifyWithAttributes(indices,pos,3,new Float32Array(0),0,[],mask,0,bound,flags);
    const triangles=[];
    for(let i=0;i<out.length;i+=3) triangles.push(tri(out[i],out[i+1],out[i+2]));
    result.meshoptimizer={...pack(triangles),flags,error,locked:locked.length};
}
process.stdout.write(JSON.stringify(result));

