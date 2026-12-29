const clone=structuredClone, msg=s=>$('#msg').textContent=s, hint=s=>$('#hint').textContent=s;
const on=(k,f)=>$('#'+k).onclick=f, toggle=(k,b)=>$('#'+k).classList.toggle('on',!!b);
let past=[],future=[],saved,session,sel=[],picked=null,pen=[],tool='',pending=null,turn=0,split=false,through=false,reference=null,baseView,dragStart,annotation;
const coord=e=>{let a=cv.getBoundingClientRect();return [e.clientX-a.left,e.clientY-a.top]};
const xyz=m=>[m[3],m[7],m[11]];
const byid=i=>option.parts.find(r=>r.i===i);
function home(){
 const w=cv.clientWidth/cv.clientHeight;
 pose={target:[-.1,-1.43,1.34],r:Math.max(18.9,17.7/w),yaw:.46,pitch:.31,fov:42,ortho:0};request()
}
function jump(t,y,p,r,f=54,o=0){pose={target:t,yaw:y,pitch:p,r,fov:f,ortho:o};request()}
let penAspect,penPose
function framePen(){
 // 相机视角按竖向给定。工具栏展开后，横坐标应随画幅比例改变。
 if(!pen.length||penPose!==JSON.stringify(pose))return []
 const scale=penAspect/(cv.width/cv.height)
 return pen.map(([x,y])=>[.5+(x-.5)*scale,y])
}
function overlay(){
 const c=circleCanvas;c.width=cv.clientWidth;c.height=cv.clientHeight;
 const ctx=c.getContext('2d');ctx.strokeStyle='#ff852b';ctx.lineWidth=3;
 ctx.beginPath();for(const p of framePen())ctx.lineTo(p[0]*c.width,p[1]*c.height);ctx.stroke()
 if(pointer?.mode==='frame'){let [x,y]=pointer.p;ctx.strokeRect(x,y,pointer.q[0]-x,pointer.q[1]-y)}
 if(split){const x=c.width*$('#slider').value/100;ctx.fillStyle='#fffc';ctx.fillRect(x-1,0,2,c.height);ctx.fillRect(6,57,59,24);ctx.fillStyle='#154f52';ctx.font='13px sans-serif';ctx.fillText('原样',18,74)}
}
function local(m,p){
 const d=sub(p,xyz(m));
 return [0,1,2].map(i=>{const v=[m[i],m[i+4],m[i+8]];return dot(v,d)/dot(v,v)})
}
function slopeFit(h,u,code,m){
 const {axis,normal}=h.mountFace,inside=mul(normal,-1),{v,tri}=book.native[code]
 const anchor=book.meta[code].anchor,axes=[0,1,2].map(j=>[h.m[j],h.m[j+4],h.m[j+8]])
 const size=axes.map(a=>Math.hypot(...a)),rel=[],depth=[]
 let embed=0
 for(let k=0;k<v.length;k+=3){
  const d=instance(m,sub(v.slice(k,k+3),anchor)),z=dot(d,inside)
  rel.push(d);depth.push(z)
  if(v[k+2]>=book.meta[code].hi[2]-.002)embed=Math.max(embed,-z/inside[2])
 }
 const spare=size[axis]-Math.max(...depth)-embed*inside[2]
 if(spare<.005)throw Error('斜面太薄，灯顶余量不足 5 毫米')
 let edge=Infinity
 function check(p){
  for(let j=0;j<3;j++)if(j!==axis)edge=Math.min(edge,size[j]*.5-Math.abs(size[j]*u[j]+dot(axes[j],p)/size[j]))
 }
 for(let j=0;j<depth.length;j++){
  rel[j][2]+=embed;depth[j]+=embed*inside[2]
  if(depth[j]>=-1e-9)check(rel[j])
 }
 for(let k=0;k<tri.length;k++){
  const a=tri[k],b=tri[k%3===2?k-2:k+1]
  if((depth[a]>0)!==(depth[b]>0))check(add(rel[a],mul(sub(rel[b],rel[a]),depth[a]/(depth[a]-depth[b]))))
 }
 if(edge<.001)throw Error('挂点太靠边，灯顶会露出侧面')
 return {embed_m:embed,spare_m:spare,edge_m:edge}
}
function place(key,data,rows){
 let {code,angle:a,scale:s,host,local:u}=data,h=rows.get(host);
 const hang=book.meta[code].top,face=h?.mountFace
 if(h?.k!=='box'||(hang&&(!face||Math.abs(u[face.axis]-face.side)>.00001)))throw Error('承托面已变化')
 if(!hang&&(Math.abs(u[2]-.5)>.0001||h.m[10]/Math.hypot(h.m[2],h.m[6],h.m[10])<.9999))throw Error('需要水平承托面')
 const at=instance(h.m,u),c=Math.cos(a)*s,d=Math.sin(a)*s,m=[c,-d,0,0,d,c,0,0,0,0,s,0,0,0,0,1];
 const fit=hang&&!h.socket?slopeFit(h,u,code,m):null
 const off=instance(m,book.meta[code].anchor);for(let i=0;i<3;i++)m[i*4+3]=at[i]-off[i]
 if(fit)m[11]+=fit.embed_m
 rows.set(key,{i:key,k:'native',a:code,m,l:book.meta[code].title,o:'manual',g:'room',c:'FFFFFF',at,scale:s,angle:a,host,local:u,fit})
}
function intersectsBox(poly){
 for(let j=0;j<3;j++)for(let sign of [-1,1]){
  const out=[];let a=poly.at(-1)
  for(const b of poly){
   const da=sign*a[j]-.49999,db=sign*b[j]-.49999
   if((da<0)!==(db<0))out.push(add(a,mul(sub(b,a),da/(da-db))))
   if(db<0)out.push(b)
   a=b
  }
  if(!out.length)return false
  poly=out
 }
 return true
}
function checkNearby(lamp,rows){
 const {v,tri}=book.native[lamp.a],pts=[],lo=[Infinity,Infinity,Infinity],hi=mul(lo,-1)
 for(let k=0;k<v.length;k+=3){
  const p=instance(lamp.m,v.slice(k,k+3));pts.push(p)
  for(let j=0;j<3;j++){lo[j]=Math.min(lo[j],p[j]);hi[j]=Math.max(hi[j],p[j])}
 }
 for(const r of rows.values()){
  if(r.k!=='box'||r.i===lamp.host)continue
  const m=r.m
  if(lo.some((a,j)=>{
    const i=j*4,h=(Math.abs(m[i])+Math.abs(m[i+1])+Math.abs(m[i+2]))/2
    return m[i+3]+h<=a||m[i+3]-h>=hi[j]
  }))continue
  const q=pts.map(p=>local(m,p))
  if([0,1,2].some(j=>q.every(p=>p[j]>=.5)||q.every(p=>p[j]<=-.5)))continue
  for(let i=0;i<tri.length;i+=3){
   if(intersectsBox([q[tri[i]],q[tri[i+1]],q[tri[i+2]]]))throw Error('灯与相邻构件相交 '+r.i)
  }
 }
}
function parts(st){
 let a=clone(book.sets[st.style+st.n]),m=new Map(a.map(o=>[o.i,o]));
 for(let [i,d] of Object.entries(st.placed))place(i,d,m)
 for(let [i,c] of Object.entries(st.paint)){if(!m.has(i))throw Error('保留已涂色部位，请先撤销改色');m.get(i).c=c}
 for(let r of m.values()){
  if(st.block&&r.o==='flag'){r.m[3]+=1.36;r.m[7]-=1.01;r.m[11]+=1.095;if(r.i==='staff'){r.m[10]+=1.095;r.m[11]-=.5475}}
  if(st.accent&&r.i==='banner'&&!st.paint[r.i])r.c='34797B'
 }
 for(let i of Object.keys(st.placed))if(m.get(i).fit)checkNearby(m.get(i),m)
 return [...m.values()]
}
function protect(a,b){
 const left=parts(a),right=parts(b);
 for(let [i,t] of Object.entries({...a.locks,seat:'all'})){
  let l=left.find(r=>r.i===i),r=right.find(r=>r.i===i);
  if(!r||!l||(t==='color'?l.c!==r.c:t==='position'?String(l.m)!==String(r.m):JSON.stringify(l)!==JSON.stringify(r)))throw Error('已保护 '+i+'，操作已取消')
 }
}
function rebuild(s=state){
 let a=parts(s),counts={};for(let r of a)counts[r.o]=(counts[r.o]||0)+1
 if(shade==='heat')for(let r of a)if(!r.a)r.c=counts[r.o]>150?'D04B27':counts[r.o]>50?'EFB741':'55A694'
 option={parts:a,counts};loadGeometry();select(sel,false);request(true)
}
function select(ids,report=true){
 sel=ids.filter(i=>byid(i));selected=option.parts.map((r,i)=>sel.includes(r.i)?i:-1).filter(i=>i>=0)
 let r=byid(sel[0]);
 $('#who').textContent=r?(sel.length>1?sel.length+' 件':r.a?book.meta[r.a].title:r.l):'点选部件';
 $('#info').textContent=r?(r.a?'原生整件 '+r.a:'自建 '+r.i)+' · '+r.o+' 共 '+option.counts[r.o]+' 件'+(r.i==='seat'?' · 手摆保护':state.locks[r.i]?' · 已锁':''):'';
 $('#lock').textContent=state.locks[r?.i]?'解锁':'保护';
 if(report&&r)hint(r.i+'　'+(r.mountFace?'可在底面挂灯':r.fit?'竖直悬挂 · 上嵌 '+(r.fit.embed_m*1000).toFixed(1)+' 毫米 · 顶部余量 '+(r.fit.spare_m*1000).toFixed(1)+' 毫米':r.a?'整件替换 · 游戏碰撞未验':'可单件改色')+(picked?.where?'　命中 '+picked.where.map(x=>x.toFixed(2)).join(' / '):''))
 if(report)request()
}
function sync(){
 for(let k of ['wood','stone'])toggle(k,k===state.style)
 for(let [k,b] of Object.entries({cut,night,split,through,gray:shade==='grey',white:shade==='clay',heat:shade==='heat',frame:tool==='frame',note:tool==='pen',ortho:pose.ortho,accent:state.accent,block:state.block,compact:state.compact}))toggle(k,b)
 $('#undo').disabled=!past.length;$('#redo').disabled=!future.length;
 $('#cost').textContent=state.n*2+' 米 · '+option.parts.length+' 源件'+(state.compact?' · 合并待核':'')
 $('#version').textContent=session?'副本 '+session.id.slice(0,6)+' / 第 '+session.rev+' 版':'离线看样'
}
function edit(label,fn){
 let t=clone(state)
 try{fn(t);protect(state,t);parts(t)}catch(e){msg(e.message);return}
 if(JSON.stringify(t)===JSON.stringify(state))return
 past.push({label,s:state});future=[];state=t;picked=null;changed(label)
}
function changed(label){
 pen=[];picked=null;
 if(split)setSplit(false)
 rebuild();sync();hint(label+' · 当前棚长 '+state.n*2+' 米');msg(label+' · 预演，尚未保存');pending=null;
 try{localStorage.setItem('draft'+(session?.id||expectedHash),JSON.stringify({s:state,rev:session?.rev}))}catch{}
}
function step(a,b){
 if(!a.length)return
 const t=a.at(-1)
 try{protect(state,t.s)}catch(e){msg(e.message);return}
 b.push({s:state,label:t.label});state=a.pop().s;picked=null;changed(t.label)
}
function setSplit(b){
 split=b;$('#slider').hidden=$('#veil').hidden=!b
 if(b){
  rebuild(saved);render();let c=$('#veil');c.width=cv.width;c.height=cv.height;c.getContext('2d').drawImage(cv,0,0);$('#slider').oninput()
  rebuild();hint('左边为上次保存，右边为试改 · 拖下方滑块')
 }
 request();sync()
}
$('#slider').oninput=()=>{$('#veil').style.clipPath='inset(0 '+(100-$('#slider').value)+'% 0 0)';overlay()}
function stop(){if(dragStart){state=dragStart;dragStart=null}pointer=null;pending=null;tool='';showNote=false;pen=[];hold=false;rebuild();sync();hint('已取消，原稿保留')}
function newEntry(r,q){
 let code=pending,meta=book.meta[code],u=local(r.m,q.where)
 const face=r.mountFace
 if(r.k!=='box'||(meta.top?!face||dot(q.normal,face.normal)<.99999:q.normal[2]<.999))throw Error(meta.top?'请选择横梁、斜撑或坡顶底面':'请落在水平顶面')
 if(meta.top)u[face.axis]=face.side
 else u[2]=.5
 return {code,host:r.i,local:u.map(x=>Math.round(x*1e7)/1e7),angle:turn,scale:meta.top?.93/meta.size[2]:.67}
}
function choose(p,e){
 let q=hit(...p),r
 pen=[]
 if(through&&!pending){
  let hits=rayHits(...p);q=hits[(hits.findIndex(x=>option.parts[x.j].i===sel[0])+1)%hits.length]
 }
 if(!q){select([]);picked=null;return}
 r=option.parts[q.j];picked={...q,id:r.i,mouse:p,clicked:p,clickViewport:[cv.clientWidth,cv.clientHeight]}
 if(pending){
  try{let d=newEntry(r,q),i='placed.'+crypto.randomUUID().slice(0,12);edit('试摆 '+book.meta[pending].title,t=>t.placed[i]=d);if(state.placed[i])select([i])}catch(e){msg(e.message)}return
 }
 select(e.shiftKey?[...new Set([...sel,r.i])]:[r.i])
}
// 受 Interverse IdPicker.ownersInRect 启发。在独立无多采样缓冲中读取裁切后的可见 ID。
function boxPick(a,b){
 const {gl:g,u}=engine,w=cv.width,h=cv.height
 const f=g.createFramebuffer();g.bindFramebuffer(g.FRAMEBUFFER,f)
 let buffers=[g.RGBA8,g.DEPTH_COMPONENT24].map((fmt,i)=>{let r=g.createRenderbuffer();g.bindRenderbuffer(g.RENDERBUFFER,r);g.renderbufferStorage(g.RENDERBUFFER,fmt,w,h);g.framebufferRenderbuffer(g.FRAMEBUFFER,i?g.DEPTH_ATTACHMENT:g.COLOR_ATTACHMENT0,g.RENDERBUFFER,r);return r})
 render(true)
 let p=[a,b].map(([x,y])=>[Math.round(clamp(x/cv.clientWidth,0,1)*w),Math.round(clamp(1-y/cv.clientHeight,0,1)*h)]),dx=Math.abs(p[0][0]-p[1][0]),dy=Math.abs(p[0][1]-p[1][1]),arr=new Uint8Array(dx*dy*4),ids=new Set()
 g.readPixels(Math.min(p[0][0],p[1][0]),Math.min(p[0][1],p[1][1]),dx,dy,g.RGBA,g.UNSIGNED_BYTE,arr)
 for(let i=0;i<arr.length;i+=4)if(arr[i+3])ids.add(arr[i]+(arr[i+1]<<8)+(arr[i+2]<<16)-1)
 g.bindFramebuffer(g.FRAMEBUFFER,null);buffers.forEach(v=>g.deleteRenderbuffer(v));g.deleteFramebuffer(f);picked=null;select([...ids].map(j=>option.parts[j].i))
}
cv.oncontextmenu=e=>e.preventDefault()
cv.onpointerdown=e=>{
 if(split||hold)return
 cv.setPointerCapture(e.pointerId);let p=coord(e);pointer={mode:tool||(e.button===2?'pan':'orbit'),p,q:p,base:clone(pose)}
 if(tool==='pen'){pen=[];penAspect=cv.width/cv.height;penPose=JSON.stringify(pose)}
}
cv.onpointermove=e=>{
 if(!pointer)return
 const d=pointer,b=d.base,q=d.q=coord(e),[x,y]=sub(q,d.p)
 if(d.mode==='pen')pen.push([q[0]/cv.clientWidth,q[1]/cv.clientHeight])
 if(d.mode==='pan')pose.target=add(b.target,mul(add(mul(lastCamera.r,-x),mul(lastCamera.u,y)),(b.ortho||b.r*.75)/cv.clientHeight))
 if(d.mode==='orbit'&&Math.hypot(x,y)>3){pose.yaw=b.yaw-x*.009;pose.pitch=clamp(b.pitch+y*.008,-1.54,1.569)}
 request()
}
cv.onpointerup=e=>{
 if(!pointer)return
 let d=pointer;pointer=null;
 if(d.mode==='frame'){boxPick(d.p,d.q);tool=''}
 else if(d.mode==='pen'){tool='';showNote=false;remember();hint('已圈注 · 展开选材与摆放可补充意见')}
 else if(d.mode==='orbit'&&Math.hypot(...sub(coord(e),d.p))<5)choose(coord(e),e)
 sync();request()
}
cv.onwheel=e=>{e.preventDefault();if(split)return;const k=pose.ortho?'ortho':'r';pose[k]=clamp(pose[k]*Math.exp(e.deltaY*.0012),.45,63);request()}
pin.onpointerdown=e=>{if(split)return;pin.setPointerCapture(e.pointerId);dragStart=state;pin.sx=e.clientX}
pin.onpointermove=e=>{if(!dragStart)return;let n=clamp(dragStart.n+Math.round((e.clientX-pin.sx)/62),3,5);if(n===state.n)return
 let t={...state,n};try{protect(state,t);state=t;rebuild();sync();hint('棚长 '+n*2+' 米 · 松手预演，Esc 取消')}catch(e){msg(e.message)}}
pin.onpointerup=()=>{if(!dragStart)return;let n=state.n;state=dragStart;dragStart=null;edit('棚长',s=>s.n=n)}
pin.onpointercancel=cv.onpointercancel=stop
window.onkeydown=e=>{if(e.key==='Escape')stop();if(e.ctrlKey&&e.key==='z')step(past,future)}
function inspectLamp(){
 const id=book.study.id,r=byid(id)
 if(!r)return
 const [x,y,z]=r.at
 jump([x,y,z-.39],-.36,-.28,Math.max(2.28,1.64*cv.clientHeight/cv.clientWidth),44)
 select([id])
}
for(let style of ['wood','stone'])on(style,()=>{
 edit('替换屋顶和梁柱',s=>{
  const lamp=book.study&&s.placed[book.study.id]
  if(lamp&&style!==s.style)Object.assign(lamp,clone(book.study[style]))
  s.style=style
 })
 if(book.study)inspectLamp()
})
on('home',home);on('entry',()=>jump([0,0,1.83],.17,.012,7.2,72));on('inside',()=>jump([-.76,1.8,1.42],.082,.053,3.35,69))
on('under',()=>jump([.1,-1.79,3.08],.1,-.61,3.88,68));on('top',()=>jump([0,-1,0],0,Math.PI/2,20,42,16))
on('side',()=>jump([0,0,1.75],Math.PI/2,.08,18));on('back',()=>jump([0,0,1.75],Math.PI-.34,.24,16))
on('focus',()=>{let r=byid(sel[0]);if(r)jump(xyz(r.m),pose.yaw,pose.pitch,4)})
on('ortho',()=>{pose.ortho=pose.ortho?0:pose.r*.8;sync();request()})
on('cut',()=>{cut=!cut;sync();request(true)})
on('night',()=>{night=!night;$('main').classList.toggle('night',night);sync();request()})
for(let [key,value] of Object.entries({gray:'grey',white:'clay',heat:'heat'}))on(key,()=>{shade=shade===value?'color':value;rebuild();sync()})
on('split',()=>setSplit(!split))
$('#hold').onpointerdown=e=>{e.target.setPointerCapture(e.pointerId);if(split)setSplit(false);hold=true;rebuild(saved);hint('上次保存的原样')}
$('#hold').onpointerup=$('#hold').onpointercancel=()=>{hold=false;rebuild();sync();hint('已回到试改')}
on('undo',()=>step(past,future));on('redo',()=>step(future,past))
on('only',()=>{
 const d=past.findLast(x=>x.label==='棚长'&&x.s.n!==state.n)
 const n=d?.s.n??(state.n!==saved.n?saved.n:session?.previousN)
 if(![3,4,5].includes(n)||n===state.n)return msg('没有更早的棚长')
 edit('只撤棚长',t=>t.n=n)
})
on('note',()=>{tool='pen';showNote=true;hint('在画面上圈出位置');sync()})
on('frame',()=>{tool='frame';sync()});on('through',()=>{through=!through;sync();hint('穿透按几何深度循环，包括透明裁切面')})
on('similar',()=>{let r=byid(sel[0]);if(r)select(option.parts.filter(o=>r.a?o.a===r.a:o.o===r.o).map(o=>o.i))})
on('invert',()=>select(option.parts.filter(o=>!sel.includes(o.i)).map(o=>o.i)))
for(let k of ['accent','block','compact'])on(k,()=>edit($('#'+k).textContent,t=>t[k]=!t[k]))
on('restore',()=>edit('恢复此组',t=>{for(let i of sel)if(!t.keep.includes(byid(i).o))t.keep.push(byid(i).o)}))
for(let [key,type] of [['lock','all'],['protectColor','color']])on(key,()=>edit('修改保护',t=>{for(let i of sel)if(t.locks[i])delete t.locks[i];else t.locks[i]=type}))
$('#paint').onchange=e=>edit('选件改色',t=>{for(let i of sel){if(byid(i).a)throw Error('原生整件不接受单面改色');t.paint[i]=e.target.value.slice(1).toUpperCase()}})
on('swap',()=>{let r=byid(sel[0])||byid('pendant.right')
 if(!book.meta[r.a]?.top)return msg('请先点一盏挂灯')
 const code=r.a===20002525?20002641:20002525
 edit('保留挂点换灯',t=>t.placed[r.i]={host:r.host,local:r.local,code,angle:r.angle,scale:.93/book.meta[code].size[2]});select([r.i])})
on('turn',()=>{turn+=Math.PI/12;let r=byid(sel[0]);if(r?.host&&!pending)edit('沿面旋转',t=>t.placed[r.i]={host:r.host,local:r.local,code:r.a,angle:r.angle+Math.PI/12,scale:r.scale});else hint('试摆方向 '+Math.round(turn*180/Math.PI)+'°')})
on('cancel',stop)
function shelf(){
 $('#shelf').replaceChildren()
 for(let [id,m] of Object.entries(book.meta)){
  if(!$('#search').value.trim().split(/\s+/).every(q=>(id+m.tags+m.title).includes(q)))continue
  let b=document.createElement('button');b.innerHTML='<img draggable="false" src="'+m.thumb+'">'+m.title;b.draggable=true
  function arm(){pending=+id;tool='';hint(m.top?'点横梁、斜撑或坡顶底面挂灯 · Esc 取消':'点水平顶面放置 · Esc 取消');$('#assetinfo').textContent=id+' · '+m.size.map(x=>x.toFixed(2)).join(' × ')+' 米 · '+m.source+' · '+m.collision}
  b.onclick=arm;b.ondragstart=e=>{arm();e.dataTransfer.setData('text/plain',id)};$('#shelf').append(b)
 }
}
$('#search').oninput=shelf;cv.ondragover=e=>e.preventDefault();cv.ondrop=e=>{e.preventDefault();if(pending)choose(coord(e),e)}

function record(){
 // 同一根梁可能连续点在两处。截图、圈线、投影和命中必须来自当前帧。
 render()
 let c=document.createElement('canvas');c.width=cv.width;c.height=cv.height;let g=c.getContext('2d'),sky=g.createLinearGradient(0,0,0,c.height)
 for(let [pos,col] of (night?[[0,'#152543'],[.68,'#466080'],[1,'#23395e']]:[[0,'#a9cfd8'],[.49,'#e7eee3'],[1,'#a5cecb']]))sky.addColorStop(pos,col)
 g.fillStyle=sky;g.fillRect(0,0,c.width,c.height);g.drawImage(cv,0,0);g.drawImage(circleCanvas,0,0,c.width,c.height)
 const point=picked&&sel.includes(picked.id)?{...picked,mouse:screen(picked.where).slice(0,2)}:null
 return clone({pose,cut,night,shade,sel,picked:point,pen:framePen(),state,version:session?.rev,viewport:[cv.clientWidth,cv.clientHeight],projection:Array.from(lastCamera.m),hidden:option.parts.filter(x=>cut&&x.g==='roof').map(x=>x.i),text:$('#opinion').value.slice(0,1000),image:c.toDataURL('image/jpeg',.86)})
}
function remember(){annotation=record();try{localStorage.setItem('note'+(session?.id||expectedHash),JSON.stringify(annotation))}catch{}msg('已记住当前机位和选件')}
on('remember',remember)
on('recall',()=>{if(!annotation)return msg('还没有批注')
 let t=clone(annotation)
 const same=t.version===session?.rev&&JSON.stringify(t.state)===JSON.stringify(state)
 pose=t.pose;cut=t.cut;night=t.night;shade=t.shade;pen=same?t.pen:[];sel=t.sel;picked=same?t.picked:null
 penAspect=t.viewport[0]/t.viewport[1];penPose=JSON.stringify(pose)
 $('#opinion').value=t.text;$('main').classList.toggle('night',night);rebuild();sync()
 msg(same?'回到批注机位 · 当前模型保持不变':'回到原机位 · 工程已变，请重新点选落点')})
async function api(action){
 if(!session){remember();return msg('离线预演保留在此浏览器。请用「联动试改」入口保存 Blender 副本。')}
 if(hold||dragStart||split)return msg('请先松手或退出对照')
 const snapshot=clone(state)
 const shot=record()
 try{
  msg('正在处理，请稍候…')
  let response=await fetch(location.pathname,{method:'POST',headers:{'Content-Type':'application/json','X-Harbor':session.key},body:JSON.stringify({action,rev:session.rev,state:snapshot,budget:Number($('#limit').value),view:shot})})
  let d=await response.json();if(!response.ok)throw Error(d.error)
  if(action==='save'){
   session.rev=d.rev;session.previousN=d.previousN??(snapshot.n!==saved.n?saved.n:session.previousN)
   saved=snapshot;session.file=d.file;sync()
   if(JSON.stringify(state)!==JSON.stringify(saved)){
    try{localStorage.setItem('draft'+session.id,JSON.stringify({s:state,rev:session.rev}))}catch{}
    return msg('上一份试改已保存 · 后续改动仍在预演')
   }
  }
  if(['arrange','receive'].includes(action)&&d.proposal){if(JSON.stringify(state)!==JSON.stringify(snapshot))throw Error('预演已改变');edit(d.message,t=>Object.assign(t,d.proposal));if(d.target)select([d.target])}
  if(action==='actual'&&d.ids){select(d.ids);hint(d.message)}
  if(action==='plan'&&d.survey){
   const current=()=>JSON.stringify(snapshot)===JSON.stringify(state)&&shot.version===session.rev
   if(!current())return msg('试改已变，请重新核对')
   msg(d.message)
   function actionButton(id,title,fn){
    const b=document.createElement('button');b.id=id;b.textContent=title
    b.onclick=()=>{if(current())fn();else msg('试改已变，请重新核对')}
    $('#msg').append(' ',b)
   }
   if(d.support.length)actionButton('locateSupport','选中缺承托件',()=>{picked=null;select(d.support)})
   if(d.survey.blockers.length)actionButton('locateBlock','选中遮挡件',()=>{
    picked=null;select(d.survey.blockers);$('#entry').click()
   })
   if(d.fix)actionButton('fixSign','试移开指引牌',()=>{
    edit('只还原指引牌位置',t=>{t.block=false})
    if(!state.block)msg('桥头、弯桥看清钟面的点数从 '+d.survey.visible.join('、')+' 变为 '+d.fix.visible.join('、')+' · 已核承托与通路 · 预演，可撤销')
   })
   return
  }
  msg(d.message)
 }catch(e){msg('未确认写入 · '+e.message+'。试改仍在页面上')}
}
for(let k of ['send','save','out','actual','plan','arrange','receive'])on(k,()=>api(k))
on('review',()=>window.open(session?location.pathname+'/compare':'拼法对照.html','_blank','noopener'))
on('again',()=>{
 try{
  const item=JSON.parse(localStorage.getItem('draft'+(session?.id||expectedHash)))
  if(!item||item.rev!==session?.rev)throw Error('没有本版试改记录')
  edit('恢复试改',s=>Object.assign(s,item.s))
 }catch(e){msg(e.message)}
})
async function start(){
 const t=Uint8Array.from(atob($('#data').textContent.trim()),c=>c.charCodeAt(0))
 const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',t)),x=>x.toString(16).padStart(2,'0')).join('')
 if(hash!==expectedHash)throw Error('内嵌模型校验失败')
 book=JSON.parse(await new Response(new Blob([t]).stream().pipeThrough(new DecompressionStream('gzip'))).text())
 // 旧服务刷新时仍发送上一代配方。它只支持水平横梁的下表面。
 for(const rows of Object.values(book.sets))for(const r of rows){
  if(r.socket&&!r.mountFace)r.mountFace={axis:2,side:-.5,normal:[0,0,-1]}
 }
 state=saved=book.initial;session=book.session
 engine=await initGL();loading=false;rebuild();home();shelf();sync();render()
 if(book.study){
  const d=book.study
  edit('斜撑试挂',s=>s.placed[d.id]={...d.wood,code:d.code,scale:d.scale,angle:0})
  inspectLamp()
 }
 if(session?.view){annotation={...session.view,version:session.rev,state:clone(saved)};$('#recall').click()}
 try{
  const note=JSON.parse(localStorage.getItem('note'+(session?.id||expectedHash)))
  if(note&&note.version===session?.rev)annotation=note
 }catch{}
 $('#wait').hidden=true;document.body.dataset.ready='1'
 if(!session){$('#receive').hidden=$('#arrange').hidden=$('#save').hidden=$('#plan').hidden=$('#actual').hidden=$('#out').hidden=$('#send').hidden=true;msg(book.study?'试挂样件 · 点换灯、石拱铜顶或撤销 · 只预演':'只预演 · 保存工程请用联动入口')}
}
window.onresize=()=>{if(split)setSplit(false);request()}
// 展开工具栏会改变画布高度，但不会触发 window.resize。
new ResizeObserver(()=>{if(!loading){if(split)setSplit(false);request()}}).observe(cv)
start().catch(e=>{$('#wait').textContent='打开失败 '+e.message;console.error(e)})

