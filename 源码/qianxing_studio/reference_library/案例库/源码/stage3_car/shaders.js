const program=(vert,frag)=>{
 const p=gl.createProgram();
 for(const [kind,src] of [[gl.VERTEX_SHADER,vert],[gl.FRAGMENT_SHADER,frag]]){
 const sh=gl.createShader(kind);gl.shaderSource(sh,'#version 300 es\nprecision highp float;\n'+src);gl.compileShader(sh);
 if(!gl.getShaderParameter(sh,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(sh));gl.attachShader(p,sh)}
 gl.linkProgram(p);if(!gl.getProgramParameter(p,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(p));
 const u={};for(let i=0;i<gl.getProgramParameter(p,gl.ACTIVE_UNIFORMS);i++){const k=gl.getActiveUniform(p,i).name;u[k]=gl.getUniformLocation(p,k)}
 return {p,u}
};
const matrix=`
uniform mat3 eye;uniform vec2 scale;uniform float dist;uniform float skew;
vec4 project(vec3 p){vec3 v=eye*(p-vec3(0.,0.,.765));float w=1.-skew*v.z/dist;return vec4(v.xy*scale,-v.z*.15,w);}
`;
function init(){
 gl=cv.getContext('webgl2',{alpha:true,antialias:true,premultipliedAlpha:true,preserveDrawingBuffer:false});
 if(!gl) throw Error('浏览器没有启用 WebGL 2。可直接打开同目录的 Blender 试改入口。');
 prog=program(matrix+`
 layout(location=0) in vec3 pos;layout(location=1) in vec3 norm;layout(location=2) in vec3 delta;layout(location=3) in vec3 nextNorm;
 uniform float k;
 out vec3 P;out vec3 N;
 void main(){P=pos*.0001+delta*(k/90000.);N=mix(norm,nextNorm,k)/30000.;gl_Position=project(P);}`,`
 in vec3 P;in vec3 N;uniform vec3 camera;uniform vec3 base;uniform vec4 surf;uniform float selected;uniform vec3 pick;uniform float mode;
 out vec4 col;
 float gloss(vec3 v,vec3 l,float width){return smoothstep(1.-width,1.-width*.12,dot(v,normalize(l)));}
 void main(){
 if(mode>0.){col=vec4(pick,1.);return;}
 vec3 V=normalize(camera-(P-vec3(0.,0.,.765)));vec3 n=normalize(N);if(dot(n,V)<0.)n=-n;
 vec3 R=reflect(-V,n);
 float m=surf.x,r=surf.y,coat=surf.w,hemi=smoothstep(-.84,1.,n.z);
 float hl=pow(1.-max(dot(n,V),0.),4.6);
 float diffuse=.23+.39*hemi+.53*max(0.,dot(n,normalize(vec3(-.72,-.62,1.))))+.22*max(0.,dot(n,normalize(vec3(.65,.36,.45))));
 float ao=.53+.47*smoothstep(.02,.58,P.z);
 vec3 light=mix(vec3(.89,.935,.99),vec3(1.05,1.,.937),hemi);
 float top=smoothstep(.19,.70,R.z);
 vec3 env=mix(vec3(.078,.097,.11),vec3(.81,.863,.89),top);
 env+=vec3(.54,.51,.44)*(1.-smoothstep(-.88,-.21,R.z));
 float line1=1.-smoothstep(.027,.066+r*.1,abs(R.z-.29-.11*R.x));
 float line2=1.-smoothstep(.047,.07+r*.12,abs(R.z-.77+.08*R.y));
 float shine=gloss(R,vec3(-.43,-.53,1.),.092+r*.065)*1.65+gloss(R,vec3(.77,.44,.8),.13)*1.25;
 shine+=line1*(.42+.37*abs(R.y))+line2*.83;
 env+=shine*vec3(1.,.968,.897);
 float clear=(.015+.066*coat+.22*hl)*(1.-r*.72);
 vec3 c=base*light*diffuse*(1.-.50*m)+env*base*m*(.68+.12*hl)+env*clear;
 c+=surf.z*base*.67;
 if(mode<0.){c=vec3(.054,.114,.13)+env*(.33+hl*.5);col=vec4(pow(c/(1.+.5*c),vec3(.455)),.19+.13*hl);return;}
 c*=ao;
 c+=selected*vec3(.19,.073,.014);
 c=(c*(2.12*c+.095))/(c*(1.98*c+.566)+.155);
 col=vec4(pow(clamp(c,0.,1.),vec3(.455)),1.);}`);
 shadow=program(matrix+`
 out vec2 uv;
 void main(){uv=vec2((gl_VertexID&1)==0?-3.9:3.9,gl_VertexID<2?-2.7:2.7);gl_Position=project(vec3(uv,-.005));
 float softness=max(0.,.038-abs(eye[1].y));gl_Position.y-=uv.y*softness*scale.y;}
 `,`in vec2 uv;uniform vec3 axles;out vec4 col;
 void main(){vec2 d=abs(uv);float x=min(abs(uv.x-axles.x),abs(uv.x-axles.y));
 float start=.26*exp(-pow(d.x/2.15,4.)-pow(d.y/.94,4.));
 start+=.16*exp(-pow(d.x/1.78,6.)-pow(d.y/.71,6.));
 start+=.67*exp(-pow(x/.238,2.)-pow(abs(d.y-axles.z)/.157,2.));
 start+=.11*exp(-dot(uv/vec2(2.1,1.06),uv/vec2(2.1,1.06)));
 col=vec4(vec3(.061,.117,.12),min(.78,start));}`);
 gl.enable(gl.DEPTH_TEST);gl.depthFunc(gl.LEQUAL);gl.clearColor(0,0,0,0);
 gl.blendFuncSeparate(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA,gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
 buf=gl.createBuffer();
}
function common({p,u}){
 gl.useProgram(p);gl.uniformMatrix3fv(u.eye,false,cam.mat);gl.uniform2f(u.scale,cam.sx,cam.sy);
 gl.uniform1f(u.dist,cam.dist);gl.uniform1f(u.skew,ortho?0:1);
}
