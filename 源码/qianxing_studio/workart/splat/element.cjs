// 固定脚本。以原浏览器计算线程的输入和结果格式在本机内存运行，禁止加载用户脚本。
'use strict';
const input = require('node:fs').readFileSync(0);
const cut = input.indexOf(10);
const {width, height, seed, engine, count, resolution, iterations, primitive_size} = JSON.parse(input.toString('utf8',0,cut));
const rgba = new Uint8ClampedArray(input.subarray(cut+1));
if (rgba.length !== width*height*4) throw Error('bad size');
const config={image_scale:1, seed, random_seed:seed, num_primitives:count, source_ext:'.png',
              gaussian_resolution:resolution, gaussian_iterations:iterations, enable_png_mode:true,
              primitive_size,allowed_shapes:['circle']};
function write(data,bytes) {
    process.stdout.write(JSON.stringify(data)+'\n');
    if (bytes) process.stdout.write(Buffer.from(bytes));
}
async function run(){
    if(engine==='auto'){
        require('./auto-method.js');
        const stats=AutoMethod.measure(rgba,width,height);
        write({...stats,splat:AutoMethod.prefersSplat(stats)});
        return;
    }
    if(engine==='gaussian'){
        const result=await require('./worker-gaussian.js').processGaussian(rgba,width,height,config);
        write({elements:result.elements,config:result.config},result.preview_rgba);
        return;
    }
    global.self=global;
    global.importScripts=()=>{};
    global.Imaging=require('./imaging.js');
    global.PyNum=require('./pynum.js');
    global.Geometry=require('./geometry.js');
    global.postMessage=msg=>{
        if(msg.type==='error')throw Error(msg.message);
        if(msg.type==='done')write({elements:msg.result.elements,config:msg.result.config},
                                   msg.result.preview_rgba);
    };
    if(engine==='outline')require('./worker-outline.js');
    else if(engine==='classic'){
        global.FillShaper=require('./fillshaper.js');
        require('./gorand.js');require('./gomath.js');require('./goraster.js');
        require('./worker-fill.js');
    }else throw Error('unknown engine');
    self.onmessage({data:{cmd:'process',jobId:1,width,height,rgba,config}});
}
run().catch(e=>{console.error(e);process.exitCode=1});
