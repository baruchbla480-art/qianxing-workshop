// Read numeric geometry only. Node has no author-supplied code or file path here.
import {readFileSync} from 'node:fs';
import {resolveZFighting} from '../reduction/模型转千星/engine/convert/dezfight.js';
const rows=JSON.parse(readFileSync(0,'utf8'));
const stats={};
// The upstream resolver also drops same-colour pieces at only 90% overlap.
// Use unique comparison IDs here. The separate exact geometry pass handles removal.
for(let j=0;j<rows.length;j++)rows[j].color=[j&255,(j>>8)&255,j>>16];
const result=resolveZFighting(rows,stats);
if(result.length!==rows.length)throw Error('防闪烁意外减少件数');
const positions=result.map(({position:p})=>[p.x,p.y,p.z]);
const check={};
resolveZFighting(result,check);
process.stdout.write(JSON.stringify({positions,stats,unresolved:check.zfightConflicts||0}));
