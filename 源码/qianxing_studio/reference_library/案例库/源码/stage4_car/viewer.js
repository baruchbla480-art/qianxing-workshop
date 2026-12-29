const $=s=>document.querySelector(s),all=s=>Array.from(document.querySelectorAll(s));
const cv=$('#stage'),rail=$('#rail'),clamp=(v,a,b)=>Math.min(b,Math.max(a,v));
let gl,prog,shadow,buf,cam,pointBuffer,ortho=false,yaw=-.68,pitch=.263,mag=1,cut=.52,mode='split';
let focus=[0,0,.765],active=false,grey=false,pending=false,spin=false,selected=-1,press=null,pinch=null,sliding=false;
let topic=0,level=data.initialLevel,held=false,pair=null,selectedSide=0;
const pointers=new Map();
const poses={
 front:[-.68,.263,1],side:[0,0,1,null,true],rear:[.68,.263,1],
 left:[-.035,.086,2.15,[.426,-.68,1.055]],right:[Math.PI+.035,.086,2.15,[.426,.68,1.055]],
 wind:[-Math.PI/2,.304,2.32,[-.385,0,1.062]],back:[Math.PI/2,.392,2.32,[1.255,0,1.034]],
 high:[-.773,.864,1.02],low:[.5,-.116,1.045],above:[0,Math.PI/2,1,null,true],
 wheel:[-.24,.026,2.86,[-1.383,-.797,.431]],hood:[-.875,.6,2.15,[-1.283,0,.877]]
};
const tally=(n,flag=' 件')=>n.toLocaleString('zh-CN')+flag;
function setBtns(name,value){all('[data-'+name+']').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset[name]===value)))}
function getView(side){return data.snapshots[pair.keys[side]]}
function layout(){
 const kind=held?'left':mode;
 setBtns('mode',mode);setBtns('level',level);
 rail.hidden=kind!=='split';rail.setAttribute('aria-valuenow',Math.round(cut*100));
 $('#area').style.setProperty('--cut',(cut*100)+'%');
 $('#left').hidden=kind==='right'||(kind==='split'&&cut<.21);
 $('#right').hidden=kind==='left'||(kind==='split'&&cut>.79);
 $('#hold').setAttribute('aria-pressed',held);draw()
}
function setCut(f){cut=clamp(f,.012,.988);layout()}
function setPair(n){
 topic=n;
 const current=data.topics[n],options=current.levels;
 if(!options[level])level=Object.keys(options)[0];
 $('#topic').value=String(n);pair=options[level];
 all('[data-level]').forEach(b=>b.disabled=!options[b.dataset.level]);
 for(const side of [0,1]){
  const view=getView(side),label=side?$('#right'):$('#left');
  label.textContent=pair.labels[side];label.title=view.hash||view.digest;
 }
 $('#counts').textContent=pair.counts;$('#counts').title=[getView(0),getView(1)].map(x=>x.hash||x.digest).join('\n');
 $('#note').textContent=pair.note||'离线对照。游戏内的反光、薄片厚度和接缝待核。';
 if(selected>=0 && !getView(0).visible[selected] && !getView(1).visible[selected])selected=-1;
 select(selected);layout()
}
function bindFocus(program){
 common(program);
 gl.uniform3fv(program.u.focus,focus)
}
function paint(side,pick=false){
 if(!pick&&pitch>-.045){
  gl.enable(gl.BLEND);bindFocus(shadow);
  gl.uniform3f(shadow.u.axles,data.axles[0],data.axles[1],data.track/2);
  gl.depthMask(false);gl.drawArrays(gl.TRIANGLE_STRIP,0,4);gl.depthMask(true)
 }
 gl.disable(gl.BLEND);bindFocus(prog);
 const u=prog.u,d=ortho?100:cam.dist;
 gl.uniform3f(u.camera,d*cam.mat[2]+focus[0],d*cam.mat[5]+focus[1],d*cam.mat[8]+focus[2]-.765);
 gl.uniform1f(u.k,0);
 for(const [id,start,n,rgb,spec,glass] of getView(side).batches){
  if(glass&&!pick){gl.enable(gl.BLEND);gl.depthMask(false)}
  gl.uniform3fv(u.base,grey?[.447,.452,.44]:rgb);gl.uniform4fv(u.surf,grey?[.03,.52,0,0]:spec);
  gl.uniform1f(u.selected,id===selected?.95:0);gl.uniform1f(u.mode,pick?1:glass?-1:0);
  if(pick)gl.uniform3f(u.pick,((id+1)&255)/255,((id+1)>>8)/255,0);
  gl.drawArrays(gl.TRIANGLES,start,n)
 }
 gl.disable(gl.BLEND);gl.depthMask(true)
}
function render(){
 if(!active)return;
 const w=cv.clientWidth,h=cv.clientHeight;if(!w||!h)return;
 const ratio=Math.min(2,Math.max(devicePixelRatio||1,spin||press||sliding?1:1.5),Math.max(1,Math.sqrt(3200000/(w*h))));
 if(cv.width!==Math.round(w*ratio)||cv.height!==Math.round(h*ratio)){cv.width=Math.round(w*ratio);cv.height=Math.round(h*ratio)}
 const sy=Math.sin(yaw),cy=Math.cos(yaw),sp=Math.sin(pitch),cp=Math.cos(pitch),half=Math.max(2.82,1.47*w/h)/mag;
 cam={mat:[cy,-sp*sy,cp*sy,sy,sp*cy,-cp*cy,0,cp,sp],sx:1/half,sy:w/h/half,dist:10.4};
 const pos=held||mode==='left'?cv.width:mode==='right'?0:Math.round(cv.width*cut);
 gl.viewport(0,0,cv.width,cv.height);gl.disable(gl.SCISSOR_TEST);
 gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
 gl.enable(gl.SCISSOR_TEST);
 if(pos>0){gl.scissor(0,0,pos,cv.height);paint(0)}
 if(pos<cv.width){gl.scissor(pos,0,cv.width-pos,cv.height);paint(1)}
 gl.disable(gl.SCISSOR_TEST)
}
function draw(){if(!pending){pending=true;requestAnimationFrame(()=>{pending=false;if(spin)yaw+=.006;render();if(spin)draw()})}}
function reference(id){
 const {uid,owner_id,part_id}=data.parts[id];
 if(!getView(selectedSide).visible[id])selectedSide=1-selectedSide;
 const snap=getView(selectedSide);
 return JSON.stringify({...data.selection,uid,owner_id,part_id,view:pair.labels[selectedSide],
  via:snap.hash||snap.digest,liveMatch:snap.digest===data.selection.digest})
}
function detail(view,i){
 return !view.visible[i]?'未出件':view.pieces?tally(view.pieces[i]):'源稿'
}
function select(id){
 selected=data.parts[id]?id:-1;
 const p=data.parts[selected];
 $('#manual').hidden=true;$('#manual').value='';$('#copy').textContent='复制部位给 AI';
 $('#title').textContent=p?p.label+(p.protected?'　已保护':''):'拖动车身旋转，拖动竖线对照';
 $('#details').textContent=p?p.part_id+'　·　左 '+detail(getView(0),id)+'　/　右 '+detail(getView(1),id):
   pair.detail||'滚轮或双指缩放，点零件看来源。按住空格看左边。';
 $('#copy').disabled=$('#clear').disabled=!p;draw()
}
function makePicker(){
 // 单像素、不抗锯齿的拾取缓冲。色边不能混成另一个有效编号。
 const fb=gl.createFramebuffer();gl.bindFramebuffer(gl.FRAMEBUFFER,fb);
 for(const [format,attachment] of [[gl.RGBA8,gl.COLOR_ATTACHMENT0],[gl.DEPTH_COMPONENT16,gl.DEPTH_ATTACHMENT]]){
  const rb=gl.createRenderbuffer();gl.bindRenderbuffer(gl.RENDERBUFFER,rb);
  gl.renderbufferStorage(gl.RENDERBUFFER,format,1,1);
  gl.framebufferRenderbuffer(gl.FRAMEBUFFER,attachment,gl.RENDERBUFFER,rb)
 }
 if(gl.checkFramebufferStatus(gl.FRAMEBUFFER)!==gl.FRAMEBUFFER_COMPLETE)throw Error('无法建立部件拾取缓冲');
 gl.bindFramebuffer(gl.FRAMEBUFFER,null);return fb
}
function pick(e){
 if(!active)return;
 const box=cv.getBoundingClientRect(),px=new Uint8Array(4);
 render();
 const x=Math.floor((e.clientX-box.left)*cv.width/box.width),y=cv.height-1-Math.floor((e.clientY-box.top)*cv.height/box.height);
 selectedSide=held||mode==='left'||(mode==='split'&&x<Math.round(cut*cv.width))?0:1;
 gl.bindFramebuffer(gl.FRAMEBUFFER,pointBuffer);
 gl.viewport(-x,-y,cv.width,cv.height);gl.disable(gl.DITHER);
 gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
 paint(selectedSide,true);gl.readPixels(0,0,1,1,gl.RGBA,gl.UNSIGNED_BYTE,px);
 gl.bindFramebuffer(gl.FRAMEBUFFER,null);gl.enable(gl.DITHER);
 select(px[0]+256*px[1]-1)
}
function stop(){spin=false;$('#spin').setAttribute('aria-pressed','false');$('#spin').textContent='自动转'}
function view(which){
 stop();
 const [a,p,m,f,o]=poses[which]||poses.front;
 mag=which==='high'?Math.min(m,Math.max(2.82*cv.clientHeight/cv.clientWidth,1.47)/2.19):m;
 ortho=!!o;yaw=a;pitch=p;focus=f||[0,0,.765];
 setBtns('view',which);$('#close').value=['front','side','rear'].includes(which)?'':which;draw()
}
function change(e){const r=cv.getBoundingClientRect();setCut((e.clientX-r.left)/r.width)}
rail.onpointerdown=e=>{rail.setPointerCapture(e.pointerId);stop();sliding=true;change(e)};
rail.onpointermove=e=>{if(sliding)change(e)};
rail.onlostpointercapture=()=>{sliding=false;draw()};
rail.ondblclick=()=>setCut(.5);
rail.onkeydown=e=>{if(['ArrowLeft','ArrowRight','Home','End'].includes(e.key)){
 e.preventDefault();setCut(e.key==='Home'?0:e.key==='End'?1:cut+(e.key==='ArrowLeft'?-.02:.02))
}};
cv.onpointerdown=e=>{
 stop();cv.setPointerCapture(e.pointerId);pointers.set(e.pointerId,[e.clientX,e.clientY]);
 press=[e.clientX,e.clientY,yaw,pitch,false];
 if(pointers.size===2){const [a,b]=Array.from(pointers.values());pinch=[Math.hypot(a[0]-b[0],a[1]-b[1]),mag];press=null}
};
cv.onpointermove=e=>{
 if(!pointers.has(e.pointerId))return;pointers.set(e.pointerId,[e.clientX,e.clientY]);
 if(pointers.size===2&&pinch){const [a,b]=Array.from(pointers.values());mag=clamp(pinch[1]*Math.hypot(a[0]-b[0],a[1]-b[1])/Math.max(1,pinch[0]),.6,5);draw();return}
 if(!press)return;
 const [x,y,a,p]=press;
 if(Math.hypot(e.clientX-x,e.clientY-y)>3||press[4]){
  press[4]=true;yaw=a-(e.clientX-x)*.008;pitch=clamp(p+(e.clientY-y)*.006,-1.41,Math.PI/2);ortho=false;
  setBtns('view','');$('#close').value='';draw()
 }
};
cv.onpointerup=e=>{pointers.delete(e.pointerId);if(press&&!press[4])pick(e);press=null;pinch=null;draw()};
cv.onpointercancel=()=>{pointers.clear();press=pinch=null;draw()};
cv.onwheel=e=>{e.preventDefault();mag=clamp(mag*Math.exp(-e.deltaY*.001),.6,5);draw()};
all('[data-mode]').forEach(b=>b.onclick=()=>{mode=b.dataset.mode;layout()});
all('[data-view]').forEach(b=>b.onclick=()=>view(b.dataset.view));
all('[data-level]').forEach(b=>b.onclick=()=>{level=b.dataset.level;setPair(topic)});
$('#close').onchange=e=>{if(e.target.value)view(e.target.value)};
$('#topic').onchange=e=>setPair(Number(e.target.value));
const hold=b=>{held=b;layout()};
$('#hold').onpointerdown=e=>{e.currentTarget.setPointerCapture(e.pointerId);hold(true)};
$('#hold').onlostpointercapture=$('#hold').onpointercancel=()=>hold(false);
window.addEventListener('blur',()=>hold(false));
window.addEventListener('keydown',e=>{
 if(e.code==='Space'&&!['SELECT','TEXTAREA'].includes(e.target.tagName)){
  e.preventDefault();if(!e.repeat)hold(true)
 }else if(e.key==='Escape'){select(-1);hold(false)}
});
window.addEventListener('keyup',e=>{if(e.code==='Space')hold(false)});
$('#spin').onclick=()=>{if(spin)stop();else{spin=true;$('#spin').textContent='停下';$('#spin').setAttribute('aria-pressed','true');setBtns('view','');$('#close').value='';draw()}};
$('#grey').onclick=e=>{grey=!grey;e.target.setAttribute('aria-pressed',grey);e.target.textContent=grey?'彩色':'灰模';draw()};
$('#clear').onclick=()=>select(-1);
$('#copy').onclick=async()=>{
 if(selected<0)return;
 const value=reference(selected);
 try{await navigator.clipboard.writeText(value);$('#copy').textContent='已复制定位'}
 catch(err){const t=$('#manual');t.value=value;t.hidden=false;t.focus();t.select();$('#copy').textContent='按 Ctrl+C 复制'}
};
async function start(){
 if(data.in_game_verified!==false||!data.parts.length)throw Error('缺少离线结果');
 data.topics.forEach(({title},i)=>$('#topic').add(new Option(title,String(i))));
 init();pointBuffer=makePicker();
 const bin=atob(data.blob);data.blob='';
 const zip=new Uint8Array(bin.length);for(let i=0;i<bin.length;i++)zip[i]=bin.charCodeAt(i);
 const ds=new Blob([zip]).stream().pipeThrough(new DecompressionStream('gzip'));
 const bytes=await new Response(ds).arrayBuffer();
 if(bytes.byteLength!==data.length)throw Error('模型字节数不完整');
 gl.bindBuffer(gl.ARRAY_BUFFER,buf);gl.bufferData(gl.ARRAY_BUFFER,bytes,gl.STATIC_DRAW);
 for(let j=0;j<2;j++){gl.enableVertexAttribArray(j);gl.vertexAttribPointer(j,3,gl.SHORT,false,12,j*6)}
 if(gl.getError()!==gl.NO_ERROR)throw Error('缓冲区初始化失败');
 $('#load').hidden=true;active=true;
 new ResizeObserver(draw).observe(cv);setPair(0)
}
start().catch(err=>{$('#load').textContent='无法显示对照。'+err.message;console.error(err)});
