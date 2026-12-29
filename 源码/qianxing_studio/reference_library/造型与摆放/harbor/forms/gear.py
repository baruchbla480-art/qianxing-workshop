# 2026-12-26 主对话从机械轮真轴孔·立轴绞盘接入。使用项目内构件和独立实物核对。
"""开孔直齿轮与立轴绞盘。所有几何以米计，角度参数为度。

调用 build(CASES['main']) 返回项目 Kit.rows()。使用本项目的构件、直角板和 NumPy。
校核见 gear_check.py 与 cq_ref.py。来源与边界见上级 NOTICE.md。
"""
from __future__ import annotations
import copy
from math import pi, tau, tan, atan, atan2, cos, sin, sqrt, radians, isfinite
import re
import numpy as np
from . import Kit
from stage4.kit import rot, world
from .wedge import right, tri

# 造型分材料，不虚构金属度。千星出包用 sRGB 色号。
C = dict(tooth='CE8F48', web='236165', bearing='21404B', copper='AB6035',
         glint='F2CB80', steel='385763', bronze='C2884C', grip='843F33',
         plank='804231', honey='AA6140', coal='273844')
_S = dict(origin=[0.,0.,0.], yaw=0., phase=0., mirror=False, split='block',
          paint={}, tuning={}, name='wheel')
_G = dict(_S, kind='wheel', teeth=19, module=.120, pressure=20., width=.60,
          bore=.60, spokes=5, hub=.445, rim=.183, spoke_width=.172,
          quality='standard', paint={'s00.stud.front':'AD4131'},
          tuning={'s00.stud.front':.008})
_T = dict(_S, kind='reel', name='reel', phase=15., yaw=-10., spokes=6,
          bore=.20, barrel=.237, hub=.301, outer=.632, rim=.103, width=.094,
          drum=.724, spoke_width=.087, crank=.491, grip=.20,
          paint={'s01.stud.upper':'BB5142'})
CASES = {k:copy.deepcopy(v) for k,v in
         dict(main=_G, edit=dict(_G, teeth=23), transfer=_T,
              base=dict(_G,split='diagonal'),
              control=dict(_G,kind='disc',name='gauge',paint={},tuning={})).items()}
TITLES = dict(main='海钟 · 五辐铜齿轮',edit='原轴改为二十三齿',
              transfer='六窗立轴绞盘',base='同件沿对角线拼板',control='十九齿原题校核件')


def _need(test, msg):
    if not test:
        raise ValueError(msg)


def _number(x):
    return type(x) in (int,float) and isfinite(x)


def _parameters(p):
    """对明显不可用的组合明确拒绝，避免悄悄改孔、减齿或删掉手调钉。"""
    _need(isinstance(p,dict) and p.get('kind') in ('wheel','reel','disc'), 'kind 必须为 wheel、disc 或 reel')
    is_reel = p['kind']=='reel'
    defaults = _T if is_reel else (_G if p['kind']=='wheel' else CASES['control'])
    _need(not set(p).difference(defaults), '不支持的参数 '+str(set(p).difference(defaults)))
    d = {**defaults,**p}
    for k,v in d.items():
        if k not in ('kind','quality','split','origin','paint','tuning','name','mirror'):
            _need(_number(v), k+' 需要有限数')
    _need(type(d['mirror']) is bool, 'mirror 必须是真或假')
    _need(isinstance(d['origin'],(tuple,list)) and len(d['origin'])==3 and
          all(_number(x) and abs(x)<=100 for x in d['origin']), '轴心需要三个有限米数，各在 ±100 米内')
    _need(abs(d['phase'])<=3600 and abs(d['yaw'])<=3600, '相位和朝向不能超过十整周')
    _need(isinstance(d['name'],str) and re.fullmatch(r'[\w-]{1,18}',d['name']), '名称需要 1 至 18 个文字、数字、下划线或短横线')
    _need(d['split'] in ('block','diagonal'), 'split 可用 block、diagonal')
    _need(type(d['spokes']) is int and 3<=d['spokes']<=10, '辐数需为 3 至 10 的整数')
    _need(.06<=d['bore']<=1.8 and .035<=d['width']<=1.5, '孔径范围 0.06 到 1.80 米，板厚范围 0.035 到 1.50 米')
    _need(.025<=d['rim']<=.8 and .025<=d['spoke_width']<=.5, '检查轮缘和辐宽，均需至少 25 毫米')
    if is_reel:
        _need(d['bore']/2+.044<d['barrel']<d['hub']-.032, '鼓筒外接平面半径需大于孔半径加 44 毫米，小于盘毂半径减 32 毫米')
        _need(.23<=d['drum']<=2.6 and .10<=d['grip']<=.55 and d['outer']<=2.6,
              '鼓筒高 0.23 到 2.6 米，握把 0.10 到 0.55 米，盘半径最多 2.6 米')
        outer = d['outer']*cos(pi/24)
        _need(d['hub']+.10 < d['crank'] < outer-.04, '手柄偏心距须超过毂半径 100 毫米且比盘外平面半径小 40 毫米')
    else:
        n = d['teeth']
        _need(type(n) is int and 17<=n<=32, '本配方接受 17 到 32 个整数齿')
        _need(.055<=d['module']<=.22, '本配方模数范围为 55 到 220 毫米')
        _need(18<=d['pressure']<=23, '本配方压力角范围为 18 到 23 度')
        _need(d['quality'] in ('standard','fine'), '质量档可用 standard 或 fine')
        outer=(n/2-1.25)*d['module']*cos(pi/n)
    inside=outer-d['rim']
    aperture=d['bore']*.5
    if d['kind']=='disc':
        _need(outer>aperture+.045, '实腹轮的孔径应小于 '+str(round(2*(outer-.045),4))+' 米')
    else:
        _need(aperture+.06<d['hub'], '孔径应小于 '+str(round(2*(d['hub']-.06),4))+' 米，否则轴套过薄')
        _need(inside>d['hub']*1.014+.072,
              '轮缘过宽或轮径过小，轮缘宽应小于 '+str(round(outer-d['hub']*1.014-.072,4))+' 米')
        _need(d['spoke_width']*1.32 < 2*(d['hub']-.02)*sin(pi/d['spokes']),
              '辐条在轴毂处挤在一起，请减少辐数或把辐宽减至 '+
              str(round(2*(d['hub']-.02)*sin(pi/d['spokes'])/1.32,4))+' 米以内')
    _need(isinstance(d['paint'],dict) and all(isinstance(k,str) and isinstance(c,str)
          and re.fullmatch('[0-9A-Fa-f]{6}',c) for k,c in d['paint'].items()), '手调颜色需用 6 位 RGB')
    _need(isinstance(d['tuning'],dict) and all(isinstance(k,str) and _number(v)
          and abs(v)<=min(.015,(d['hub']-aperture)*.14) for k,v in d['tuning'].items()),
          '钉孔手调值过大。只支持沿半径移动，范围为 ±15 毫米且不超过轴套壁厚的 14%')
    return d


def tooth_profile(p):
    """一个外齿在局部中面中的分段截面 (半宽, 轴心到此层高度)。
    先算谷底圆心和扫角，再用展开量 t 求渐开线，保留分度圆采样。
    """
    n,m=p['teeth'],p['module']
    h=pi/n
    a=radians(p['pressure'])
    rp=n*.5*m
    rb=rp*cos(a)
    rd=rp-1.25*m
    ra=rp+m
    f=h/2+tan(a)-a
    dx=rb*sin(h-f)
    dy=rb*cos(h-f)-rd
    _need(dx>0 and dy>m*.006, '该压力角与齿数组合超出圆谷配方，需降低压力角或减少齿数')
    rho=.5*(dx*dx/dy+dy)
    sweep=atan2(dx,rho-dy)
    fine=p['quality']=='fine'
    # 保证不同压力角、不同齿数时，圆谷局部也满足误差界。
    steps = 2
    while rho*(1-cos(.5*sweep/steps))>m*(.018 if fine else .054):
        steps += 1
    samples=[]
    for i in range(steps+1):
        t=sweep*i/steps
        y=rd+rho*(1-cos(t))
        x=rho*sin(t)
        samples.append((y*sin(h)-x*cos(h),y*cos(h)+x*sin(h)))
    pitch_t=tan(a)
    end_t=sqrt((ra/rb)**2-1)
    for start,end,count in ((0.,pitch_t,2 if fine else 1),(pitch_t,end_t,2 if fine else 1)):
        for j in range(1,count+1):
            t=start+(end-start)*j/count
            r=rb*sqrt(1+t*t)
            ang=f-(t-atan(t))
            samples.append((r*sin(ang),r*cos(ang)))
    _need(all(min(u)>0 and v[1]>u[1]+1e-6 for u,v in zip(samples,samples[1:]))
          and samples[-1][0]>.05*m, '当前角度产生退化齿面或尖角，请调整齿数、压力角')
    return samples


def pose(d):
    """局部 Y 轴为轮轴。绞盘以局部 Y 正向为竖直。"""
    q=rot(pi/2 if d['kind']=='reel' else 0,0,radians(d['yaw']))
    return q,np.asarray(d['origin'],float)


def _point(a,x,y,r):
    return np.array((x*cos(a)+r*sin(a), y, r*cos(a)-x*sin(a)))


def _slab(k,d,key,a,y,t,lower,upper,color):
    """对称梯形厚板，截面定义全部拼法共用。"""
    lo,b=lower
    hi,e=upper
    _need(e>b and min(lo,hi,t)>0, '厚板尺寸必须为正 '+key)
    at=lambda x,r:_point(a,x,y,r)
    # 左右两端差不到 1 毫米时不做极窄侧楔。沿长对角线分而不改轮廓。
    # 此值为本配方的造型取舍，不是游戏限制。
    if (d['split']=='diagonal' or abs(lo-hi)<.001) and abs(lo-hi)>1e-7:
        A,B,D,E=at(-lo,b),at(lo,b),at(-hi,e),at(hi,e)
        tri(k,key+'.a',A,B,E,t,color)
        tri(k,key+'.b',A,E,D,t,color)
        return
    w=min(lo,hi)
    k.box(key+'.mid',at(0.,(b+e)*.5),(2*w,t,e-b),color,(0,a,0))
    if abs(lo-hi)>1e-7:
        r1,r2=(b,e) if lo>hi else (e,b)
        for sign,side in ((-1,'L'),(1,'R')):
            z=at(sign*w,r1)
            right(k,key+'.'+side,z,at(sign*max(lo,hi),r1)-z,at(sign*w,r2)-z,t,color)


def _angle(d,i,count):
    return radians(d['phase'])*(-1 if d['mirror'] else 1)+(tau*i/count)*(-1 if d['mirror'] else 1)


def _ring(k,d,key,n,inner,outer,y,t,color):
    h=tan(pi/n)
    for j in range(n):
        c=color if isinstance(color,str) else color[j%len(color)]
        _slab(k,d,key+'.%02d'%j,_angle(d,j,n),y,t,(inner*h,inner),(outer*h,outer),c)


def _pin(k,d,key,a,r,y,t,diameter,color):
    r+=d['tuning'].get(key,0.)
    k.cyl(key,_point(a,0,y,r),(diameter,diameter,t),color,(pi/2,0,0))


def _spokes(k,d,rim_in,y,depth,deck,face):
    n=d['spokes']
    ro=d['hub']
    b=d['bore']*.5
    w=d['spoke_width']
    rim_faces = 24 if d['kind']=='reel' else d['teeth']
    r0=ro-min(.022,(ro-b)*.22)
    r1=rim_in/cos(pi/rim_faces)+min(.012,d['rim']*.16)
    _need(r1<rim_in+d['rim']-.004,'辐端超出轮缘，请加厚轮缘')
    for i in range(n):
        a=_angle(d,i,n)
        u='s%02d'%i
        k.focus('spokes',u,'轮辐 %02d'%(i+1))
        _slab(k,d,u+'.arm'+deck,a,y,depth,(w*.60,r0),(w*.44,r1),C['web'])
        for suffix,sign in face:
            # 先做浅浮雕，再在轴毂上铆钉。两层贴合，均不进入轴孔。
            r2=ro*1.015+.010
            r3=rim_in-.014
            _slab(k,d,u+'.inlay.'+suffix,a,y+sign*(depth*.56),depth*.12,
                  (w*.23,r2),(w*.11,r3),C['bronze'])
            t=min(.027,(ro-b)*.14)
            hdepth = d['width'] if d['kind']=='reel' else d['width']*1.21
            # 下盘内侧铆钉须留在鼓筒外面。用鼓筒外接圆量实有台肩。
            wall=d['barrel']/cos(pi/24) if suffix=='lower' else b
            diam=min(.069,(ro-wall)*(.58 if suffix=='lower' else .42),ro*sin(pi/n)*.80)
            pos=(ro+wall)*.5
            ident=u+'.stud.'+suffix
            _need(abs(d['tuning'].get(ident,0.))+diam/2 < (ro-wall)/2,
                  '铆钉会伸出轴套或穿入鼓筒 '+ident)
            _pin(k,d,ident,a,pos,y+sign*(hdepth+t)/2,t,diam,C['glint'])


def _wheel(k,d):
    n,m,w=d['teeth'],d['module'],d['width']
    contour=tooth_profile(d)
    outer=contour[0][1]
    solid=d['kind']=='disc'
    # 校核件中先沿圆孔每半齿留一条边，避免奇数齿导致孔外扩过多。
    inner=(d['bore']*.5/cos(pi/(2*n)) if solid else outer-d['rim'])
    for j in range(n):
        a=_angle(d,j,n)
        u='t%02d'%j
        k.focus('crown',u,'外齿 %02d'%(j+1))
        if solid:
            for sign,side in ((-1,'L'),(1,'R')):
                # 直接连接内孔顶点与外角，避免单独补不到一毫米的尖细三角条。
                A=_point(a,0,0,inner)
                B=_point(a,sign*inner*sin(pi/n),0,inner*cos(pi/n))
                P=_point(a,sign*contour[0][0],0,contour[0][1])
                D=_point(a,0,0,contour[0][1])
                tri(k,u+'.bore.'+side+'.web',A,B,P,w,C['tooth'])
                tri(k,u+'.bore.'+side+'.core',A,P,D,w,C['tooth'])
        else:
            _slab(k,d,u+'.rim',a,0.,w,(inner*tan(pi/n),inner),contour[0],C['copper'])
        for i,(bottom,top) in enumerate(zip(contour,contour[1:])):
            _slab(k,d,u+'.land.%02d'%i,a,0.,w,bottom,top,C['tooth'])
    if solid:
        return
    k.focus('socket','socket','贯通轴套')
    _ring(k,d,'hub',20,d['bore']*.5,d['hub'],0.,w*1.21,C['bearing'])
    # 双面压圈，前后等厚，不把背面做成无细节的封板。
    for suffix,sign in [('front',-1),('back',1)]:
        k.focus('trim','rim.'+suffix,'轮缘压圈')
        _ring(k,d,'rim.'+suffix,n,inner+.12*d['rim'],inner+.48*d['rim'],sign*w*.534,w*.068,C['glint'])
    _spokes(k,d,inner,0.,w*.56,'',[('front',-1),('back',1)])


def _reel(k,d):
    # 鼓筒两端与盘面共用接口。局部 y=0 变成实际落地面。
    w,b,h=d['width'],d['bore']*.5,d['drum']
    r=d['outer']*cos(pi/24)
    inner=r-d['rim']
    for title,y,sign in [('lower',w/2,-1),('upper',h+1.5*w,1)]:
        k.focus('flange',title,'下盘' if sign==-1 else '上盘')
        _ring(k,d,'flange.'+title,24,inner,r,y,w,C['copper'])
        _ring(k,d,'hub.'+title,24,b,d['hub'],y,w,C['bearing'])
        # 下盘在底面齐平，铆钉和浅纹只放上侧，避免底面穿地。
        _spokes(k,d,inner,y,w*.78,'.'+title,[(title,1)])
        k.focus('trim',title,'盘缘扣件')
        for j in range(d['spokes']):
            a=_angle(d,j,d['spokes'])
            _pin(k,d,'rim.'+title+'.%02d'%j,a,(inner+r)*.5,y+w*.55,w*.10,min(.057,d['rim']*.55),C['glint'])
    k.focus('drum','drum','空心鼓筒')
    _ring(k,d,'drum',24,b,d['barrel'],w+h/2,h,[C['plank'],C['honey']])
    collar=min(.048,h*.09)
    offset=max(collar*.9,.034+collar*.5)
    for j,cy in enumerate((w+offset,w+h-offset)):
        _ring(k,d,'band.'+str(j),24,d['barrel'],d['barrel']+.021,cy,collar,C['bronze'])
    k.focus('lever','lever','偏心摇柄')
    # 支点落在毂面，避开盘窗和铆钉。实物轴向高度由底面起算。
    a=_angle(d,0.5,d['spokes'])
    u=.5*(b+d['hub'])
    v=d['crank']
    z=h+2*w
    post_d=min(.098,(d['hub']-b)*.56,1.4*u*sin(pi/(2*d['spokes'])))
    _pin(k,d,'handle.post',a,u,z+.050,.1,post_d,C['bronze'])
    k.box('handle.arm',_point(a,0,z+.122,(u+v)*.5),
          (.079,.044,v-u+min(.078,(d['hub']-b)*.76)),C['web'],(0,a,0))
    _pin(k,d,'handle.screw',a,u,z+.15,.012,min(.054,post_d*.85),C['glint'])
    for label,y,thick,diam,c in [('shoe',.156,.024,.087,'glint'),('shaft',.168+d['grip']*.5,d['grip'],.065,'grip'),
                              ('crown',.18+d['grip'],.024,.078,'bronze')]:
        _pin(k,d,'handle.'+label,a,v,z+y,thick,diam,C[c])


def build(params):
    d=_parameters(params)
    k=Kit(d['name'])
    (_reel if d['kind']=='reel' else _wheel)(k,d)
    _need(set(d['paint'])<=set(k.parts), '保留颜色指向已移除部位，请先确认 '+str(set(d['paint'])-set(k.parts)))
    _need(all(i in k.parts and '.stud.' in i for i in d['tuning']), '保留钉位不存在或目标不是铆钉')
    q,o=pose(d)
    for row in k.rows():
        key=row['i']
        if key in d['paint']:
            row['c']=d['paint'][key].upper()
        m=world(row)
        m[:3,:3]=q@m[:3,:3]
        m[:3,3]=q@m[:3,3]+o
        row['m']=m.ravel().tolist()
        if 'native_prism' in row: row['native_prism']=row['m'][:]
        row['i']=d['name']+'.'+key
        row['o']=d['name']+'.'+row['o']
    return k.rows()


def check(params,rows):
    from .gear_check import inspect
    return inspect(_parameters(params),rows)


def anchors(params):
    d=_parameters(params)
    q,o=pose(d)
    if d['kind']=='reel':
        start,end=0.,d['drum']+2*d['width']
    else:
        end=d['width']*(.5 if d['kind']=='disc' else .605)
        start=-end
    return dict(origin=o.tolist(),axis=q[:,1].tolist(),
                low=(o+q[:,1]*start).tolist(),high=(o+q[:,1]*end).tolist(),
                bore_radius=d['bore']/2,
                spoke_axes=[(q@_point(_angle(d,i,d['spokes']),0.,0.,1.)).tolist()
                            for i in range(0 if d['kind']=='disc' else d['spokes'])])
