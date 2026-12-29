// 离线渲染。显色、透空的叶片、阴影、选件都画同一批三角面。
const $=s=>document.querySelector(s), all=s=>Array.from(document.querySelectorAll(s));
const cv=$('#stage'),pin=$('#pin'),circleCanvas=$('#mark'),TAU=Math.PI*2;
const add=(a,b)=>a.map((v,i)=>v+b[i]),sub=(a,b)=>a.map((v,i)=>v-b[i]),mul=(a,t)=>a.map(v=>v*t);
const dot=(a,b)=>a.reduce((s,v,i)=>s+v*b[i],0),cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
const unit=a=>mul(a,1/(Math.hypot(...a)||1)),clamp=(x,a,b)=>Math.max(a,Math.min(b,x));
const instance=(m,a)=>[m[0]*a[0]+m[1]*a[1]+m[2]*a[2]+m[3],m[4]*a[0]+m[5]*a[1]+m[6]*a[2]+m[7],m[8]*a[0]+m[9]*a[1]+m[10]*a[2]+m[11]];
function camera(eye,tar,aspect,angle,near=.028,far=120,ortho=0){
 const f=unit(sub(tar,eye)),r=unit(cross(f,Math.abs(f[2])>.9999?[0,1,0]:[0,0,1])),u=cross(r,f);
 const y=ortho?2/ortho:1/Math.tan(angle*Math.PI/360),x=y/aspect;
 const row=(v,t,z=0)=>[...mul(v,t),z-dot(v,eye)*t];
 const out=[row(r,x),row(u,y),ortho?row(f,2/(far-near),-(far+near)/(far-near)):row(f,(far+near)/(far-near),-2*near*far/(far-near)),ortho?[0,0,0,1]:row(f,1)];
 return {eye,tar,r,u,f,x,y,ortho,m:new Float32Array([0,1,2,3].flatMap(j=>out.map(t=>t[j])))};
}
function screen(p,cam=lastCamera){
 const q=sub(p,cam.eye),w=cam.ortho?1:dot(q,cam.f);
 return [(1+dot(cam.r,q)*cam.x/w)*cv.clientWidth/2,(1-dot(cam.u,q)*cam.y/w)*cv.clientHeight/2,w];
}
const sunDir=unit([.50,-.69,.94]),lightVP=camera(add([0,0,1.5],mul(sunDir,24)),[0,0,1.5],1,0,1,50,25);
let engine,book,option,state,lastCamera,geo,loading=true,lightDirty=true,frame=0;
let shade='color',cut=false,night=false,hold=false,spin=false,selected=[],showNote=false,showPin=true,viewKey='main',selectionPoint=null;
let pose={target:[0,0,2],r:20,yaw:.54,pitch:.32,fov:44,ortho:0},pointer=null,editing=false;
function geometry(data,obj){
 if(obj.k==='mesh')return [obj.v,obj.f,null];
 if(obj.k==='native'){
   const n=data.native[obj.a];
   if(!n.points){n.points=[];n.faces=[];for(let i=0;i<n.v.length;i+=3)n.points.push(n.v.slice(i,i+3));for(let i=0;i<n.tri.length;i+=3)n.faces.push(n.tri.slice(i,i+3))}
   return [n.points,n.faces,n]
 }
 return data.shapes[obj.k]
}
function partsBuffer(data,items){
 const keys=Object.keys(data.native),n=items.reduce((s,o)=>s+geometry(data,o)[1].length,0);
 const buf=new Float32Array(n*48);let offset=0;
 for(let i=0;i<items.length;i++){
  const o=items[i], [vs,faces,native]=geometry(data,o),m=o.m, xyz=vs.map(p=>instance(m,p));
  const delta=o.dm?vs.map(p=>instance(o.dm,p)[0]):null;
  const c=parseInt(o.c,16),r=(c>>16)/255,g=((c>>8)&255)/255,b=(c&255)/255;
  const tex=native?keys.indexOf(String(o.a))+1:0;
  const gId=o.hidden?6:o.water?(o.flatWater?5:2):o.g==='roof'?1:o.g==='light'?3:o.g==='floor'||o.g==='walk'?4:0;
  const emiss=o.emission||([20002641,20002525,20001093].includes(o.a)?.17:0);
  o.begin=offset/16;
  for(let j=0;j<faces.length;j++){
   const face=faces[j],a=xyz[face[0]],p=xyz[face[1]],q=xyz[face[2]];
   const normal=unit(cross(sub(p,a),sub(q,a)));
   for(let h=0;h<3;h++){
    const t=face[h],pt=xyz[t];let nm=normal;
    if(native&&native.n){
     let v=native.n,tt=t*3,xx=v[tt],yy=v[tt+1],zz=v[tt+2];
     nm=unit([m[0]*xx+m[1]*yy+m[2]*zz,m[4]*xx+m[5]*yy+m[6]*zz,m[8]*xx+m[9]*yy+m[10]*zz])
    }else if(o.k==='ball'||(o.k==='cyl'&&Math.abs(vs[face[0]][2]-vs[face[1]][2])+Math.abs(vs[face[0]][2]-vs[face[2]][2])>.1)){
     let [xx,yy,zz]=vs[t];if(o.k==='cyl')zz=0;
     xx/=m[0]**2+m[4]**2+m[8]**2; yy/=m[1]**2+m[5]**2+m[9]**2;zz/=m[2]**2+m[6]**2+m[10]**2;
     nm=unit([m[0]*xx+m[1]*yy+m[2]*zz,m[4]*xx+m[5]*yy+m[6]*zz,m[8]*xx+m[9]*yy+m[10]*zz])
    }
    buf[offset++]=pt[0];buf[offset++]=pt[1];buf[offset++]=pt[2];
    buf[offset++]=nm[0];buf[offset++]=nm[1];buf[offset++]=nm[2];
    buf[offset++]=r;buf[offset++]=g;buf[offset++]=b;buf[offset++]=tex;
    buf[offset++]=native?native.uv[2*t]:0;buf[offset++]=native?native.uv[2*t+1]:0;
    buf[offset++]=i+1;buf[offset++]=gId;buf[offset++]=emiss;buf[offset++]=delta?delta[t]:0;
   }
  }
  o.end=offset/16
 }
 return buf
}
const VS='#version 300 es\n'+
'layout(location=0) in vec3 pt;layout(location=1) in vec3 norm;layout(location=2) in vec4 col;layout(location=3) in vec2 uv;layout(location=4) in vec4 meta;\n'+
'uniform mat4 vp;uniform vec2 edit;out vec3 P,N;out vec4 C;out vec2 T;flat out vec3 data;\n'+
'void main(){P=pt+vec3(edit.x*meta.w,0,0);N=norm;C=col;T=uv;data=meta.xyz;gl_Position=(meta.y==6.||(edit.y>.5&&meta.y==1.))?vec4(4,4,4,1):vp*vec4(P,1);}';
const FS='#version 300 es\n'+String.raw`
precision highp float;
precision highp sampler2DArray;
precision highp sampler2DShadow;
in vec3 P,N;
in vec4 C;
in vec2 T;
flat in vec3 data;
uniform vec3 eye, sun, lamps[5];
uniform sampler2DArray catalog;
uniform sampler2DShadow shadowTex;
uniform mat4 light;
uniform int pass;
uniform vec3 opts;
uniform ivec4 picks[4];
uniform float pixel;
out vec4 Frag;
float hash(vec2 p){vec3 a=fract(vec3(p.xyx)*vec3(.1031,.1030,.0973));a+=dot(a,a.yzx+33.33);return fract((a.x+a.y)*a.z);}
float noise(vec2 p){vec2 i=floor(p),u=fract(p);u=u*u*(3.-2.*u);return mix(mix(hash(i),hash(i+vec2(1,0)),u.x),mix(hash(i+vec2(0,1)),hash(i+1.),u.x),u.y);}
float shadow(vec3 p,float nd){
 vec3 q=(light*vec4(p,1.)).xyz*.5+.5;
 if(max(abs(q.x-.5),abs(q.y-.5))>.499)return 1.;
 float bias=.00052+.00086*(1.-abs(nd));
 float s=0.;
 for(int x=-1;x<=1;x++)for(int y=-1;y<=1;y++)
  s+=texture(shadowTex,vec3(q.xy+vec2(x,y)*pixel*.99,q.z-bias));
 return s/9.;
}
void main(){
 vec4 base=C.w>.5?texture(catalog,vec3(T,C.w-1.)):vec4(C.xyz,1.);
 if(base.a<.368)discard;
 if(pass==1){Frag=vec4(1.);return;}
 int id=int(data.x+.5);
 if(pass==2){Frag=vec4(float(id&255)/255.,float((id>>8)&255)/255.,float(id>>16)/255.,1.);return;}
 vec3 n=normalize(N);
 vec3 v=normalize(eye-P);
 if(dot(v,n)<0.)n=-n;
 float nd=dot(sun,n);
 float occ=shadow(P,n.z*.84+nd*.16);
 float day=1.-opts.y;
 float up=.5+.5*n.z;
 vec3 tint=base.xyz;
 float wave=0.;
 if(data.y==2.){
   vec2 uv=P.xy;
   float m=noise(uv*vec2(1.9,9.)+noise(uv*1.2)*1.77);
   float a=noise(uv*.42);
   float rip=noise(uv*vec2(1.12,11.)+vec2(6.26,a*2.));
   float sheen=smoothstep(.749,.834,m)*smoothstep(.38,.66,a);
   float shore=smoothstep(.1,3.1,length((P.xy-vec2(-.8,1.))*vec2(.8,1.))-4.98);
   tint=mix(vec3(.133,.49,.518),vec3(.421,.733,.727),shore*.64+a*.29);
   tint+=.027+(m-.5)*.079+smoothstep(.68,.825,rip)*.081;
   wave=.295*sheen+.07*pow(1.-v.z,4.);
   tint=mix(tint,vec3(.736,.858,.854),.45*pow(1.-clamp(v.z,0.,1.),3.));
 }else if(C.w<.5){
   float grain=noise(vec2(P.x+P.y*.92,P.z)*vec2(12.,41.));
   tint*=1.+.025*(grain-.5);
 }
 if(opts.x>.5)tint=data.y==2.?vec3(.575,.666,.661):vec3(.816,.807,.758);
 float wrapped=clamp(nd*.72+.25,0.,1.);
 vec3 amb=mix(vec3(.566,.516,.514),vec3(.705,.791,.88),up);
 vec3 dayCol=tint*(amb+vec3(.47,.383,.264)*wrapped*(.08+.92*occ));
 dayCol+=vec3(.014,.025,.035)*(1.-occ);
 float edge=pow(1.-max(0.,dot(n,v)),3.);
 dayCol+=.044*edge*vec3(.99,.953,.899)*occ;
 float glow=0.;
 for(int i=0;i<5;i++){vec3 d=lamps[i]-P;glow+=(i==4?1.9:1.)*max(.17,dot(n,normalize(d)))/(1.+1.89*dot(d,d));}
 vec3 evening=tint*(vec3(.22,.31,.514)*(.87+up*.32)+vec3(.18,.165,.20)*occ*wrapped);
 evening+=(tint+.237)*vec3(1.68,.827,.277)*glow;
 vec3 c=mix(evening,dayCol,day);
 c+=vec3(1.,.724,.303)*data.z*(.32+1.84*opts.y);
 c+=wave*vec3(.84,.954,1.)*(.34+.66*occ)*(.28+.72*day);
 c+=vec3(1.,.681,.306)*glow*(.027+.131*opts.y);
 float fog=clamp((distance(P,eye)-21.)*.0085,0.,.35);if(data.y==2.)fog=max(fog,.88*smoothstep(10.,15.8,max(abs(P.x-1.2),abs(P.y-.8))));
 c=mix(c,mix(vec3(.196,.29,.462),vec3(.88,.93,.89),day),fog);
 if(opts.z>.5)c=vec3(dot(c,vec3(.2126,.7152,.0722)));
 for(int i=0;i<4;i++)if(any(equal(picks[i],ivec4(id)))){c=mix(c,vec3(1.,.599,.136),.43+.5*edge);break;}
 Frag=vec4(clamp(c,0.,1.),1.);
}`;
async function initGL(){
 const gl=cv.getContext('webgl2',{alpha:true,antialias:true,preserveDrawingBuffer:true,powerPreference:'low-power'});
 if(!gl)throw Error('此处没有 WebGL 2。请用本机 Edge 打开这份网页。')
 function compile(k,s){const h=gl.createShader(k);gl.shaderSource(h,s);gl.compileShader(h);if(!gl.getShaderParameter(h,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(h));return h}
 const prog=gl.createProgram();
 for(const [k,s] of [[gl.VERTEX_SHADER,VS],[gl.FRAGMENT_SHADER,FS]])gl.attachShader(prog,compile(k,s));
 gl.linkProgram(prog);if(!gl.getProgramParameter(prog,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(prog));gl.useProgram(prog);
 const u={};for(const name of ['vp','light','catalog','shadowTex','eye','lamps','sun','edit','pass','opts','pixel','picks'])u[name]=gl.getUniformLocation(prog,name);
 const buf=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,buf);
 for(const [j,q,s] of [[0,3,0],[1,3,3],[2,4,6],[3,2,10],[4,4,12]]){gl.enableVertexAttribArray(j);gl.vertexAttribPointer(j,q,gl.FLOAT,false,64,s*4)}
 gl.enable(gl.DEPTH_TEST);gl.disable(gl.DITHER);
 const atlas=gl.createTexture();gl.activeTexture(gl.TEXTURE0);gl.bindTexture(gl.TEXTURE_2D_ARRAY,atlas);
 gl.uniform1i(u.catalog,0);gl.uniform1i(u.shadowTex,1);
 let layers=Object.values(book.native),sz=512;
 gl.texImage3D(gl.TEXTURE_2D_ARRAY,0,gl.RGBA,sz,sz,Math.max(1,layers.length),0,gl.RGBA,gl.UNSIGNED_BYTE,null);
 const canvas=document.createElement('canvas');canvas.width=canvas.height=sz;
 const ctx=canvas.getContext('2d');
 for(let i=0;i<layers.length;i++){
  let img=new Image();img.src=layers[i].texture;await img.decode();
  ctx.clearRect(0,0,sz,sz);ctx.drawImage(img,0,0,sz,sz);
  gl.texSubImage3D(gl.TEXTURE_2D_ARRAY,0,0,0,i,sz,sz,1,gl.RGBA,gl.UNSIGNED_BYTE,canvas)
 }
 for(const k of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T])gl.texParameteri(gl.TEXTURE_2D_ARRAY,k,gl.CLAMP_TO_EDGE)
 gl.generateMipmap(gl.TEXTURE_2D_ARRAY);gl.texParameteri(gl.TEXTURE_2D_ARRAY,gl.TEXTURE_MIN_FILTER,gl.LINEAR_MIPMAP_LINEAR)
 const size=2048,sm=gl.createTexture(),fbo=gl.createFramebuffer();
 gl.activeTexture(gl.TEXTURE1);gl.bindTexture(gl.TEXTURE_2D,sm);
 gl.texImage2D(gl.TEXTURE_2D,0,gl.DEPTH_COMPONENT24,size,size,0,gl.DEPTH_COMPONENT,gl.UNSIGNED_INT,null);
 for(const k of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T])gl.texParameteri(gl.TEXTURE_2D,k,gl.CLAMP_TO_EDGE)
 for(const k of [gl.TEXTURE_MIN_FILTER,gl.TEXTURE_MAG_FILTER])gl.texParameteri(gl.TEXTURE_2D,k,gl.LINEAR)
 gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_COMPARE_MODE,gl.COMPARE_REF_TO_TEXTURE);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_COMPARE_FUNC,gl.LEQUAL);
 gl.bindFramebuffer(gl.FRAMEBUFFER,fbo);gl.framebufferTexture2D(gl.FRAMEBUFFER,gl.DEPTH_ATTACHMENT,gl.TEXTURE_2D,sm,0);
 gl.drawBuffers([gl.NONE]);gl.readBuffer(gl.NONE);
 if(gl.checkFramebufferStatus(gl.FRAMEBUFFER)!==gl.FRAMEBUFFER_COMPLETE)throw Error('阴影缓冲不可用')
 gl.bindFramebuffer(gl.FRAMEBUFFER,null);gl.uniform1f(u.pixel,1/size);
 gl.uniform3fv(u.sun,sunDir);gl.uniformMatrix4fv(u.light,false,lightVP.m);
 return {gl,u,buf,sm,fbo,size}
}
function loadGeometry(){
 const {gl,buf,u}=engine;
 geo=partsBuffer(book,option.parts);gl.bindBuffer(gl.ARRAY_BUFFER,buf);gl.bufferData(gl.ARRAY_BUFFER,geo,gl.STATIC_DRAW);
 const ps=option.parts,xyz=o=>[o.m[3],o.m[7],o.m[11]];
 let lamps=ps.filter(o=>/^awn\.lamp\.|^shade\.\d+$/.test(o.i)).map(o=>add(xyz(o),[0,0,o.g==='fitting'?.178:0]));
 while(lamps.length<4)lamps.push([0,0,-40]);
 const pole=ps.find(o=>o.i==='street.light');
 gl.uniform3fv(u.lamps,[...lamps.slice(0,4),pole?add(xyz(pole),[.005,-1.143,2.483]):[0,0,-40]].flat());
 lightDirty=true
}
function makeCam(aspect=cv.width/cv.height){
 const {target,r,yaw,pitch,fov,ortho}=pose,cp=Math.cos(pitch),sp=Math.sin(pitch);
 const eye=add(target,mul([cp*Math.sin(yaw),-cp*Math.cos(yaw),sp],r));
 return camera(eye,target,aspect,fov,.024,150,ortho)
}
function logicalWidth(){return hold?option.p.door:state.width}
function render(picking=false){
 if(loading)return;
 if(book.mode==='compare')return drawBoth();
 const {gl,u,sm,fbo,size}=engine;
 const ratio=Math.min(2,Math.max(window.devicePixelRatio||1,1.35),Math.sqrt(2650000/(cv.clientWidth*cv.clientHeight)));
 const w=Math.max(1,Math.round(cv.clientWidth*ratio)),h=Math.max(1,Math.round(cv.clientHeight*ratio));
 if(cv.width!==w||cv.height!==h){cv.width=w;cv.height=h}
 const cam=lastCamera=makeCam();
 gl.uniform2f(u.edit,logicalWidth()-option.p.door,cut?1:0);
 gl.uniform3fv(u.eye,cam.eye);gl.uniform3f(u.opts,shade==='clay'?1:0,night?1:0,shade==='grey'?1:0);
 const arr=new Int32Array(16);if(!hold)selected.slice(0,16).forEach((x,j)=>arr[j]=x+1);gl.uniform4iv(u.picks,arr);
 if(lightDirty&&!picking){
  gl.activeTexture(gl.TEXTURE1);gl.bindTexture(gl.TEXTURE_2D,null);
  gl.bindFramebuffer(gl.FRAMEBUFFER,fbo);gl.viewport(0,0,size,size);gl.clear(gl.DEPTH_BUFFER_BIT);
  gl.uniform1i(u.pass,1);gl.uniformMatrix4fv(u.vp,false,lightVP.m);gl.drawArrays(gl.TRIANGLES,0,geo.length/16);
  gl.bindFramebuffer(gl.FRAMEBUFFER,null);gl.bindTexture(gl.TEXTURE_2D,sm);lightDirty=false
 }
 gl.viewport(0,0,w,h);gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
 gl.uniform1i(u.pass,picking?2:0);gl.uniformMatrix4fv(u.vp,false,cam.m);gl.drawArrays(gl.TRIANGLES,0,geo.length/16);
 if(!picking){
  const [x,y,z]=screen([logicalWidth()/2+.091,-.215,1.257],cam);
  pin.hidden=!showPin||hold||showNote||!!option.blocked?.length||!option.parts.some(o=>o.i==='gate.jamb.R'&&!o.hidden)||cam.eye[1]>-.48||pose.pitch>1.04||z<=0||x<24||x>cv.clientWidth-27||y<55||y>cv.clientHeight-28;
  pin.style.left=x+'px';pin.style.top=y+'px';
  pin.querySelector('em').hidden=x>cv.clientWidth-100||cv.clientWidth<450;
 }
}
function request(redrawLight=false){
 if(redrawLight)lightDirty=true;
 if(!frame)frame=requestAnimationFrame(t=>{frame=0;if(spin){pose.yaw+=.0047;request()}render()})
}
// 使用实际命中的三角面计算世界落点。先逐像素读编号，多重采样边缘另用同一网格复核。
function rayHits(x,y,cam=lastCamera,only=-1){
 const f=cam.f,offset=add(mul(cam.r,(x/cv.clientWidth*2-1)/cam.x),mul(cam.u,(1-y/cv.clientHeight*2)/cam.y));
 const E=cam.ortho?add(cam.eye,offset):cam.eye,D=cam.ortho?f:unit(add(f,offset));
 const diff=logicalWidth()-option.p.door;
 const ret=[];
 for(let j=0;j<option.parts.length;j++){
  if(only>=0&&only!==j)continue;
  let o=option.parts[j];if(o.hidden||(cut&&o.g==='roof'))continue;
  let best=Infinity,where,triangle,normal;
  for(let i=o.begin*16;i<o.end*16;i+=48){
   const pos=b=>[geo[b]+geo[b+15]*diff,geo[b+1],geo[b+2]];
   let a=pos(i),e=sub(pos(i+16),a),v=sub(pos(i+32),a),p=cross(D,v),det=dot(e,p);
   if(Math.abs(det)<1e-10)continue;
   let s=sub(E,a),u=dot(s,p)/det;if(u<-.00001||u>1.00001)continue;
   let q=cross(s,e),w=dot(D,q)/det;if(w<-.00001||u+w>1.00001)continue;
   const t=dot(v,q)/det;if(t<.024||t>=best)continue;
   best=t;where=add(E,mul(D,t));triangle=(i/16-o.begin)/3;normal=unit(cross(e,v))
  }
  if(where)ret.push({j,d:best,where,triangle,normal})
 }
 return ret.sort((a,b)=>a.d-b.d)
}
function hit(x,y){
 // 单像素非多采样 ID 缓冲，避开抗锯齿混色（空白处不选）。
 const {gl,u}=engine;
 if(!engine.sel){
  const f=gl.createFramebuffer(),t=gl.createRenderbuffer(),d=gl.createRenderbuffer();
  gl.bindFramebuffer(gl.FRAMEBUFFER,f);gl.bindRenderbuffer(gl.RENDERBUFFER,t);gl.renderbufferStorage(gl.RENDERBUFFER,gl.RGBA8,1,1);
  gl.framebufferRenderbuffer(gl.FRAMEBUFFER,gl.COLOR_ATTACHMENT0,gl.RENDERBUFFER,t);
  gl.bindRenderbuffer(gl.RENDERBUFFER,d);gl.renderbufferStorage(gl.RENDERBUFFER,gl.DEPTH_COMPONENT24,1,1);
  gl.framebufferRenderbuffer(gl.FRAMEBUFFER,gl.DEPTH_ATTACHMENT,gl.RENDERBUFFER,d);
  engine.sel=f
 }
 const c=lastCamera;gl.bindFramebuffer(gl.FRAMEBUFFER,engine.sel);
 const mx=new Float32Array(c.m);
 for(let i=0;i<16;i+=4){
  mx[i]=c.m[i]*cv.clientWidth-(2*x-cv.clientWidth)*c.m[i+3];
  mx[i+1]=c.m[i+1]*cv.clientHeight-(cv.clientHeight-2*y)*c.m[i+3]
 }
 gl.viewport(0,0,1,1);gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
 gl.uniformMatrix4fv(u.vp,false,mx);gl.uniform1i(u.pass,2);
 gl.drawArrays(gl.TRIANGLES,0,geo.length/16);const pix=new Uint8Array(4);gl.readPixels(0,0,1,1,gl.RGBA,gl.UNSIGNED_BYTE,pix);
 gl.bindFramebuffer(gl.FRAMEBUFFER,null);
 const n=pix[0]+pix[1]*256+pix[2]*65536-1;if(n<0||n>=option.parts.length)return null;
 return rayHits(x,y,c,n)[0]||null
}
