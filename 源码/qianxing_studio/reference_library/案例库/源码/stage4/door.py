"""把手摆物件的真实外包范围投影到门宽滑杆。只处理本店沿 X 轴线性伸缩的门墙。"""
from __future__ import annotations
import numpy as np
from .kit import shape,world,tx
from .house import MIN_WIDTH,max_width


def usable(code,home,target,stock,other,moving,obstacles):
    """求包含当前净宽、可连续拖动的厘米区间。最终确认仍按目标实物独立预演。"""
    high=max_width(code)
    if not obstacles:return [MIN_WIDTH,high],[]
    widths=np.arange(round(MIN_WIDTH*100),round(high*100)+1)/100.
    # 不把人工输入的非整厘米门宽丢掉。
    values=np.unique(np.r_[widths,home])
    pos=int(np.searchsorted(values,home))
    blocked=np.zeros(values.shape,dtype=bool)
    causes=[]
    boxes=[]
    for k in moving:
        if stock[k]['k']!='box' or other[k]['k']!='box':raise ValueError('联动几何不能按直线拖动。'+k)
        verts=shape('box')[0]
        a=tx(verts,world(stock[k]))
        b=tx(verts,world(other[k]))
        delta=(b-a)/(target-home)
        if np.max(np.abs(delta[:,1:]))>1.e-6:raise ValueError('门墙有非水平联动。'+k)
        xs=a[:,0]+(values[:,None]-home)*delta[:,0]
        boxes.append((k,a[:,1:].min(0),a[:,1:].max(0),xs.min(1),xs.max(1)))
    eps=.000002
    for key,(lo,hi) in obstacles.items():
        hits=np.zeros_like(blocked)
        for k,bottom,top,left,right in boxes:
            if np.all(np.minimum(top,hi[1:])-np.maximum(bottom,lo[1:])>eps):
                hits|=(np.minimum(right,hi[0])-np.maximum(left,lo[0])>eps)
        if hi[1]>-.246 and lo[1]<.246 and hi[2]>.00001 and lo[2]<2.612:
            hits|=(lo[0]<values/2+.215)&(hi[0]>-values/2-.215)
        if hits.any():
            blocked|=hits
            causes.append(key)
    if blocked[pos]:
        # 不从冲突现场猜测用户想向哪一边移。数值预演仍可试确切宽度。
        return [home,home],causes
    left=pos;right=pos
    while left and not blocked[left-1]:left-=1
    while right+1<len(values) and not blocked[right+1]:right+=1
    return [float(values[left]),float(values[right])],causes
