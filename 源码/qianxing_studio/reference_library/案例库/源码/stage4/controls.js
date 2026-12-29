// 浏览器是可丢弃的试玩副本。带来源编号的圈注可在本机重开。
const states={},ptrs=new Map();let msgTimer=0,lastNote=null,drag=null,stroke=[],marker=false,pinch=null;
let strokeAspect=1,atNote=false;
const fmt=n=>Number(n).toFixed(2)+' 米';
const pos=e=>{let b=cv.getBoundingClientRect();return [e.clientX-b.x,e.clientY-b.y]};
function msg(s,ms=2750){
 clearTimeout(msgTimer);$('#how').hidden=true;$('#info').textContent=s;$('#info').hidden=false;
 msgTimer=setTimeout(()=>$('#info').hidden=true,ms)
}
function stop(){spin=false;$('#spin').classList.remove('on');$('#spin').textContent='自动转'}
function view(key,keepCut=false){
 stop();viewKey=key;const [eye,target,fov]=option.camera[key];
 const delta=sub(eye,target);let r=Math.hypot(...delta),aspect=cv.clientWidth/Math.max(1,cv.clientHeight);
 if(!keepCut&&['main','plan','inside','look','out','approach','back','gate','shore'].includes(key))cut=key==='plan';
 const adjust=['main','shore','back'].includes(key)?Math.max(1,1.485/aspect):key==='sign'||key==='gate'?Math.max(1,1.15/aspect):1;
 pose={target:target.slice(),r:r*adjust,yaw:Math.atan2(delta[0],-delta[1]),pitch:Math.asin(delta[2]/r),fov,ortho:key==='plan'?Math.max(option.camera[key][3]||17.6,19/aspect):0};
 if(key==='plan')pose.yaw=0;
 showPin=key==='main'||key==='gate'||key==='approach';
 all('[data-view]').forEach(b=>b.classList.toggle('on',b.dataset.view===key));
 ui();request(true)
}
function activate(v,keep=false){
 const next=book.options.find(c=>c.code===v);if(!next)return;
 stop();option=next;state=states[v]??={width:option.p.door,hist:[]};
 selected=[];selectionPoint=null;editMode(false);hold=false;
 $('#door').min=Math.round(option.low*100);$('#door').max=Math.round(option.high*100);
 $('#door').disabled=!!next.blocked?.length;
 if(next.blocked?.length)msg('门墙已有手改或锁定，先在 Blender 核对 '+next.blocked[0],5300);
 $('#sub').textContent=book.studio?(v==='A'?'已选主稿 · 本地试改':'备选副本 · 本地试改'):book.single?'从当前活稿打开':'小店试稿';
 all('[data-v]').forEach(b=>b.classList.toggle('on',b.dataset.v===v));
 loadGeometry();
 if(!keep)view('main');else{ui();request(true)}
}
function showSelection(){
 let obj=option.parts[selected[0]];
 $('#part').textContent=obj?(selected.length>1?selected.length+' 件 · ':'')+obj.l+(obj.k==='native'?' · 原生整件 '+obj.a:obj.o==='front.gate'?' · 正门墙':''):'点部件查看来源　·　试改不影响原稿';
 $('#part').title=obj?obj.i+' → '+obj.o+' → '+option.name:'';
 $('#copy').hidden=!obj;
}
function ui(){
 $('#door').disabled=showNote||!!option.blocked?.length;
 for(const b of all('#switch button,#views button,#doorRow button'))b.disabled=showNote;
 $('#metres').textContent=fmt(logicalWidth());$('#door').value=Math.round(logicalWidth()*100);
 $('#door').title=option.blocked?.length?'门墙有保护或手改，需回到活稿核对':'净宽 '+fmt(option.low)+' 至 '+fmt(option.high);
 $('#undo').disabled=showNote||!state.hist.length;
 $('#roof').classList.toggle('on',cut);$('#roof').textContent=cut?'合上屋顶':'剖开屋顶';
 $('#clay').classList.toggle('on',shade==='clay');$('#clay').textContent=shade==='clay'?'彩色':'灰模';
 $('#grey').classList.toggle('on',shade==='grey');$('#grey').textContent=shade==='grey'?'彩色':'黑白';
 $('#sun').classList.toggle('on',night);$('#sun').textContent=night?'白天':'灯下';
 $('#space').style.background=night?'linear-gradient(#203950,#5c8293 70%,#789293)':'linear-gradient(#a4d3df,#f2f1de 51%,#c2dada 82%)';
 $('#hold').classList.toggle('on',hold);$('#hold').textContent=hold?'原门宽':'按住对照';
 $('#recall').hidden=!lastNote;
 showSelection()
}
function selectByPoint(x,y,append,through=false){
 let h=hit(x,y);
 if(through){let list=rayHits(x,y);let next=list.findIndex(t=>selected.includes(t.j));h=list[(next+1)%list.length]||h}
 if(h){
  const n=h.j;
  selected=append?(selected.includes(n)?selected.filter(v=>v!==n):[n,...selected].slice(0,16)):[n];
  selectionPoint=selected[0]===n?h:null;
  if(option.parts[n].o==='front.gate')showPin=true;
 }else if(!append){selected=[];selectionPoint=null}
 showSelection();request()
}
function reference(){
 return {schema:'stage4.selection.v1',...option.identity,digest:option.digest,option:option.code,
  width:state.width,visibility:{cut,shade,night},view:pose,focus:selectionPoint,
  parts:selected.map(n=>{const p=option.parts[n];return {part_id:p.i,owner_id:p.o,uid:p.uid||null,name:p.l,native:p.a||null}})}
}
function width(v){
 state.width=clamp(Math.round(100*v)/100,option.low,option.high);ui();request(true)
}
function commit(w){
 if(Math.abs(w-state.width)>.0001){
  state.hist.push(w);if(state.hist.length>40)state.hist.shift();
  if(option.limitsBy?.length&&(state.width===option.high||state.width===option.low))msg('已到可拖范围。保留门旁的手摆件');
  else if(state.width===option.high)msg('已到 '+fmt(option.high)+'，再宽会挤占旁窗');
 }
 ui();request(true)
}
cv.oncontextmenu=e=>e.preventDefault();
cv.onpointerdown=e=>{
 stop();cv.setPointerCapture(e.pointerId);ptrs.set(e.pointerId,pos(e));
 if(ptrs.size===1){pointer={p:pos(e),moved:false,pose:structuredClone(pose),pan:e.button!==0||e.ctrlKey}}
 else{const [a,b]=[...ptrs.values()];pinch={d:Math.hypot(...sub(a,b)),r:pose.r,o:pose.ortho};pointer=null}
};
cv.onpointermove=e=>{
 if(!ptrs.has(e.pointerId))return;ptrs.set(e.pointerId,pos(e));
 if(ptrs.size===2&&pinch){
   let [a,b]=[...ptrs.values()];let s=pinch.d/Math.max(1,Math.hypot(...sub(a,b)));
   if(pose.ortho)pose.ortho=clamp(pinch.o*s,3,65);else pose.r=clamp(pinch.r*s,.48,70);request();return
 }
 if(!pointer)return;
 const q=pointer,[dx,dy]=sub(pos(e),q.p);
 if(!q.moved&&Math.abs(dx)+Math.abs(dy)<4)return;
 q.moved=true;$('#how').hidden=true;
 if(q.pan){
   let f=pose.ortho||pose.r/lastCamera.y*2;
   pose.target=add(q.pose.target,add(mul(lastCamera.r,-dx*f/cv.clientHeight),mul(lastCamera.u,dy*f/cv.clientHeight)))
 }else{
   pose.yaw=q.pose.yaw-dx*.0075;pose.pitch=clamp(q.pose.pitch+dy*.006,-.174,Math.PI/2-.016);
   if(pose.ortho)pose.ortho=0
 }
 all('[data-view]').forEach(b=>b.classList.remove('on'));request()
};
cv.onpointerup=e=>{ptrs.delete(e.pointerId);if(pointer&&!pointer.moved&&!pointer.pan)selectByPoint(...pos(e),e.shiftKey,e.altKey);pointer=null;pinch=null};
cv.onpointercancel=()=>{ptrs.clear();pointer=null;pinch=null};
cv.onwheel=e=>{e.preventDefault();stop();let d=Math.exp(clamp(e.deltaY*.0011,-.28,.28));if(pose.ortho)pose.ortho=clamp(pose.ortho*d,2,70);else pose.r=clamp(pose.r*d,.43,74);request()};cv.addEventListener('wheel',e=>e.preventDefault(),{passive:false});
pin.onpointerdown=e=>{
 e.preventDefault();stop();pin.setPointerCapture(e.pointerId);
 const x=screen([logicalWidth()/2+.091,-.215,1.257])[0],y=screen([logicalWidth()/2+.591,-.215,1.257])[0];
 drag={x:e.clientX,value:state.width,px:clamp(Math.abs(y-x)*2.5,70,136)};
 selected=[option.parts.findIndex(o=>o.i==='gate.jamb.R')].filter(n=>n>=0);selectionPoint=null;
 pin.classList.add('engaged');showSelection();request()
};
pin.onpointermove=e=>{if(drag)width(drag.value+(e.clientX-drag.x)/drag.px)};
function release(cancel=false){
 if(!drag)return;let d=drag;drag=null;pin.classList.remove('engaged');
 if(cancel)width(d.value);else commit(d.value)
}
pin.onlostpointercapture=()=>release();pin.onpointercancel=()=>release(true);
let pending=null;
$('#door').oninput=e=>{stop();if(pending==null)pending=state.width;width(e.target.valueAsNumber/100)};
$('#door').onchange=()=>{if(pending!=null){commit(pending);pending=null}};
$('#undo').onclick=()=>{if(state.hist.length)width(state.hist.pop())};
$('#hold').onpointerdown=e=>{e.preventDefault();e.currentTarget.setPointerCapture(e.pointerId);hold=true;ui();request(true)};
const unhold=()=>{if(hold){hold=false;ui();request(true)}};
$('#hold').onlostpointercapture=unhold;window.addEventListener('blur',unhold);
$('#reset').onclick=()=>{selected=[];selectionPoint=null;view('main')};
$('#spin').onclick=()=>{if(spin){stop();return}spin=true;$('#spin').classList.add('on');$('#spin').textContent='停下';request()};
$('#roof').onclick=()=>{cut=!cut;ui();request(true)};
$('#sun').onclick=()=>{night=!night;ui();request()};
$('#clay').onclick=()=>{shade=shade==='clay'?'color':'clay';ui();request()};
$('#grey').onclick=()=>{shade=shade==='grey'?'color':'grey';ui();request()};
all('[data-view]').forEach(b=>b.onclick=()=>view(b.dataset.view));
all('[data-v]').forEach(b=>b.onclick=()=>activate(b.dataset.v,true));
$('#help').onclick=()=>$('#tips').showModal();
$('#copy').onclick=async()=>{
 const s=JSON.stringify(reference());
 try{await navigator.clipboard.writeText(s);msg('已复制部位、门宽和角度')}catch{let el=document.createElement('textarea');el.value=s;document.body.append(el);el.select();let ok=document.execCommand('copy');el.remove();msg(ok?'已复制部位和角度':'可直接告诉我部位名和门宽')}
};
function drawStroke(){
 const ctx=circleCanvas.getContext('2d');let w=circleCanvas.width=cv.clientWidth,h=circleCanvas.height=cv.clientHeight;
 if(!stroke.length)return;
 ctx.strokeStyle='#ff7333';ctx.lineWidth=3;ctx.lineJoin='round';ctx.beginPath();
 stroke.forEach(([x,y],i)=>{const px=(x-.5)*strokeAspect*h+w*.5;i?ctx.lineTo(px,y*h):ctx.moveTo(px,y*h)});if(!marker)ctx.closePath();ctx.stroke()
}
function editMode(b){
 showNote=b;circleCanvas.hidden=!b;$('#noteBox').hidden=!b;$('#note').classList.toggle('on',b);
 if(!b){stroke=[];marker=false;atNote=false;$('#remark').value=''}else{stop();drawStroke()}
 $('#still').hidden=$('#exportNote').hidden=!atNote;
 ui();
 request()
}
$('#note').onclick=()=>editMode(!showNote);
circleCanvas.onpointerdown=e=>{circleCanvas.setPointerCapture(e.pointerId);stroke=[];marker=true;
 strokeAspect=cv.clientWidth/cv.clientHeight;circleCanvas.onpointermove(e)};
circleCanvas.onpointermove=e=>{if(marker){const [x,y]=pos(e);stroke.push([x/cv.clientWidth,y/cv.clientHeight]);drawStroke()}};
circleCanvas.onpointerup=()=>{
 marker=false;drawStroke();if(stroke.length<3)return;
 let xy=stroke.reduce((r,s)=>add(r,s),[0,0]);selectByPoint(xy[0]*cv.clientWidth/stroke.length,xy[1]*cv.clientHeight/stroke.length,false)
};
$('#cancelNote').onclick=()=>editMode(false);
const noteKey='inlet.note.'+expectedHash;
$('#saveNote').onclick=()=>{
 try{
  if(stroke.length<3){msg('先按住鼠标圈一处');return}
  render();drawStroke();
  let c=document.createElement('canvas');c.width=Math.min(cv.width,1600);c.height=Math.round(cv.height*c.width/cv.width);let ctx=c.getContext('2d');
  ctx.fillStyle=night?'#39586c':'#d8e7df';ctx.fillRect(0,0,c.width,c.height);ctx.drawImage(cv,0,0,c.width,c.height);ctx.drawImage(circleCanvas,0,0,c.width,c.height);
  const note={...reference(),schema:'stage4.note.v1',stamp:new Date().toISOString(),text:$('#remark').value,stroke,strokeAspect,
    savedView:viewKey,size:[cv.clientWidth,cv.clientHeight],image:c.toDataURL('image/jpeg',.89)};
  localStorage.setItem(noteKey,JSON.stringify(note));lastNote=note;editMode(false);ui();msg('已保存在本机，重开后点「回到圈注」')
 }catch(e){msg('保存失败，请保留这幅画面。'+e.message)}
};
function validNote(n){
 const t=book.options.find(x=>x.code===n?.option);
 if(!t||n.schema!=='stage4.note.v1'||t.digest!==n.digest||!Object.keys(t.identity).every(k=>n[k]===t.identity[k]))return false;
 const v=n.view,q=n.visibility;
 const ok=xy=>Array.isArray(xy)&&xy.length===2&&xy.every(Number.isFinite);
 return typeof n.text==='string'&&n.text.length<=180&&typeof n.image==='string'&&n.image.startsWith('data:image/jpeg;base64,')&&n.image.length<5000000&&
     v&&[v.r,v.yaw,v.pitch,v.fov,v.ortho].every(Number.isFinite)&&v.r>0&&v.r<500&&v.fov>5&&v.fov<160&&v.ortho>=0&&v.ortho<150&&
     Array.isArray(v.target)&&v.target.length===3&&v.target.every(Number.isFinite)&&Object.hasOwn(t.camera,n.savedView)&&
     q&&typeof q.cut==='boolean'&&typeof q.night==='boolean'&&['color','clay','grey'].includes(q.shade)&&
     ok(n.size)&&n.size.every(x=>x>0)&&n.width>=t.low&&n.width<=t.high&&Number.isFinite(n.width)&&
     Array.isArray(n.stroke)&&n.stroke.length>=3&&n.stroke.length<=40000&&n.stroke.every(ok)&&
     Array.isArray(n.parts)&&n.parts.length<=16&&n.parts.every(o=>t.parts.some(x=>x.i===o.part_id&&x.o===o.owner_id&&(x.uid||null)===o.uid));
}
function restoreNote(n){
 if(!validNote(n)){msg('旧圈注无法直接应用到当前稿');return}
 activate(n.option);state.width=n.width;pose=structuredClone(n.view);viewKey=n.savedView;
 ({cut,night,shade}=n.visibility);selected=n.parts.map(x=>option.parts.findIndex(o=>o.i===x.part_id)).filter(n=>n>=0);selectionPoint=n.focus;
 stroke=n.stroke;strokeAspect=n.strokeAspect||n.size[0]/n.size[1];$('#remark').value=n.text;atNote=true;
 lastNote=n;
 all('[data-view]').forEach(b=>b.classList.toggle('on',b.dataset.view===viewKey));
 ui();editMode(true);request(true)
};
$('#recall').onclick=()=>restoreNote(lastNote);
$('#still').onclick=()=>{$('#picture').src=lastNote.image;$('#oldText').textContent=lastNote.text;$('#original').showModal()};
$('#exportNote').onclick=async()=>{
 try{await navigator.clipboard.writeText(JSON.stringify(lastNote));msg('已复制保存时的截图、文字、角度和部位。粘贴到同版网页即可恢复。')}
 catch{msg('未获剪贴板权限。原圈注保留在这个浏览器中。')}
};
window.addEventListener('paste',e=>{
 if(e.target.matches('input,textarea'))return;
 const val=e.clipboardData.getData('text/plain');
 if(val.length>6200000||!val.includes('stage4.note.v1'))return;
 try{restoreNote(JSON.parse(val))}catch{msg('圈注不完整，保留当前画面')}
});
window.onkeydown=e=>{
 if(e.target.matches('input[type=text],#remark'))return;
 if(showNote){if(e.key==='Escape')editMode(false);return}
 if(e.ctrlKey&&e.code==='KeyZ'){e.preventDefault();$('#undo').click()}
 if(e.code==='Escape'){release(true);editMode(false);stop();selected=[];showSelection();request()}
 if(e.code==='Space'&&!e.repeat){e.preventDefault();hold=true;ui();request(true)}
};
window.onkeyup=e=>{if(e.code==='Space')unhold()};
new ResizeObserver(()=>{if(!loading){if(showNote)drawStroke();request()}}).observe(cv);
async function init(){
 const t=Uint8Array.from(atob($('#data').textContent.trim()),c=>c.charCodeAt(0));
 if(!globalThis.crypto?.subtle)throw Error('请用本机文件或本机预览地址打开');
 const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',t)),x=>x.toString(16).padStart(2,'0')).join('');
 if(hash!==expectedHash)throw Error('内嵌模型和这份页面不匹配');
 const z=new Blob([t]).stream().pipeThrough(new DecompressionStream('gzip'));
 book=JSON.parse(await new Response(z).text());
 if(book.in_game_verified!==false||book.mode!=='viewer')throw Error('不接受伪造的游戏标签');
 if(book.studio){
  if(!book.base?.version||book.options.length!==2||book.options.some((o,i)=>{
    const a=o.identity,c=i?'B':'A';
    return o.code!==c||o.p.code!==c||a.project_id!=='inlet-tea-'+c||a.instance_id!=='waterside-'+c||
      !a.version||!a.blend_sha256||!a.lineage_id||!a.revision||!o.parts.length||
      new Set(o.parts.map(q=>q.uid)).size!==o.parts.length||
      o.parts.some(q=>!q.uid||!q.i)||(!i&&!Object.keys(book.base).every(k=>book.base[k]===a[k]))
   }))throw Error('门店页面混入其他版本或缺少部位')
 }
 try{let n=JSON.parse(localStorage.getItem(noteKey)||'null');if(validNote(n))lastNote=n}catch{}
 for(const btn of all('[data-v]'))btn.hidden=!book.options.some(x=>x.code===btn.dataset.v);
 engine=await initGL();loading=false;activate(book.options[0].code);
 render();if(engine.gl.getError())throw Error('渲染初始化失败，保留原文件');
 $('#wait').hidden=true;document.body.dataset.ready='1';
}
init().catch(e=>{$('#wait').textContent='打开失败。'+e.message;console.error(String(e))});
