// 以材质、归属分桶。先保留余片的真实边界供工坊反查，再按作者要求覆方片。
import {readFileSync} from 'node:fs';
import {convert} from './模型转千星/engine/convert/converter.js';
import {squarePlacement} from './模型转千星/engine/convert/squares.js';
import {v3,sub,cross} from './模型转千星/engine/convert/vec3.js';

const {mode,buckets}=JSON.parse(readFileSync(0,'utf8'));
function square({position:p,rotation:r,scale:s}) {
    return [[-1,-1],[1,-1],[1,1],[-1,1]].map(([u,v])=>
        [p.x,p.y,p.z].map((t,i)=>t+(r[i][2]*s.z*u+r[i][0]*s.x*v)/2));
}
function read(pl) {
    if (pl.kind==='square') return {source:square(pl)};
    if (pl.kind!=='triangle') throw Error('未知原程序输出');
    const {position:p,rotation:r,scale:s}=pl;
    const a=[p.x,p.y,p.z];
    const source=[a,a.map((v,i)=>v+r[i][1]*s.y),a.map((v,i)=>v+r[i][2]*s.z)];
    if (mode!=='squares') return {source};
    const [A,B,C]=source.map(pt=>v3(...pt));
    return {source,cover:square(squarePlacement(A,B,C,cross(sub(B,A),sub(C,A))))};
}
function run({xyz,rgb,merge}) {
    // 抵消原引擎用于游戏坐标的镜像与换序。真正的坐标转换统一放在文件输出时。
    const positions=xyz.flatMap(([a,b,c])=>[a,c,b].flatMap(([x,y,z])=>[-x,y,z]));
    const result=convert([{positions,color:rgb}],{
        mode:'direct',primitiveMode:mode==='triangles'?'triangles':'both',
        merge, colorTolerance:0, weldEps:1e-8, snapDeg:1e-7,
        planarAngleDeg:1e-5, minTriangleArea:0, maxDecorations:100000
    });
    if (result.stats.dropped || result.stats.degenerate) throw Error('原引擎发生删面，已停止');
    return result.placements.map(read);
}
process.stdout.write(JSON.stringify(buckets.map(run)));
