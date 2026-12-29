# 2026-12-26 主对话从雪松舟型线与卷边浴缸接入。改用本项目构件、身份与双读结果。
"""舟作 · 截面排站与双层开口壳。米制，Z 向上，默认模型右端为艏。

参数字典可存 JSON。build(params) 返回项目 Kit 行，check(params, rows) 可查重建或回读几何。
下面 _slope_end 和 _curve 的节点斜率部分改自 SciPy v1.15.3 的
scipy/interpolate/_cubic.py，e29dcb65a2040f04819b426a04b60d44a8f69c04。
本地修改为实数通道、拒绝外推、掩码后才运算。授权与免责声明如下。
Copyright (c) 2001-2002 Enthought, Inc. 2003-2024, SciPy Developers.
All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions
are met:

1. Redistributions of source code must retain the above copyright
   notice, this list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above
   copyright notice, this list of conditions and the following
   disclaimer in the documentation and/or other materials provided
   with the distribution.

3. Neither the name of the copyright holder nor the names of its
   contributors may be used to endorse or promote products derived
   from this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
"AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR
A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT
OWNER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT
LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY
THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
(INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

"""
from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
from functools import lru_cache
import math
import re

import numpy as np
from . import Kit
from stage4.kit import geometry, rot, tx, world
from .wedge import tri

# 长宽深只管裸壳。附件、站位、可保留的局部颜色独立定义。
_BOAT = dict(form='canoe', name='wake', length=4.42788, beam=.71628, depth=.3175,
             waist=.455, stern_rise=.09652, bow_rise=.14478, tumble=.08156,
             skin=.011, spans=12, spacing='shape', seat=.435, paddle_offset=.116,
             yaw=0., shift=[0., 0., 0.], paint={'paddle.grip':'934E32'})
CASES = {
    'main': deepcopy(_BOAT),
    'edit': dict(deepcopy(_BOAT), beam=.881),
    'transfer': dict(form='bath', name='pool', length=1.79, beam=.808, depth=.48,
                     waist=.476, stern_rise=.152, bow_rise=.028, tumble=0.,
                     skin=.035, spans=12, spacing='shape', yaw=-26., shift=[.1,.2,0.],
                     floor_mode='span',paint={'spout.valve.L.bead':'B35541'}),
    'base': dict(deepcopy(_BOAT), spacing='equal'),
}
CASES['joint']=dict(deepcopy(CASES['transfer']),floor_mode='split')
TITLES = {'main':'青梢 · 雪松独木舟', 'edit':'宽舱 · 保留桨柄手色', 'transfer':'听泉 · 卷边浴缸', 'base':'同段等距 · 雪松独木舟', 'joint':'缸底中缝反例'}


def _slope_end(h0,h1,m0,m1):
    """SciPy PchipInterpolator._edge_case 的实向量改写。"""
    estimate = ((2*h0+h1)*m0-h0*m1)/(h0+h1)
    cut = (np.sign(m0)!=np.sign(m1)) & (np.abs(estimate)>3*np.abs(m0))
    return np.where(np.sign(estimate)!=np.sign(m0),0.,np.where(cut,3*m0,estimate))


def _curve(x, y, samples):
    """沿首轴保形插值。移植斜率部分，区间求值用独立的 Hermite 表达式。"""
    x,y,q=map(lambda a:np.asarray(a,dtype=float),(x,y,samples))
    if (x.ndim!=1 or len(x)<2 or y.ndim not in (1,2) or len(y)!=len(x)
            or not np.isfinite(x).all() or not np.isfinite(y).all() or not np.isfinite(q).all()
            or np.any(np.diff(x)<=0) or np.any((q<x[0])|(q>x[-1]))):
        raise ValueError('截面表需有序、无重复、有限且不得外推')
    one=y.ndim==1
    if one:y=y[:,None]
    h=np.diff(x)[:,None]
    m=np.diff(y,axis=0)/h
    slope=np.zeros_like(y)
    if len(x)==2:
        slope[:]=m[0]
    else:
        slope[0]=_slope_end(h[0],h[1],m[0],m[1])
        slope[-1]=_slope_end(h[-1],h[-2],m[-1],m[-2])
        left,right=m[:-1],m[1:]
        same=((left>0)&(right>0))|((left<0)&(right<0))
        w1,w2=2*h[1:]+h[:-1], h[1:]+2*h[:-1]
        wa=np.divide(w1,left,where=same,out=np.zeros_like(left))
        wb=np.divide(w2,right,where=same,out=np.zeros_like(right))
        np.divide(w1+w2,wa+wb,where=same,out=slope[1:-1])
    j=np.searchsorted(x,q,side='right').clip(1,len(x)-1)-1
    t=(q[...,None]-x[j][...,None])/h[j]
    f=(1-t)**2*((1+2*t)*y[j]+t*h[j]*slope[j])+t*t*((3-2*t)*y[j+1]-(1-t)*h[j]*slope[j+1])
    return f[...,0] if one else f


def _number(x):
    return type(x) in (int,float) and math.isfinite(x)


def _valid(p):
    if not isinstance(p,dict) or p.get('form') not in ('canoe','bath'):
        raise ValueError('form 须为 canoe 或 bath')
    canoe=p['form']=='canoe'
    ref=CASES['main' if canoe else 'transfer']
    if set(p)!=set(ref):
        raise ValueError('参数缺少或多出 '+', '.join(sorted(set(p)^set(ref))))
    def limit(k,lo,hi):
        if not _number(p[k]) or not lo<=p[k]<=hi:
            raise ValueError(f'{k} 请用 {lo:.5g} 至 {hi:.5g}')
    if not isinstance(p['name'],str) or not re.fullmatch(r'[a-zA-Z][a-zA-Z0-9_-]{0,15}',p['name']):
        raise ValueError('name 须为字母开头、最长 16 位的英文编号')
    if not canoe and p.get('floor_mode') not in ('span','split'):
        raise ValueError('平底拼法只能选 span 或 split')
    if p['spacing'] not in ('equal','shape'):
        raise ValueError('spacing 选 equal 或 shape')
    if type(p['spans'])!=int or not 8<=p['spans']<=32:
        raise ValueError('spans 须为 8 至 32 的整数')
    if not isinstance(p['shift'],list) or len(p['shift'])!=3 or any(not _number(v) or abs(v)>12 for v in p['shift']):
        raise ValueError('shift 须有三个 -12 至 12 米的数')
    limit('yaw',-360.,360.)
    limit('waist',.4,.56)
    limit('length',3.6 if canoe else 1.55,5.7 if canoe else 2.2)
    L=p['length']
    limit('beam',max(.59,.135*L) if canoe else .68,min(1.08,.24*L) if canoe else .99)
    B=p['beam']
    limit('depth',.26 if canoe else .41,min(.45,.61*B) if canoe else .6)
    D=p['depth']
    limit('skin',.0065 if canoe else .023,min(.019,.055*D) if canoe else .052)
    limit('tumble',0.,.108 if canoe else 0.)
    limit('stern_rise',0.,D*.46)
    limit('bow_rise',0.,D*.59 if canoe else D*.22)
    if canoe:
        limit('seat',.39,.535)
        limit('paddle_offset',-.27*B,.27*B)
    if not isinstance(p['paint'],dict) or any(not isinstance(k,str) or not isinstance(c,str)
              or not re.fullmatch('[0-9A-Fa-f]{6}',c) for k,c in p['paint'].items()):
        raise ValueError('paint 要稳定部件编号与六位 RGB 色值')


def _profiles(p,u,inner=False):
    """返回从龙骨到舷口的半剖面，维度为 站、剖面节点、xyz。另一侧用镜像。"""
    u=np.asarray(u,float).reshape(-1)
    L,B,D,H=p['length'],p['beam'],p['depth'],p['waist']
    t=p['skin'] if inner else 0.
    fore=u>H
    q=np.where(fore,(u-H)/(1-H),(H-u)/H)
    r=np.where(fore,p['bow_rise'],p['stern_rise'])
    if p['form']=='canoe':
        # 自定比例，依次是最大宽处、鼓腹、削瘦、木条收进艏艉的变化。
        # 两端独立计算坡度。避免直接套用相同端部延长量。
        w=_curve([0,.19,.40,.62,.82,1],[1,.969,.84,.594,.315,0],q)
        rise=r*np.where(fore,q**1.87,q**2.65)
        rocker=D*((.035*q**2+.105*q**5+.063*q**10)*np.where(fore,1.115,.77)
                  +np.where(fore,.14*q**2*(1-q*q)**3,0.))
        height=D+rise
        # 纵向退距在龙骨最明显，靠近舷口趋于零。仓口不能用平盖封闭。
        v=np.array([0.,.094,.300,.607,1.])
        z=rocker[:,None]+(height-rocker)[:,None]*v+t*(1-v)
        s=np.where(fore,1.,-1.)
        spread=np.where(fore,1-H,H)
        tangent=1.75*B*.5*(1-p['tumble'])/(L*spread)
        inset=t*np.hypot(1.,tangent)/tangent
        stem=D*np.where(fore,.300,.186)[:,None]*np.array([1.,.81,.37,.111,0.])
        x=L*(u[:,None]-.5)-s[:,None]*(stem*q[:,None]**4+(inset*q**1.8)[:,None])
        b=w*B*.5
        y=np.column_stack([np.zeros_like(q),
                           b*(.672-.275*q**3)-w*t*.42,
                           b*(.93-.174*q**3)-w*t*.88,
                           b*(1-p['tumble']*q**2)-w*t,
                           b*(1-p['tumble'])-w*t])
    else:
        # 浴缸不复用船头。弧形端墙向里收，底部有整块平底，背靠端独立抬高。
        # u 是等比例站号，端部用半椭圆，腹部展开成圆角长槽。
        # 将站号变成转角，避免端点的平方根尖导数把第一段拉得过长。
        q=np.sin(q*(np.pi*.5))
        u=H+q*np.where(fore,1-H,-H)
        w=np.sqrt(np.maximum(0.,1-q**3.15))
        sx=np.array([.71,.71,.805,.94,1.])
        sy=np.array([0.,.605,.81,.964,1.])
        v=np.array([0.,0.,.139,.602,1.])
        x=(L-2*t)*(u[:,None]-.5)*sx
        y=(B*.5-t)*w[:,None]*sy
        z=.158+t+(D+r[:,None]*q[:,None]**3.15-t)*v
    # 消除幂运算后端点不足一纳米的残留，左右共用端线和底线。
    y[(u==0)|(u==1)]=0
    return np.stack([x,y,z],axis=2)


def _flat(p,u):
    return np.concatenate([_profiles(p,u,False),_profiles(p,u,True)],axis=1)


@lru_cache(maxsize=64)
def _allocation(key):
    """对所有纵线一起做固定段数的最小最大弦差分配。截面不能各自排站。"""
    p=dict(key)
    if p['spacing']=='equal':
        return tuple(np.linspace(0,1,p['spans']+1))
    n=p['spans']
    # 容许各侧独立的段长。必经最宽处，保证它的尺寸不被端点连线削薄。
    a,b=48,48
    u=np.r_[np.linspace(0,p['waist'],a+1),np.linspace(p['waist'],1,b+1)[1:]]
    v=_flat(p,u)
    m=len(u)
    cost=np.full((m,m),np.inf)
    for i in range(m-1):
        stop=a if i<a else m-1
        j=np.arange(i+1,stop+1)
        us=u[j]-u[i]
        f=us[None,:]/us[:,None]
        delta=v[j]-v[i]
        errors=delta[None,:,:,:]-f[:,:,None,None]*delta[:,None,:,:]
        distance2=np.einsum('ijkl,ijkl->ijk',errors,errors)
        distance2[f>1]=0
        cost[i,j]=np.max(distance2,axis=(1,2))
    back=np.zeros((n+1,m),int)
    values=np.full(m,np.inf)
    values[0]=0.
    for k in range(1,n+1):
        next_values=np.maximum(values[:,None],cost)
        back[k]=np.argmin(next_values,axis=0)
        values=next_values[back[k],np.arange(m)]
    j=m-1
    chosen=[u[j]]
    for k in range(n,0,-1):
        j=back[k,j]
        chosen.append(u[j])
    return tuple(reversed(chosen))


def stations(p):
    keys=('form','spans','spacing','length','beam','depth','waist','stern_rise','bow_rise','tumble','skin')
    return np.asarray(_allocation(tuple((k,p[k]) for k in keys)))


def fit(p,n=2401):
    """在连续的剖面函数上独立密采，量各条纵线相同站号处的欧氏差。"""
    _valid(p)
    u=stations(p)
    dense=np.linspace(0.,1.,n)
    goal=_flat(p,dense)
    v=_flat(p,u)
    j=np.searchsorted(u,dense,'right').clip(1,len(u)-1)-1
    factor=((dense-u[j])/(u[j+1]-u[j]))[:,None,None]
    delta=np.linalg.norm(goal-(v[j]+factor*(v[j+1]-v[j])),axis=2)*1000
    i,k=np.unravel_index(delta.argmax(),delta.shape)
    return {'stations':np.round(u,7).tolist(),'profiles':n,'max_mm':round(float(delta[i,k]),5),
            'rms_mm':round(float(np.sqrt(np.mean(delta*delta))),5),'at':round(float(dense[i]),6),'line':int(k)}


class _Tape:
    """同色面共用顶点，材料交界两侧保持完全相同的顶点坐标。"""
    def __init__(self):
        self.index={}
        self.v=[]
        self.f=[]

    def put(self,p):
        p=tuple(round(float(t),8) for t in p)
        if p not in self.index:
            self.index[p]=len(self.v)
            self.v.append(p)
        return self.index[p]

    def panel(self,*quad,reverse=False,guide=None):
        ids=list(dict.fromkeys(self.put(p) for p in quad))
        if len(ids)<3:return
        def push(face):
            self.f.append(list(reversed(face)) if reverse else face)
        if len(ids)==3:
            push(ids)
            return
        a,b,c,d=ids
        # 同一格内外皮只准选同一条对角线。否则两片非平面四边形会在中段互相挤压。
        vv=np.array(guide) if guide is not None else np.array([self.v[x] for x in ids])
        # 避开平底收尖处的共线三角。采用两片中较小一片面积更大的对角线。
        lengths=np.linalg.norm(np.cross(np.roll(vv,-1,axis=0)-vv,np.roll(vv,-2,axis=0)-vv),axis=1)
        # 三点都在龙骨面时，另一舷会镜像出同一个面。强制从偏离中线的角引出对角线。
        center=np.abs(vv[:,1])<1.e-10
        lengths[center & np.roll(center,-1) & np.roll(center,-2)]=0.
        if min(lengths[[0,2]])>=min(lengths[[1,3]]):
            push([a,b,c])
            push([a,c,d])
        else:
            push([a,b,d])
            push([b,c,d])


def _shell(kit,p,outer,inner):
    canoe=p['form']=='canoe'
    color=({'bottom':'184A53','flank':'24656A','rise':'317F7C','rim':'D9A469',
            'liner':'B87646','floor':'D3995D'} if canoe else
           {'bottom':'164E57','flank':'237278','rise':'388D8A','rim':'F5EACD',
            'liner':'F8EEDB','floor':'F7EBD5'})
    strips=defaultdict(_Tape)
    # 缸底中央确为同一平面。跨过中线拼一整条，避免沿纵缝切分，把接触点留在板内。
    full=not canoe and p['floor_mode']=='span'
    if full:
        flip=np.array([1.,-1.,1.])
        for inward,frame in enumerate((outer,inner)):
            strip=strips['floor' if inward else 'bottom']
            for i,(a,b) in enumerate(zip(frame,frame[1:])):
                aa,bb=outer[i,1],outer[i+1,1]
                strip.panel(a[1]*flip,b[1]*flip,b[1],a[1],reverse=not inward,guide=(aa*flip,bb*flip,bb,aa))
    for side in (-1,1):
        mirror=[1.,side,1.]
        for inward,frame in enumerate((outer,inner)):
            sheet=frame*mirror
            for j in range(1 if full else 0,4):
                band=('floor' if j<2 else 'liner') if inward else ('bottom','bottom','flank','rise')[j]
                strip=strips[band]
                for i,(a,b) in enumerate(zip(sheet,sheet[1:])):
                    # +X 方向 × 外伸(+Y) 朝上。底外皮需朝下。
                    guide=(outer[i,j],outer[i+1,j],outer[i+1,j+1],outer[i,j+1])
                    strip.panel(a[j],b[j],b[j+1],a[j+1],reverse=(side>0)^bool(inward),guide=guide)
        for i in range(len(outer)-1):
            strips['rim'].panel(inner[i,-1]*mirror,inner[i+1,-1]*mirror,
                                outer[i+1,-1]*mirror,outer[i,-1]*mirror,reverse=side<0)
    for band,label in [('bottom','底板'),('flank','下舷' if canoe else '缸腹'),
                       ('rise','上舷' if canoe else '缸肩'),('liner','内壁'),('floor','舱底' if canoe else '缸底'),
                       ('rim','口沿封边')]:
        s=strips[band]
        kit.focus('shell','vessel',label,False)
        kit.mesh('skin.'+band,(0.,0.,0.),(s.v,s.f),color[band])


def _at(path,x):
    """在网格实际的折边上插值。这里若再用理想曲线，附属件会浮在弦上。"""
    if not path[0,0]<=x<=path[-1,0] or not np.all(np.diff(path[:,0])>0):
        raise ValueError('挂点在舷口纵向范围之外或剖面发生折返')
    return np.array([x,np.interp(x,path[:,0],path[:,1]),np.interp(x,path[:,0],path[:,2])])


def _tube(k,key,pts,width,c,closed=False,joints=False,extra=0.):
    pts=np.asarray(pts)
    if closed:pts=np.vstack([pts,pts[0]])
    for j,(a,b) in enumerate(zip(pts,pts[1:])):
        d=(b-a)/np.linalg.norm(b-a)
        k.beam(f'{key}.{j:02}',a-extra*d,b+extra*d,width,c,circle=True)
        if joints and (j or closed):
            k.ball(f'{key}.cap.{j:02}',a,[width]*3,c)


def _canoe(k,p,O,I):
    L,B,D=p['length'],p['beam'],p['depth']
    rail=(O[:,-1]+I[:,-1])*.5
    rail[:,2]+=.004
    # 一条深色护舷、一道暖色压线，主色面积留给弧壳。
    k.focus('rail','vessel','胡桃木护舷',False)
    for sign,name in ((-1,'R'),(1,'L')):
        edge=rail*[1,sign,1]
        _tube(k,'wale.'+name,edge,.0295,'593525',extra=.0018)
    for name,x,sign in [('stern',rail[0,0],1),('bow',rail[-1,0],-1)]:
        k.focus('deck','vessel','艉封板' if sign==1 else '艏封板',False)
        end=x+sign*L*.071
        # 两色封板共用一道中缝。三块带厚度的板片分别沿最长边作高。
        # 直接使用有厚度的实件，避免把背面和侧面再切成多层薄片。
        chain=[_at(rail,xx) for xx in (x,x+sign*L*.038,end)]
        a,b,c=chain
        rev=np.array([1.,-1.,1.])
        tri(k,name+'.nose',a,b,b*rev,.014,'7E412C')
        tri(k,name+'.cover.L',b,c,c*rev,.014,'AA6339')
        tri(k,name+'.cover.R',b,c*rev,b*rev,.014,'AA6339')
        e=chain[-1]
        k.beam(name+'.cleat',e*[1,-1,1],e,.021,'663824',h=.028)
        cap=_at(rail,x+sign*L*.038)
        k.cyl(name+'.bronze',(cap[0],0,cap[2]+.009),(.046,.046,.012),'E0B576')
        k.cyl(name+'.pin',(cap[0],0,cap[2]+.018),(.021,.021,.009),'71402A')
        k.ball(name+'.tip',(x,0,chain[0][2]),(.043,.039,.038),'CB9151')
    k.focus('braces','vessel','横撑与铜帽',False)
    braces=[]
    for j,a in enumerate((.285,.622)):
        x=(a-.5)*L
        pos=_at(rail,x)
        z=pos[2]+.003
        y=pos[1]
        braces.append((x,z+.014))
        k.box('thwart.'+str(j),(x,0,z),(.048,2*y,.028),'8A4D2F')
        for side,sgn in [('L',1),('R',-1)]:
            k.cyl(f'thwart.{j}.{side}.stud',(x,sgn*(y-.018),z+.016),(.019,.019,.009),'EDBF82')
    # 座面跨在两条吊梁上，四根铜吊杆从护舷下端垂直落到梁内。
    k.focus('seat','bench','吊座',False)
    seat=(p['seat']-.5)*L
    z=D-.088
    extent=.143
    margins=[]
    for j,x in enumerate((seat-extent,seat+extent)):
        a=_at(rail,x)
        w=a[1]
        margins.append(w)
        k.box(f'seat.bar.{j}',(x,0,z),(.037,2*w-.004,.034),'673C2A')
        for s,h in ((1,'L'),(-1,'R')):
            y=(w-.010)*s
            k.beam(f'seat.pin.{j}.{h}',(x,y,z),(x,y,a[2]+.016),.014,'BB8749',circle=True)
            k.cyl(f'seat.head.{j}.{h}',(x,y,a[2]+.017),(.022,.022,.01),'F1C377')
    half=min(margins)-.050
    for j in range(9):
        y=(j-4)*half/4.5
        k.box(f'seat.slat.{j}',(seat,y,z+.025),(2*extent+.018,half/4.5-.006,.016),
              ('CD8B47','E4AF68','D99C54')[j%3])
    for s,h in ((1,'L'),(-1,'R')):
        k.box('seat.edge.'+h,(seat,s*(half+.007),z+.026),(2*extent+.026,.014,.018),'A36037')
    # 桨靠在两根横撑的真实上沿，桨柄手色只随稳定编号走。
    k.focus('paddle','oar','平放木桨',False)
    (x0,z0),(x1,z1)=braces
    angle=math.atan2(z1-z0,x1-x0)
    d=np.array([math.cos(angle),0,math.sin(angle)])
    normal=np.array([-d[2],0,d[0]])
    o=np.array([x0,p['paddle_offset'],z0])+.014*normal
    span=math.hypot(x1-x0,z1-z0)
    k.beam('paddle.shaft',o-.104*d,o+(span+.121)*d,.028,'CF995D',circle=True)
    grip=o-.104*d
    k.beam('paddle.grip',grip-[0,.061,0],grip+[0,.061,0],.036,'8B4D2E',circle=True)
    k.beam('paddle.gripBand',grip+.025*d,grip+.061*d,.031,'E0B873',circle=True)
    k.beam('paddle.cuff',o+(span+.043)*d,o+(span+.088)*d,.033,'A65736',circle=True)
    center=o+d*(span+.267)
    blade_len=min(.457,L*.112)
    k.ball('paddle.blade',center,(blade_len,.138,.021),'D7974B',r=(0,-angle,0))
    k.ball('paddle.ridge',center-.057*d+.007*normal,
           (blade_len*.77,.028,.015),'AD6037',r=(0,-angle,0))
    # 金色镶条压在上舷与下舷的共用棱缝。端点收回铜扣，避免越过尖艏。
    k.focus('inlay','vessel','黄铜嵌线',False)
    for sign,name in ((-1,'R'),(1,'L')):
        path=O[:,3]*[1,sign,1]
        path[0]=path[0]*.52+path[1]*.48
        path[-1]=path[-1]*.52+path[-2]*.48
        _tube(k,'inlay.'+name,path,.0118,'E4B86D',extra=.0008)
        for j,q in enumerate([path[0],path[-1]]):
            k.ball(f'inlay.{name}.cap.{j}',q,(.029,.016,.023),'D59D55')


def _bath(k,p,O,I):
    L,B,D=p['length'],p['beam'],p['depth']
    k.focus('rim','vessel','瓷质卷边',False)
    rail=(O[:,-1]+I[:,-1])*.5
    rail[:,2]+=.006
    loop=np.vstack([rail,rail[-2:0:-1]*[1,-1,1]])
    _tube(k,'roll',loop,p['skin']*1.38,'FFF0D4',closed=True,joints=True)
    k.focus('feet','legs','落地铜脚',False)
    for j,sgn in enumerate((-1,1)):
        for s,h in ((1,'L'),(-1,'R')):
            x,y=.185*L*sgn,.155*B*s
            foot=np.array([x+.031*sgn,y+.027*s,.045])
            key=f'foot.{j}.{h}'
            k.cyl(key+'.pad',(foot[0],foot[1],.012),(.102,.102,.024),'76452B')
            k.ball(key+'.bulb',foot,(.094,.094,.082),'C69251')
            k.beam(key+'.slope',foot,(x,y,.142),.068,'AA6E38',circle=True)
            k.cyl(key+'.neck',(x,y,.141),(.105,.105,.034),'DFB374')
    k.focus('tap','plumbing','落地龙头',False)
    x,y=.204*L,B*.5+.105
    h=max(O[:,-1,2])+.112
    R=.149
    k.cyl('spout.base',(x,y,.015),(.148,.148,.030),'87532B')
    k.cyl('spout.baseGold',(x,y,.039),(.098,.098,.022),'E4B666')
    k.cyl('spout.stem',(x,y,(h+.05)*.5),(.045,.045,h-.05),'B88243')
    arc=np.linspace(0,np.pi,11)
    points=[[x,y+R*(math.cos(t)-1),h+R*math.sin(t)] for t in arc]
    _tube(k,'spout.goose',points,.043,'D6A65B',joints=True)
    k.cyl('spout.tip',(x,y-2*R,h-.032),(.059,.059,.064),'E3BC75')
    k.cyl('spout.outlet',(x,y-2*R,h-.065),(.039,.039,.005),'3A302B')
    k.cyl('spout.collar',(x,y,h-.125),(.075,.075,.091),'E0AF64')
    for sign,label,col in [(-1,'L','AD5542'),(1,'R','3A8898')]:
        key='spout.valve.'+label
        k.beam(key+'.axle',(x,y,h-.125),(x+.113*sign,y,h-.125),.028,'BC8146',circle=True)
        xc=x+.103*sign
        k.beam(key+'.handle',(xc,y,h-.157),(xc,y,h-.059),.021,'E7BD78',circle=True)
        k.ball(key+'.bead',(xc,y,h-.059),(.032,.032,.032),col)
    k.focus('drain','plumbing','底排水盖',False)
    z=I[0,0,2]
    k.cyl('drain.ring',(x,0,z+.0025),(.085,.085,.005),'D7AD67')
    k.cyl('drain.plate',(x,0,z+.006),(.064,.064,.003),'6D503B')
    for j in range(6):
        t=j*math.pi/3
        k.cyl(f'drain.slot.{j}',(x+.023*math.cos(t),.023*math.sin(t),z+.008),
              (.009,.009,.002),'201C1A')


def _transform(p):
    M=np.eye(4)
    M[:3,:3]=rot(0.,0.,math.radians(p['yaw']))
    M[:3,3]=p['shift']
    return M


def build(params):
    """独立构造。参数参看 CASES，用 deepcopy 保留各稿的局部覆盖。"""
    p=deepcopy(params)
    _valid(p)
    u=stations(p)
    O,I=_profiles(p,u),_profiles(p,u,True)
    if np.any(np.diff(O[:,:,0],axis=0)<=0) or np.any(np.diff(I[:,:,0],axis=0)<=0):
        raise ValueError('型线折返，请增大长度或减小深度与板厚')
    k=Kit(p['name'])
    _shell(k,p,O,I)
    if p['form']=='canoe':_canoe(k,p,O,I)
    else:_bath(k,p,O,I)
    if set(p['paint'])-set(k.parts):
        raise ValueError('找不到要保护的部件 '+', '.join(sorted(set(p['paint'])-set(k.parts))))
    M=_transform(p)
    rows=k.rows()
    for r in rows:
        key=r['i']
        if key in p['paint']:
            r['c']=p['paint'][key].upper()
            r['lock']=True
        r['i']=p['name']+'.'+key
        r['m']=(M@world(r)).ravel().tolist()
        if 'native_prism' in r:r['native_prism']=r['m'][:]
    return rows


# ---- 回读几何核验。只度量传入行，绝不从缺失的原件补面。----
def _need(pass_,why):
    if not pass_:raise ValueError(why)


def _rays(faces,origin,direction):
    """返回每条射线第一次正距离命中的米数和面序号。平行面不命中。"""
    a,b,c=faces.transpose((1,0,2))
    edge1,edge2=b-a,c-a
    result=[]
    for start in range(0,len(origin),20):
        o,d=np.asarray(origin[start:start+20])[:,None,:],np.asarray(direction[start:start+20])[:,None,:]
        cross=np.cross(d,edge2)
        det=np.einsum('ij,kij->ki',edge1,cross)
        inverse=np.divide(1.,det,where=np.abs(det)>1.e-13,out=np.zeros_like(det))
        rel=o-a
        u=np.einsum('lij,lij->li',rel,cross)*inverse
        q=np.cross(rel,edge1)
        v=np.einsum('lij,lkj->li',q,d)*inverse
        t=np.einsum('lij,ij->li',q,edge2)*inverse
        ok=(u>=-1e-8)&(v>=-1e-8)&(u+v<=1+1e-8)&(t>1e-7)
        t[~ok]=np.inf
        result.extend(zip(t.min(axis=1).tolist(),t.argmin(axis=1).tolist()))
    return result


def _topology(faces,tol):
    """按实物坐标做容差焊接。核反向成对、单连通与非邻接的刺穿。"""
    vertices=[]
    ids=[]
    for p in faces.reshape(-1,3):
        # 候选仅数百面。兼顾线性成本和四舍五入边界，按 hash 桶配合邻格搜索。
        ids.append(tuple(p))
    bins=defaultdict(list)
    remap={}
    for p in dict.fromkeys(ids):
        c=tuple(np.floor(np.array(p)/tol).astype(int))
        nearby=[]
        for i in (-1,0,1):
            for j in (-1,0,1):
                for k in (-1,0,1):
                    nearby.extend(bins.get((c[0]+i,c[1]+j,c[2]+k),()))
        match=next((v for v in nearby if math.dist(vertices[v],p)<=tol),None)
        if match is None:
            match=len(vertices)
            vertices.append(p)
            bins[c].append(match)
        remap[p]=match
    t=np.array([remap[p] for p in ids],int).reshape(-1,3)
    counts=Counter()
    connected=defaultdict(set)
    for a,b,c in t:
        _need(len({a,b,c})==3,'剖面有零长度边')
        for i,j in ((a,b),(b,c),(c,a)):
            counts[i,j]+=1
            connected[i].add(j)
    bad=sum(1 for (i,j),n in counts.items() if n!=1 or counts[j,i]!=1)
    _need(not bad,f'壳体有 {bad} 条未闭合边、反面或叠面')
    done=set()
    todo=[0]
    while todo:
        j=todo.pop()
        if j not in done:
            done.add(j)
            todo.extend(connected[j]-done)
    _need(len(done)==len(vertices),'内外层不是一个连续壳体')
    edges=np.array([(i,j) for i,j in counts if i<j])
    chi=len(vertices)-len(edges)+len(t)
    _need(chi==2,'壳体存在多余的洞或分叉')
    vs=np.asarray(vertices)
    tris=vs[t]
    a,b,c=tris.transpose((1,0,2))
    cross=np.cross(b-a,c-a)
    area=np.linalg.norm(cross,axis=1)*.5
    _need(area.min()>1.e-11,'剖面有零面积面')
    vol=float(np.einsum('ij,ij->',cross,a)/6.)
    _need(vol>0,'内外法线颠倒')
    low,high=tris.min(axis=1)-tol,tris.max(axis=1)+tol
    # 每条边与不共端点的面作相交检查，平行共面情形另由边和位置约束守卫。
    for start in range(0,len(edges),64):
        ij=edges[start:start+64]
        ends=vs[ij]
        nearby=(ends.min(axis=1)[:,None,:]<=high)&(ends.max(axis=1)[:,None,:]>=low)
        ei,fi=np.where(nearby.all(axis=2))
        keep=~np.any(ij[ei,:,None]==t[fi,None,:],axis=(1,2))
        ei,fi=ei[keep],fi[keep]
        if not len(ei):continue
        p,q=ends[ei].transpose((1,0,2))
        d=q-p
        e1,e2=b[fi]-a[fi],c[fi]-a[fi]
        cp=np.cross(d,e2)
        det=np.einsum('ij,ij->i',e1,cp)
        rec=np.divide(1.,det,where=np.abs(det)>1.e-12,out=np.zeros_like(det))
        rel=p-a[fi]
        u=np.einsum('ij,ij->i',rel,cp)*rec
        cq=np.cross(rel,e1)
        v=np.einsum('ij,ij->i',cq,d)*rec
        prop=np.einsum('ij,ij->i',cq,e2)*rec
        hit=(u>=-1.e-7)&(v>=-1.e-7)&(u+v<=1+1.e-7)&(prop>1.e-7)&(prop<1-1.e-7)
        _need(not hit.any(),'壳体有非相邻边刺穿面')
    return dict(vertices=len(vertices),edges=len(edges),triangles=len(t),unpaired_edges=bad,
                euler_characteristic=chi,volume_m3=round(vol,8),min_area_mm2=round(float(area.min()*1e6),4),
                crossing_edges=0)


def _measure(keys,matrices,verts,faces,p,tol):
    """量实际开口与承托。透视投影不能替代接触测试。"""
    L,B,D=p['length'],p['beam'],p['depth']
    canoe=p['form']=='canoe'
    def center(k):return matrices[k][:3,3]
    def ends(k):return tx([[0,0,-.5],[0,0,.5]],matrices[k])
    def radius(k):return np.linalg.norm(matrices[k][:3,0])*.5
    def feet(k):return verts[k][:,2].min()
    def top(k):return verts[k][:,2].max()
    probes=[.16,.35,.74,.837] if canoe else [.28,.414,.54,.702]
    if canoe:
        probes[1]=.353 if p['seat']>.414 else .549
    y=(-.141 if p.get('paddle_offset',0.)>=0 else .141)*B if canoe else -.067*B
    origin=[[(u-.5)*L,y,2.] for u in probes]
    direction=[[0.,0.,-1.]]*len(origin)
    tri=np.vstack([faces[k] for k in keys])
    owner=np.repeat(keys,[len(faces[k]) for k in keys])
    hit=_rays(tri,origin,direction)
    _need(all(np.isfinite(d) and owner[j]=='skin.floor' for d,j in hit),'舱口探针被挡，或内底缺片')
    bottom=_rays(faces['skin.bottom'],origin,direction)
    _need(all(np.isfinite(d) and d-h[0]>tol for (d,j),h in zip(bottom,hit)),'外底缺片或内外层交叉')
    data={'clear_probes':len(probes),'base_hits_mm':[round(1000*(2-d),4) for d,_ in hit]}
    if canoe:
        segment=np.array([ends(f'wale.L.{j:02}') for j in range(p['spans'])])
        vectors=segment[:,1]-segment[:,0]
        stretch=.0018*vectors/np.linalg.norm(vectors,axis=1)[:,None]
        segment[:,0]+=stretch
        segment[:,1]-=stretch
        def railpoint(x):
            a,b=segment[:,:1,:],segment[:,1:,:]
            ok=(a[:,0,0]<=x+tol)&(b[:,0,0]>=x-tol)
            _need(np.any(ok),'横撑没有配套的舷条')
            aa,bb=segment[ok][0]
            return aa+(bb-aa)*((x-aa[0])/(bb[0]-aa[0]))
        max_edge=0.
        # 舷木中心偏上 4 毫米。中心线两头有少量伸长，裁回后应连在一起。
        rim=verts['skin.rim']
        # 很密的站位可能比端部板厚的水平投影更近，不能抓最近的两个点。
        def lip_edges(group):
            profile=verts[group]
            distances=np.linalg.norm(rim[:,None]-profile[None,:],axis=2)
            arc=rim[distances.min(axis=1)<=tol]
            arc=arc[arc[:,1]>=-tol]
            _need(len(arc)==p['spans']+1,'上沿与船壳某站没有共用边')
            return arc[arc[:,0].argsort()]
        pair_centers=.5*(lip_edges('skin.rise')+lip_edges('skin.liner'))
        for sign,side in ((1,'L'),(-1,'R')):
            prev=None
            for j in range(p['spans']):
                key=f'wale.{side}.{j:02}'
                a,b=ends(key)
                ext=(b-a)/np.linalg.norm(b-a)*.0018
                a,b=a+ext,b-ext
                if prev is not None:
                    max_edge=max(max_edge,math.dist(a,prev))
                prev=b
                # 每段与舷口共享边邻域，用中心到端点连线的距离核对实际咬合。
                q=a+[0.,0.,-.004]
                _need(math.dist(q,pair_centers[j]*[1,sign,1])<=tol,'护舷没有落在内外沿正中')
                _need(math.dist(b+[0.,0.,-.004],pair_centers[j+1]*[1,sign,1])<=tol,'护舷终点未接住船沿')
            _need(max_edge<=tol,'护舷中断')
        gap=[]
        for j in range(2):
            key=f'thwart.{j}'
            pos=center(key)
            edge=railpoint(pos[0])
            _need(abs(np.max(verts[key][:,1])-edge[1])<=tol and
                  abs(np.min(verts[key][:,1])+edge[1])<=tol and
                  abs(pos[2]-edge[2]-.003)<=tol,'横撑没有接到两边的护舷')
            shaft='paddle.shaft'
            a,b=ends(shaft)
            line=(b-a)/np.linalg.norm(b-a)
            z=(a+(pos[0]-a[0])*(b-a)/(b[0]-a[0]))[2]
            gap.append(abs(z-radius(shaft)/abs(line[0])-top(key)))
            bar=f'seat.bar.{j}'
            for s,h in ((1,'L'),(-1,'R')):
                x,y,z=center(bar)
                pin=f'seat.pin.{j}.{h}'
                q=railpoint(x)
                p0,p1=ends(pin)
                _need(math.dist(p0,[x,s*(q[1]-.010),z])<=tol and abs(p1[2]-q[2]-.016)<=tol,
                      '吊杆未连座梁与护舷')
                _need(abs(np.max(verts[bar][:,1])-q[1]+.002)<=tol,'座梁没有随船宽变化')
            for n in range(9):
                slat=f'seat.slat.{n}'
                _need(abs(feet(slat)-top(bar))<=tol and
                      verts[slat][:,0].min()<=center(bar)[0]<=verts[slat][:,0].max(),'座条悬空')
        _need(max(gap)<=tol,'木桨离开横撑')
        data.update(rail_joint_gap_mm=round(max_edge*1000,6),
                    paddle_support_error_mm=round(max(gap)*1000,6),seat_anchors=4,
                    seat_width_mm=round(float(np.ptp(verts['seat.bar.0'][:,1])*1000),3))
    else:
        loaded=[]
        for j in range(2):
            for h in ['L','R']:
                key=f'foot.{j}.{h}'
                _need(abs(feet(key+'.pad'))<=tol,'铜脚离地')
                xyz=center(key+'.neck')
                samples=[[xyz[0],xyz[1],0.]]+[[v[0],v[1],0.] for v in verts[key+'.neck'][:20]]
                hits=_rays(faces['skin.bottom'],samples,[[0.,0.,1.]]*len(samples))
                loaded.extend([abs(v-top(key+'.neck')) for v,i in hits])
        _need(max(loaded)<=tol,'缸脚没有贴住平底')
        out=center('spout.outlet')
        drop,_=_rays(np.vstack([faces['skin.floor'],faces['skin.liner']]),[out],[[0,0,-1]])[0]
        _need(np.isfinite(drop) and drop>.14 and abs(feet('spout.base'))<tol,'出水端在缸外或龙头悬空')
        drain=center('drain.ring')
        d,_=_rays(faces['skin.floor'],[[drain[0],drain[1],0.]],[[0,0,1]])[0]
        _need(abs(d-feet('drain.ring'))<=tol,'排水盖未贴缸底')
        data.update(feet=4,foot_samples=len(loaded),foot_max_abs_mm=round(max(loaded)*1000,5),
                    nozzle_drop_mm=round(drop*1000,3),drain_gap_mm=round(abs(d-feet('drain.ring'))*1000,5))
    return data


def check(params,rows):
    """对传入的真实构件测量。输入行可由 GIA 逐片重组，允许回读位置误差 0.02 mm。"""
    _valid(params)
    p=params
    tol=.000020
    prefix=p['name']+'.'
    inverse=np.linalg.inv(_transform(p))
    parts={}
    matrices,verts,faces={},{},{}
    for r in rows:
        name=r['i']
        _need(name.startswith(prefix),'模型编号不匹配')
        key=name[len(prefix):]
        _need(key not in parts,'重复构件 '+name)
        parts[key]=r
        matrices[key]=inverse@world(r)
        v,f=geometry(r)
        vertices=tx(v,matrices[key])
        _need(np.all(np.isfinite(vertices)),'顶点非有限 '+name)
        verts[key]=vertices
        faces[key]=vertices[np.array(f)]
    for key,c in p['paint'].items():
        _need(key in parts and parts[key]['c']==c.upper() and parts[key].get('lock'),'局部颜色或保护丢失')
    outer=np.vstack([faces['skin.'+s] for s in ('bottom','flank','rise')])
    inner=np.vstack([faces['skin.'+s] for s in ('liner','floor')])
    rim=faces['skin.rim']
    shell=np.vstack([outer,inner,rim])
    topo=_topology(shell,tol)
    # 从每个内壁三角形的重心沿材料方向射向外壁。窄尖端从外往里的射线可能越过对侧。
    n=np.cross(inner[:,1]-inner[:,0],inner[:,2]-inner[:,0])
    n/=np.linalg.norm(n,axis=1)[:,None]
    thick=np.array([d for d,j in _rays(outer,inner.mean(axis=1),-n)])
    _need(np.all(np.isfinite(thick)),'内底或内壁向外射线缺面')
    _need(thick.min()>=p['skin']*.45 and thick.max()<p['skin']*2.35,'板厚异常或内外壳相交')
    points=outer.reshape((-1,3))
    stern,bow=points[:,0].min(),points[:,0].max()
    minz=points[:,2].min()
    dim=dict(length=np.ptp(points[:,0]),beam=np.ptp(points[:,1]),sheer=np.ptp(rim[:,:,1]),
             depth=rim[:,:,2].min()-minz,stern=points[points[:,0]<=stern+tol,2].max()-minz,
             bow=points[points[:,0]>=bow-tol,2].max()-minz)
    targets=dict(length=p['length'],beam=p['beam'],sheer=p['beam']*(1-p['tumble']),
                 depth=p['depth'],stern=p['depth']+p['stern_rise'],bow=p['depth']+p['bow_rise'])
    deviation=max(abs(dim[k]-v) for k,v in targets.items())
    if p['spacing']=='shape':
        _need(deviation<=tol,'实际尺寸没有落在配方控制点上')
    # 真实件回读的附属接触复验在成员与形状完整性比较之前进行。
    mounts=_measure(list(parts),matrices,verts,faces,p,tol)
    expected=build(p)
    _need({r['i'][len(prefix):] for r in expected}==set(parts),'配件缺失或混入其他部件')
    maxerr=0.
    for r in expected:
        k=r['i'][len(prefix):]
        _need(parts[k]['k']==r['k'] and parts[k]['c']==r['c'],'图元或颜色错误 '+k)
        v,f=geometry(r)
        _need(np.array_equal(geometry(parts[k])[1],f),'面编号或朝向有变化 '+k)
        pred=tx(v,inverse@world(r))
        _need(pred.shape==verts[k].shape,'顶点数量改变 '+k)
        maxerr=max(maxerr,float(np.linalg.norm(pred-verts[k],axis=1).max()))
    _need(maxerr<=tol,'构件与配方不符')
    return {'dimensions_mm':{k:round(float(v)*1000,4) for k,v in dim.items()},
            'max_dimension_error_mm':round(float(deviation)*1000,5),'within_4mm':bool(deviation<=.004),
            'closed_shell':topo,'mounts':mounts,'shape_fit':fit(p),
            'wall_mm':dict(rays=len(thick),min=round(float(thick.min())*1000,4),
                           median=round(float(np.median(thick))*1000,4),max=round(float(thick.max())*1000,4)),
            'protected':sorted(p['paint']),'max_part_vertex_error_mm':round(maxerr*1000,6)}
