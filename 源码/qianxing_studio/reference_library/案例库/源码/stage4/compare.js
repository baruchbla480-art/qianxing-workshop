// 两边独立几何和阴影。共享相机与灯光，显示和选件使用同一批三角面。
let slots=[],pair=null,layout='wipe',mix=.5,solo=-1,clicked=null,grip=null,panels=[],pointers=new Map(),zoom=null;
const guide=document.createElement('canvas');
guide.style.cssText='pointer-events:none;position:absolute;inset:0;width:100%;height:100%;z-index:2';
$('#space').append(guide);guide.hidden=true;
function drawGuide(){
 const m=pair.mark;
 guide.hidden=!m||viewKey!==pair.view;
 if(guide.hidden)return;
 const w=cv.clientWidth,h=cv.clientHeight;
 guide.width=2*w;guide.height=2*h;
 const g=guide.getContext('2d');g.scale(2,2);
 for(const p of panels){
  const project=v=>{const [x,y,z]=screen(v);return [w*p.local+x/p.fac,y,z]};
  g.save();g.beginPath();g.rect(w*p.left,0,w*(p.right-p.left),h);g.clip();
  if(m.route){
   g.lineJoin=g.lineCap='round';
   for(const [color,wide] of [['#fff',6],['#157968',3]]){
    g.strokeStyle=color;g.lineWidth=wide;g.beginPath();
    m.route.forEach((v,i)=>{const [x,y,z]=project(v);if(z>0)i?g.lineTo(x,y):g.moveTo(x,y)});
    g.stroke()
   }
  }
  const [x,y,z]=project(m.point);
  if(z>0&&x>=0&&x<w&&y>=0&&y<h){
   const tint=m.route?'#157968':p.i?'#18796e':'#cc382b';
   g.strokeStyle='#fff';g.lineWidth=6;g.beginPath();g.arc(x,y,13,0,Math.PI*2);g.stroke();
   g.strokeStyle=tint;g.lineWidth=3;g.stroke();
   g.beginPath();g.moveTo(x,y-14);g.lineTo(x,y-39);g.stroke();
   g.fillStyle=tint;g.font='bold 13px "Microsoft YaHei",sans-serif';g.textAlign='center';
   let label=m.labels[p.i],tw=g.measureText(label).width+20;
   g.beginPath();g.roundRect(x-tw/2,y-61,tw,25,6);g.fill();
   g.fillStyle='#fff';g.fillText(label,x,y-44)
  }
  g.restore()
 }
}
const divider=$('#divider'),overlay=document.createElement('canvas');
overlay.style.cssText='pointer-events:none;position:absolute;inset:0;width:100%;height:100%';cv.after(overlay);
const texture=overlay.getContext('2d');
function extraBuffer(){
 const {gl,size}=engine,buf=gl.createBuffer(),sm=gl.createTexture(),fbo=gl.createFramebuffer();
 gl.activeTexture(gl.TEXTURE1);gl.bindTexture(gl.TEXTURE_2D,sm);
 gl.texImage2D(gl.TEXTURE_2D,0,gl.DEPTH_COMPONENT24,size,size,0,gl.DEPTH_COMPONENT,gl.UNSIGNED_INT,null);
 for(const k of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T])gl.texParameteri(gl.TEXTURE_2D,k,gl.CLAMP_TO_EDGE)
 for(const k of [gl.TEXTURE_MIN_FILTER,gl.TEXTURE_MAG_FILTER])gl.texParameteri(gl.TEXTURE_2D,k,gl.LINEAR)
 gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_COMPARE_MODE,gl.COMPARE_REF_TO_TEXTURE);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_COMPARE_FUNC,gl.LEQUAL);
 gl.bindFramebuffer(gl.FRAMEBUFFER,fbo);gl.framebufferTexture2D(gl.FRAMEBUFFER,gl.DEPTH_ATTACHMENT,gl.TEXTURE_2D,sm,0);
 gl.drawBuffers([gl.NONE]);gl.readBuffer(gl.NONE);
 if(gl.checkFramebufferStatus(gl.FRAMEBUFFER)!==gl.FRAMEBUFFER_COMPLETE)throw Error('对照阴影缓冲不可用')
 gl.bindFramebuffer(gl.FRAMEBUFFER,null);
 return {buf,sm,fbo}
}
function bindSlot(i){
 let s=slots[i];option=s.obj;state=s.state;geo=s.geo;
 const {gl,u}=engine;
 gl.bindBuffer(gl.ARRAY_BUFFER,s.buf);
 for(const [j,q,z] of [[0,3,0],[1,3,3],[2,4,6],[3,2,10],[4,4,12]])gl.vertexAttribPointer(j,q,gl.FLOAT,false,64,z*4);
 gl.activeTexture(gl.TEXTURE1);gl.bindTexture(gl.TEXTURE_2D,s.sm);
 gl.uniform3fv(u.lamps,book.lights.flat());gl.uniform2f(u.edit,0,cut?1:0);
 gl.uniform3f(u.opts,shade==='clay'||s.obj.white?1:0,night?1:0,shade==='grey'?1:0);
 const v=new Int32Array(16);s.selected.slice(0,16).forEach((x,j)=>v[j]=x+1);gl.uniform4iv(u.picks,v);
}
function drawBoth(){
 const {gl,u,size}=engine;
 const scale=Math.min(2,Math.max(window.devicePixelRatio||1,1.35),Math.sqrt(2520000/(cv.clientWidth*cv.clientHeight)));
 const w=Math.max(2,Math.round(cv.clientWidth*scale/2)*2),h=Math.max(1,Math.round(cv.clientHeight*scale));
 if(cv.width!==w||cv.height!==h){cv.width=w;cv.height=h;overlay.width=w;overlay.height=h}
 gl.disable(gl.SCISSOR_TEST);
 if(lightDirty){
  for(let i=0;i<2;i++){
   bindSlot(i);gl.bindTexture(gl.TEXTURE_2D,null);gl.bindFramebuffer(gl.FRAMEBUFFER,slots[i].fbo);
   gl.viewport(0,0,size,size);gl.clear(gl.DEPTH_BUFFER_BIT);
   gl.uniform1i(u.pass,1);gl.uniformMatrix4fv(u.vp,false,lightVP.m);gl.drawArrays(gl.TRIANGLES,0,geo.length/16);
   gl.bindFramebuffer(gl.FRAMEBUFFER,null);
  }
  lightDirty=false
 }
 const show=hold?0:solo,side=show<0&&layout==='both',over=show<0&&layout==='over',n=side?w/2:w,line=Math.round(w*mix);
 gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
 lastCamera=makeCam(n/h);
 gl.uniform3fv(u.eye,lastCamera.eye);gl.uniform1i(u.pass,0);gl.uniformMatrix4fv(u.vp,false,lastCamera.m);
 panels=[];
 overlay.hidden=!over;
 for(let i=0;i<2;i++){
  if(show>=0&&i!==show)continue;
  const left=side?n*i:(show<0&&!over&&i?line:0),right=side?n*(i+1):(show<0&&!over&&!i?line:w);
  gl.viewport(side?n*i:0,0,n,h);gl.enable(gl.SCISSOR_TEST);gl.scissor(left,0,right-left,h);
  gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
  bindSlot(i);gl.drawArrays(gl.TRIANGLES,0,geo.length/16);
  if(over&&!i){
    texture.clearRect(0,0,w,h);texture.drawImage(cv,0,0);overlay.style.opacity=mix;
  }
  panels.push({i,left:left/w,right:right/w,local:side?i/2:0,fac:side?2:1})
 }
 gl.disable(gl.SCISSOR_TEST);
 drawGuide()
}
function stop(){spin=false;$('#spin').textContent='自动转';$('#spin').classList.remove('on')}
function resetView(key){
 stop();viewKey=key;const [eye,target,fov]=key==='spot'?pair.mark.camera:key==='detail'?pair.closeup:slots[0].obj.camera[key];
 const v=sub(eye,target), r=Math.hypot(...v), aspect=cv.clientWidth/Math.max(1,cv.clientHeight)/(layout==='both'&&solo<0?2:1);
 const factor=['main','back','shore'].includes(key)?Math.max(1,1.51/aspect):['sign','gate'].includes(key)?Math.max(1,1.00/aspect):1;
 pose={target:target.slice(),r:r*factor,yaw:Math.atan2(v[0],-v[1]),pitch:Math.asin(v[2]/r),fov,ortho:key==='plan'?Math.max(slots[0].obj.camera[key][3]||17.6,19/aspect):0};
 cut=key==='plan';
 if(key==='detail')mix=.29;
 if(pair.mark&&key===pair.view){
  clicked=null;mix=layout==='wipe'?.72:.5;
  for(const s of slots)s.selected=s.obj.parts.map((o,j)=>pair.mark.ids.includes(o.i)?j:-1).filter(j=>j>=0)
 }
 if(cut)pose.yaw=0;
 all('[data-view]').forEach(b=>b.classList.toggle('on',b.dataset.view===key));
 update();request(true)
}
function loadPair(n){
 stop();pair=book.pairs[n];
 const {gl}=engine;
 const images=[pair.left,pair.right].map(code=>book.options.find(x=>x.code===code));
 if(!images.every(x=>x&&x.identity.project_id===book.base.project_id))throw Error('对照作品不一致');
 for(let i=0;i<2;i++){
  const o=images[i];
  if(!pair.study && (o.identity.lineage_id!==book.base.lineage_id || o.identity.blend_sha256!==book.base.blend_sha256))throw Error('来源活稿不符')
  if(o.tags.in_game_verified!==undefined&&o.tags.in_game_verified!==false)throw Error('文件含游戏通过标签');
  const s=slots[i];s.obj=o;s.state={width:o.p.door};
  s.geo=null;s.geo=partsBuffer(book,o.parts);s.selected=[];
  gl.bindBuffer(gl.ARRAY_BUFFER,s.buf);gl.bufferData(gl.ARRAY_BUFFER,s.geo,gl.STATIC_DRAW);
  const p=$(i?'#right':'#left');
  p.textContent=o.name;const span=document.createElement('span');
  const t=o.tags.counts;
  span.textContent=t?t.decorations+' 件 · '+t.hosts+' 组':o.code==='src'?o.parts.length+' 个源部位':o.badge||'';
  p.appendChild(span);
 }
 clicked=null;mix=.5;hold=false;solo=-1;$('#subject').selectedIndex=n;
 resetView(pair.view||'main');request(true)
}
function update(){
 const mode=hold?0:solo;
 divider.hidden=mode>=0||layout==='over';
 divider.classList.toggle('fixed',layout==='both');divider.style.left=100*(layout==='both'?.5:mix)+'%';
 divider.setAttribute('aria-valuenow',Math.round(mix*100));
 $('#mix').value=Math.round(mix*100);$('#mix').disabled=layout==='both';
 $('#roof').textContent=cut?'合上屋顶':'剖开屋顶';$('#roof').classList.toggle('on',cut);
 $('#sun').textContent=night?'白天':'灯下';$('#sun').classList.toggle('on',night);
 $('#clay').textContent=shade==='clay'?'彩色':'灰模';$('#clay').classList.toggle('on',shade==='clay');
 $('#grey').textContent=shade==='grey'?'彩色':'黑白';$('#grey').classList.toggle('on',shade==='grey');
 $('#space').style.background=night?'linear-gradient(#203950,#5c8293 70%,#789293)':'linear-gradient(#a4d3df,#f2f1de 51%,#c2dada 82%)';
 $('#left').hidden=mode===1||mode<0&&mix===0&&layout!=='both';
 $('#right').hidden=mode===0||mode<0&&mix===1&&layout!=='both';
 all('[data-solo]').forEach(b=>{b.classList.toggle('on',+b.dataset.solo===mode);b.textContent=+b.dataset.solo===mode?'看两边':(+b.dataset.solo?'只看右':'只看左')});
 all('[data-layout]').forEach(b=>b.classList.toggle('on',b.dataset.layout===layout&&mode===-1));
 $('#hold').classList.toggle('on',hold);
 $('#part').textContent=clicked?clicked.name:pair.note;
 $('#part').title=$('#part').textContent;$('#source').hidden=!clicked;
}
function clearSelection(){clicked=null;for(const s of slots)s.selected=[]}
function selectPoint(x,y){
 const unitX=x/cv.clientWidth;const over=layout==='over'&&solo===-1&&!hold;
 const p=over?panels[mix>.5?0:1]:panels.find(s=>unitX>=s.left&&unitX<=s.right);
 if(!p)return;
 bindSlot(p.i);const result=hit((unitX-p.local)*cv.clientWidth*p.fac,y);
 clearSelection();
 if(result){
  const item=option.parts[result.j],keys=new Set(item.src||[item.i]);
  for(const s of slots){
   s.obj.parts.forEach((o,i)=>{if((o.src||[o.i]).some(k=>keys.has(k)))s.selected.push(i)});
  }
  clicked={name:item.l+'　'+slots[0].selected.length+' ↔ '+slots[1].selected.length+' 件',keys:[...keys],item,
           where:result.where.map(x=>x.toFixed(3)).join('，'),side:p.i}
 }
 update();request()
}
function details(part=false){
 const d=$('#fact');d.replaceChildren();
 function line(name,text){let p=document.createElement('p'),b=document.createElement('strong');b.textContent=name+'　';p.append(b,document.createTextNode(text));d.appendChild(p)}
 $('#dialogTitle').textContent=part?clicked.name:pair.title;
 if(part){
  line('实物',clicked.item.i+' · '+clicked.item.o);line('源部位',clicked.keys.join('、'));
  line('落点',clicked.where+' 米，Blender 世界坐标');
  for(let i=0;i<2;i++){
   let s=slots[i],ids=s.selected.map(j=>s.obj.parts[j]);
   let tags=ids.map(x=>x.gid?'装饰 '+x.gid+' / 组 '+x.host:x.i);
   line(s.obj.name,tags.join('，')||'此侧无对应部位')
  }
  if(slots.some(s=>s.selected.length>16))line('显示','每侧最多高亮 16 件，上方列出全部对应。')
 }else{
  line('看这里',pair.note);line('保留与变化',pair.explain);
  if(pair.closeup)line('补拍近景','两边共用左灯近景。按住看左侧的原灯，点门前可看左右两盏。')
  if(pair.mark)line('量测对象',pair.mark.ids.join('、')+'。标记始终对准检测点，复位可重看。')
  if(pair.changed){
   line('已保存的步骤',pair.steps.map(s=>s.title+' '+s.count+' 件').join('，'));
   let list=document.createElement('details'),heading=document.createElement('summary');
   heading.textContent='展开前后实物差异 · '+pair.changed.length+' 件';list.append(heading);
   let p=document.createElement('p');p.textContent=pair.changed.join('、');list.append(p);d.append(list)
  }
  for(const s of slots){
   const t=s.obj.tags,data=t.counts;
   if(data)line(s.obj.name,data.source_objects+' 个源部位 → '+data.request_rows+' 行请求 → '+data.decorations+' 件装饰，'+data.hosts+' 个静态组合，共 '+data.records+' 条记录。独立实体 '+data.static_entities+'，自定义元件 '+data.custom_prefabs+'。文件摘要 '+t.gia_sha256.slice(0,16));
   else if(s.obj.detail)line(s.obj.name,s.obj.detail)
  }
  line('看法','两边共用同一台相机和光线。转动与滚轮同步，右键拖动平移。点部件可追到来源。叠看时点选较浓的一侧。')
 }
 $('#tips').showModal()
}
function mouse(e){const b=cv.getBoundingClientRect();return [e.clientX-b.x,e.clientY-b.y]}
cv.oncontextmenu=e=>e.preventDefault();
cv.onpointerdown=e=>{
 stop();cv.setPointerCapture(e.pointerId);pointers.set(e.pointerId,mouse(e));
 if(pointers.size===1)pointer={start:mouse(e),pose:structuredClone(pose),pan:e.button!==0||e.ctrlKey,moved:false};
 else{let [a,b]=pointers.values();zoom={d:Math.hypot(...sub(a,b)),r:pose.r,o:pose.ortho};pointer=null}
};
cv.onpointermove=e=>{
 if(!pointers.has(e.pointerId))return;pointers.set(e.pointerId,mouse(e));
 if(pointers.size===2&&zoom){let [a,b]=pointers.values(),f=zoom.d/Math.max(1,Math.hypot(...sub(a,b)));if(pose.ortho)pose.ortho=clamp(zoom.o*f,2,60);else pose.r=clamp(zoom.r*f,.26,80);request();return}
 if(!pointer)return;
 let p=pointer,[x,y]=sub(mouse(e),p.start);if(!p.moved&&Math.abs(x)+Math.abs(y)<4)return;
 p.moved=true;
 if(p.pan){let scale=(pose.ortho||2*pose.r/lastCamera.y)/cv.clientHeight;
  pose.target=add(p.pose.target,add(mul(lastCamera.r,-x*scale),mul(lastCamera.u,y*scale)))}
 else{pose.pitch=clamp(p.pose.pitch+y*.006,-.16,Math.PI/2-.012);pose.yaw=p.pose.yaw-x*.0075;pose.ortho=0}
 all('[data-view]').forEach(b=>b.classList.remove('on'));request()
};
cv.onpointerup=e=>{pointers.delete(e.pointerId);if(pointer&&!pointer.moved&&!pointer.pan)selectPoint(...mouse(e));pointer=null;zoom=null};
cv.onpointercancel=()=>{pointers.clear();zoom=null;pointer=null};
cv.addEventListener('wheel',e=>{
 e.preventDefault();stop();const d=Math.exp(clamp(e.deltaY*.0011,-.29,.29));
 if(pose.ortho)pose.ortho=clamp(pose.ortho*d,2,68);else pose.r=clamp(pose.r*d,.26,80);request()
},{passive:false});
function adjust(v){solo=-1;mix=clamp(v,0,1);update();request()}
divider.onpointerdown=e=>{if(layout!=='wipe')return;divider.setPointerCapture(e.pointerId);grip=e.pointerId};
divider.onpointermove=e=>{if(grip===e.pointerId)adjust(mouse(e)[0]/cv.clientWidth)};
divider.onlostpointercapture=()=>grip=null;
divider.onkeydown=e=>{if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();adjust(mix+(e.key==='ArrowRight'?.02:-.02))}};
$('#mix').oninput=e=>adjust(e.target.valueAsNumber/100);
$('#roof').onclick=()=>{cut=!cut;update();request(true)};
$('#sun').onclick=()=>{night=!night;update();request()};
$('#clay').onclick=()=>{shade=shade==='clay'?'color':'clay';update();request()};
$('#grey').onclick=()=>{shade=shade==='grey'?'color':'grey';update();request()};
$('#spin').onclick=()=>{if(spin)return stop();spin=true;$('#spin').textContent='停下';$('#spin').classList.add('on');request()};
$('#reset').onclick=()=>{clearSelection();mix=.5;solo=-1;resetView(pair.view||'main')};
$('#details').onclick=()=>details(false);$('#source').onclick=()=>details(true);
all('[data-view]').forEach(b=>b.onclick=()=>resetView(b.dataset.view));
all('[data-layout]').forEach(b=>b.onclick=()=>{
 let resize=layout==='both'||b.dataset.layout==='both';layout=b.dataset.layout;solo=-1;mix=.5;
 if(resize&&$('.on[data-view]'))resetView(viewKey);else {update();request()}
});
all('[data-solo]').forEach(b=>b.onclick=()=>{const n=+b.dataset.solo;solo=n===solo?-1:n;update();request()});
$('#hold').onpointerdown=e=>{e.currentTarget.setPointerCapture(e.pointerId);hold=true;update();request()};
function release(){hold=false;update();request()}
$('#hold').onlostpointercapture=release;
window.onblur=()=>{if(!loading)release()};
window.onkeydown=e=>{if(e.key==='Escape'){clearSelection();stop();update();request()}if(e.code==='Space'&&!e.repeat&&e.target===cv){e.preventDefault();hold=true;update();request()}};
window.onkeyup=e=>{if(hold&&e.code==='Space')release()};
new ResizeObserver(()=>{if(!loading)request()}).observe(cv);
async function init(){
 let raw=Uint8Array.from(atob($('#data').textContent.trim()),c=>c.charCodeAt(0));
 let hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',raw)),x=>x.toString(16).padStart(2,'0')).join('');
 if(hash!==expectedHash)throw Error('对照数据与网页不匹配');
 book=JSON.parse(await new Response(new Blob([raw]).stream().pipeThrough(new DecompressionStream('gzip'))).text());
 if(book.in_game_verified!==false||book.mode!=='compare')throw Error('只接受离线对照');
 if(book.diagnostic){document.title='临水茶铺 · 场地实查';$('h1').textContent='场地实查';$('#sub').textContent='故意放错的样件与修正对照'}
 const ids=new Set(),studyOnly=new Set(book.pairs.filter(q=>q.study).flatMap(q=>[q.left,q.right]));
 for(const c of book.options){
  const r=c.tags,src=c.identity;
  if(ids.has(c.code)||!['lineage_id','instance_id','project_id'].every(k=>src[k]===book.base[k]))throw Error('对照含重名或异代次作品');
  ids.add(c.code);
  if(c.code==='src'||!studyOnly.has(c.code)||r.counts){
   if(!Object.keys(book.base).every(k=>src[k]===book.base[k]))throw Error('来源活稿不符');
  }
  if(r.counts&&(r.in_game_verified!==false||!r.verification?.source_checked||!r.verification?.python||!r.verification?.node||
    r.verification.in_game_verified!==false||r.level!==c.code||r.blend_sha256!==src.blend_sha256||r.source_version!==src.version||
    r.counts.decorations!==c.parts.length||r.revision!==src.revision||r.project_id!==src.project_id||r.lineage_id!==src.lineage_id))
    throw Error('回读版次、件数或离线核对不一致');
  if(r.in_game_verified!==undefined&&r.in_game_verified!==false)throw Error('文件含游戏通过标签');
 }
 if(book.pairs.some(q=>!ids.has(q.left)||!ids.has(q.right)))throw Error('缺少成对的显示实物');
 for(const q of book.pairs){const o=document.createElement('option');o.textContent=q.title;$('#subject').append(o)}
 $('#subject').onchange=e=>loadPair(e.target.selectedIndex);
 engine=await initGL();const {buf,sm,fbo}=engine;
 slots=[{buf,sm,fbo},extraBuffer()];loading=false;loadPair(0);render();
 if(engine.gl.getError())throw Error('绘制未完成');
 $('#wait').hidden=true;document.body.dataset.ready='1'
}
init().catch(e=>{$('#wait').textContent='打开失败。'+e.message;console.error(String(e))})
