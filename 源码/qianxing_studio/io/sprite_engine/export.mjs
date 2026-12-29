// GPL-3.0. Feed the same data to the original engine as js/sprite-studio.js:1123-1225.
import {readFileSync} from 'node:fs';
import {convert} from '../reduction/模型转千星/engine/convert/converter.js';
import {buildGia,buildAnimatedGia,splitIntoModels} from '../reduction/模型转千星/engine/gia/gia-writer.js';
const data=JSON.parse(readFileSync(0,'utf8'));
const {name,animations,animated,collision,starting,overdraw,thickness,pixel_size,alpha_cutoff}=data;
const cache=new Map();
const index=[];
let total=0;
for (const [i,frame] of data.frames.entries()) {
    if(!frame)continue;
    const {width,height,pivot}=frame;
    const texture={width,height,data:Buffer.from(frame.rgba,'base64')};
    if(texture.data.length!==width*height*4)throw Error('帧像素数量不匹配');
    const sprite={texture,pixelSize:pixel_size,thickness,overdraw};
    const {decorations,stats}=convert({sprite},{alphaCutoff:alpha_cutoff,maxDecorations:99900});
    if(!decorations.length)throw Error('第'+i+'帧全透明');
    if(stats.dropped||stats.budgetMerged)throw Error('第'+i+'帧超过99900件，拒绝自动丢件或近色替换');
    for(const d of decorations){
        d.position.x-=(pivot[0]-width/2)*pixel_size*10;
        d.position.y-=(height-pivot[1])*pixel_size*10;
    }
    cache.set(i,decorations);
    index.push({index:i,count:decorations.length,pixels:stats.spritePixels,pieces:decorations.map(d=>[d.position.x,d.position.y,d.position.z,d.scale.x,d.scale.y,d.scale.z,d.color])});
}
const clips=animations.map(a=>({name:a.name,secondsPerFrame:a.seconds,oneShot:!a.loop,
    frames:a.frames.map(i=>{
        const decs=cache.get(i);
        total+=decs.length;
        if(total>99900)throw Error('帧集总数超过99900件，请分段导出');
        return splitIntoModels(name,decs);
    })}));
const bytes=animated?buildAnimatedGia({name,animations:clips,startingAnimation:starting,collision}):
    buildGia({models:clips[0].frames[0],exportName:name,collision,autoAssemble:data.auto_assemble});
process.stdout.write(JSON.stringify({frames:index,count:total,data:Buffer.from(bytes).toString('base64')}));

