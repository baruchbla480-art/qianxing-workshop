"""门窗填充网格。适配 BuildingTools btools/building/fill/fill_types.py。
保留分割数、边距、进深与分组。构造共享边，十字格栅交叉处只保留外表面。
许可见 BuildingTools-MIT.txt。局部 X 横向，Z 竖向，前面朝 -Y，原点位于板心。
"""
import re

import numpy as np

from .forms import count, positive
from ..modeling.structure import number


class Surface:
    def __init__(self,base,accent):
        self.vertices,self.faces,self.indices,self.paint,self.groups = [],[],{},[],[]
        self.colors = base,accent

    def ids(self,points):
        result = []
        for p in points:
            key = tuple(round(float(x),10) for x in p)
            if key not in self.indices:
                self.indices[key] = len(self.vertices)
                self.vertices.append(list(key))
            result.append(self.indices[key])
        return result

    def face(self,points,accent=False):
        self.faces.append(self.ids(points))
        self.paint.append(self.colors[int(accent)])

    def component(self,role,first,x,z):
        self.groups.append(dict(role=role,first=first,count=len(self.faces)-first,name=f'{role}_{x}_{z}'))

    def result(self,desc,**info):
        if len(self.vertices)>50000 or len(self.faces)>50000:
            raise ValueError('门窗细分超过 50000 个点或面，请减少横纵分格数')
        info.update(summary=desc,components=self.groups)
        return np.array(self.vertices),self.faces,info,self.paint


def _grid(s,xs,zs,front,back,visible,decorate):
    for i,(x0,x1) in enumerate(zip(xs,xs[1:])):
        for j,(z0,z1) in enumerate(zip(zs,zs[1:])):
            if not visible(i,j):
                continue
            p = [(x0,front,z0),(x1,front,z0),(x1,front,z1),(x0,front,z1)]
            q = [(x,back,z) for x,_,z in p]
            decorate(i,j,p)
            s.face(q[::-1])
            for k,(dx,dz) in enumerate(((0,-1),(1,0),(0,1),(-1,0))):
                if not visible(i+dx,j+dz):
                    l = (k+1)%4
                    s.face([p[l],p[k],q[k],q[l]])


def _breaks(size,margin,cells):
    half = size/2
    if margin>=half:
        raise ValueError('外框边距超过板件尺寸')
    interior = np.linspace(-half+margin,half-margin,cells+1).tolist()
    return [-half,*interior,half] if margin else interior


def _plain(s,w,h,d,style,**info):
    # 分格数同时为零时，留住原有板面。只得到尺寸一致的封闭基板，无辅色、外框或进深。
    _grid(s,[-w/2,w/2],[-h/2,h/2],-d/2,d/2,
          lambda i,j:i==0 and j==0,lambda i,j,p:s.face(p))
    return s.result('未分格 · 保留原板',fill=style,**info)


def _relief(s,w,h,d,style,margin,cx,cy,offset,border):
    # 上游用 cuts 计数。横线 cuts_x 产生上下格，竖线 cuts_y 产生左右格。
    nx,nz = count(cy,0,100,'竖切分数')+1,count(cx,0,100,'横切分数')+1
    number(border,0)
    number(margin)
    number(offset,-10000)
    if nx==nz==1:
        return _plain(s,w,h,d,style,columns=0,rows=0,relief=0.)
    if offset<=-d:
        raise ValueError('内凹深度不能穿过板背')
    if min((w-2*border)/nx,(h-2*border)/nz)<=2*margin:
        raise ValueError('分格边距过大，格心已消失')
    xs,zs = _breaks(w,border,nx),_breaks(h,border,nz)
    def visible(i,j):
        return 0<=i<len(xs)-1 and 0<=j<len(zs)-1
    def relief(i,j,p):
        if border and (i in (0,len(xs)-2) or j in (0,len(zs)-2)):
            s.face(p)
            return
        start = len(s.faces)
        middle = [(x+sx*margin,y-offset,z+sz*margin)
                  for (x,y,z),(sx,sz) in zip(p,((1,1),(-1,1),(-1,-1),(1,-1)))]
        for k in range(4):
            s.face([p[k-1],p[k],middle[k],middle[k-1]])
        s.face(middle,True)
        s.component(style,start,i,j)
    _grid(s,xs,zs,-d/2,d/2,visible,relief)
    label = '内凹窗格' if style=='glass' else '门板'
    return s.result(f'{label} · {nx} 列 {nz} 行',fill=style,columns=nx,rows=nz,relief=offset)


def _bars(s,w,h,d,bar_count_x=3,bar_count_y=2,bar_width=.035,bar_depth=None):
    nx = count(bar_count_y,0,100,'竖格栅数')
    nz = count(bar_count_x,0,100,'横格栅数')
    if not nx+nz:
        return _plain(s,w,h,d,'bars',horizontal=0,vertical=0,bar_depth=0.)
    depth = d if bar_depth is None else number(bar_depth)
    number(bar_width)
    if depth>d or (nx and bar_width>=w/(nx+1)) or (nz and bar_width>=h/(nz+1)):
        raise ValueError('格栅过厚或过密，请减小格栅宽度或深度')
    def axis(size,n):
        points = [-size/2]
        for x in np.linspace(-size/2,size/2,n+2)[1:-1]:
            points.extend([x-bar_width/2,x+bar_width/2])
        return [*points,size/2]
    xs,zs = axis(w,nx),axis(h,nz)
    def visible(i,j):
        return 0<=i<len(xs)-1 and 0<=j<len(zs)-1 and (i%2 or j%2)
    def face(i,j,p):
        start = len(s.faces)
        s.face(p,True)
        s.component('bar',start,i,j)
    _grid(s,xs,zs,-depth/2,depth/2,visible,face)
    return s.result(f'透空格栅 · 横 {nz} 竖 {nx}',fill='bars',horizontal=nz,vertical=nx,bar_depth=depth)


def _louver(s,w,h,d,louver_count=6,louver_margin=.04,louver_depth=.04,louver_border=0.):
    n = count(louver_count,0,512,'百叶数')
    if not n:
        return _plain(s,w,h,d,'louver',louver_count=0,louver_depth=0.)
    margin = number(louver_margin,0)
    depth = number(louver_depth)
    if depth>d or 2*margin>=min(w,h):
        raise ValueError('百叶深度或外框边距超过板件尺寸')
    number(louver_border,-.99,.99)
    xs = _breaks(w,margin,1)
    zs = _breaks(h,margin,2*n+1)
    start = 1 if margin else 0
    blade_rows = range(start+1,start+2*n,2)
    growth = louver_border*(h-2*margin)/(2*n+1)/2
    for j in blade_rows:
        zs[j] -= growth
        zs[j+1] += growth
    def visible(i,j):
        return 0<=i<len(xs)-1 and 0<=j<len(zs)-1
    def louver(i,j,p):
        if i!=start or j not in blade_rows:
            s.face(p)
            return
        first = len(s.faces)
        # 顶边贴回母板，下缘外挑，剖面为三角。底板只留外表面。
        a,b,c,e = p
        u,v = [(x,y-depth,z) for x,y,z in (a,b)]
        s.face([u,v,c,e],True)
        s.face([a,b,v,u],True)
        s.face([u,e,a],True)
        s.face([b,c,v],True)
        s.component('louver',first,i,j)
    _grid(s,xs,zs,-d/2,d/2,visible,louver)
    return s.result(f'斜百叶 · {n} 片 · 挑出 {depth:g} 米',fill='louver',louver_count=n,louver_depth=depth)


def build(*,width,height,depth=.1,fill,base):
    positive(width=width,height=height,depth=depth)
    if not isinstance(fill,dict):
        raise ValueError('fill 需要门窗填充参数')
    p = dict(fill)
    mode = p.pop('type',None)
    color = p.pop('color',base)
    if not isinstance(color,str) or not re.fullmatch('#[0-9A-Fa-f]{6}',color):
        raise ValueError('辅色请用 #RRGGBB')
    surface = Surface(base,color)
    if mode=='bars':
        return _bars(surface,width,height,depth,**p)
    if mode=='louver':
        return _louver(surface,width,height,depth,**p)
    if mode not in ('panels','glass'):
        raise ValueError('门窗填充可选 panels、glass、bars 或 louver')
    prefix = 'panel_' if mode=='panels' else 'pane_'
    margin = p.pop(prefix+'margin',.025)
    cx,cy = p.pop(prefix+'count_x',1),p.pop(prefix+'count_y',1)
    border = p.pop('panel_border_size',.05) if mode=='panels' else 0.
    offset = p.pop(prefix+'depth',.02)
    if p:
        raise ValueError('未知填充参数 '+str(sorted(p)))
    if mode=='glass':
        offset = -number(offset,0)
    return _relief(surface,width,height,depth,mode,margin,cx,cy,offset,border)

