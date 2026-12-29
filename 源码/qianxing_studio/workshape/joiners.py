"""燕尾接合。对照 BOSL2 joiners.scad 的 dovetail，许可见 BOSL2-BSD.txt。
X 横宽，Y 滑入，Z 为槽深反向。直接产出挖槽后的母件和配好的公件，保留各自的面段。
"""
from math import sqrt, tan, radians

import numpy as np

from .corners import round_path
from .forms import count, positive, numeric


def _solid(start,end,front,back):
    if len(start)!=len(end):
        raise ValueError('前后圆角把不同的边吃完，请减小圆角尺寸')
    p = np.asarray(start,float)
    if np.sum(p[:,0]*np.roll(p[:,1],-1)-p[:,1]*np.roll(p[:,0],-1))>0:
        start,end = start[::-1],end[::-1]
    n = len(start)
    verts = np.vstack([np.column_stack([a[:,0],np.full(n,y),a[:,1]])
                       for y,a in ((front,start),(back,end))])
    faces = [[i,(i+1)%n,n+(i+1)%n,n+i] for i in range(n)]
    faces += [list(reversed(range(n))),list(range(n,2*n))]
    return verts,faces


def dovetail(*,width=.12,height=.04,slide=None,tenon_length=None,angle=None,slope=None,
             taper=None,back_width=None,radius=None,chamfer=None,round=False,
             segments=6,clearance=.001,beam_width=None,beam_height=None,extra=0.,
             slot_axis='Y',piece='both',pullout=0.,entry_slot_length=0.):
    if (slide is not None and tenon_length is not None) or (angle is not None and slope is not None):
        raise ValueError('slide 与 tenon_length、angle 与 slope 各选一个')
    if (taper is not None and back_width is not None) or (radius and chamfer):
        raise ValueError('taper 与 back_width、radius 与 chamfer 各选一个')
    if slot_axis not in ('X','Y','Z') or piece not in ('both','mortise','tenon') or type(round)!=bool:
        raise ValueError('检查 slot_axis、piece 和圆角开关 round')
    slide = slide if slide is not None else tenon_length if tenon_length is not None else .2
    positive(width=width,height=height,slide=slide)
    options = [clearance,pullout,extra,entry_slot_length,radius or 0,chamfer or 0]
    if any(float(numeric(x,'配合尺寸',()))<0 for x in options):
        raise ValueError('配合尺寸不能为负')
    count(segments,2,96,'接合圆角分段')
    if angle is not None:
        if not 0<float(numeric(angle,'燕尾倾角',()))<90:
            raise ValueError('燕尾倾角应在 0° 与 90° 之间')
        slope = 1/tan(radians(angle))
    slope = 6 if slope is None else slope
    positive(slope=slope)
    if taper is not None:
        if abs(float(numeric(taper,'收分角',())))>=90:
            raise ValueError('收分角需小于 90°')
        back_width = width-2*slide*tan(radians(taper))
    back_width = width if back_width is None else back_width
    if min(width,back_width)<=2*height/slope+1.e-6:
        raise ValueError('燕尾槽口收死，请增大端宽或减小倾角')
    # 横纵两个斜率都影响法向间距，不能直接把余隙加在横宽上。
    normal = sqrt(1+1/slope**2+((back_width-width)/slide/2)**2)
    slop = clearance*(normal+1/slope)
    height_f = height+clearance
    outer = max(width,back_width)+2*slop
    beam_width = outer+height if beam_width is None else beam_width
    beam_height = height_f*1.5 if beam_height is None else beam_height
    positive(beam_width=beam_width,beam_height=beam_height)
    if piece!='tenon' and (beam_width<=outer or beam_height<=height_f):
        raise ValueError('燕尾槽超出母件边界，请增加梁宽、梁高或减小余隙')
    if entry_slot_length and piece=='tenon':
        raise ValueError('入口槽仅在母件上生效')
    def profile(w,female):
        h = height_f if female else height
        base = w/2+(slop if female else 0)
        neck = base-h/slope
        if female:
            x = beam_width/2
            pts = [[-x,0],[-neck,0],[-base,-h],[base,-h],[neck,0],[x,0],[x,-beam_height],[-x,-beam_height]]
            ids = [1,4,2,3] if round else [1,4]
        else:
            pts = [[-neck,0],[-base,-h],[base,-h],[neck,0]]
            ids = [0,1,2,3] if round else [1,2]
            if extra:
                pts = [[-neck,extra],*pts,[neck,extra]]
                ids = [i+1 for i in ids]
        if radius or chamfer:
            cut = [(radius or chamfer) if i in ids else 0 for i in range(len(pts))]
            return round_path(pts,method='circle' if radius else 'chamfer',cut=cut,segments=segments)
        return np.asarray(pts,float)

    vertices,faces,components = [],[],[]
    def add(v,f,name,role):
        components.append(dict(name=name,role=role,first=len(faces),count=len(f)))
        faces.extend([[len(vertices)+idx for idx in face] for face in f])
        vertices.extend(v)
    if piece!='tenon':
        p,q = profile(width,True),profile(back_width,True)
        v,f = _solid(p,q,-slide/2,slide/2)
        if entry_slot_length:
            # 插入口和常规槽共享同一截面的外边，入口台阶只封住两个槽截面之间的差。
            n = len(p)
            lip = max(outer/2,abs(p[1:-3,0]).max())+min((beam_width-outer)*.125,.25*height)
            if lip>=beam_width/2:
                raise ValueError('插入口超出母件')
            x = beam_width/2
            deep = height_f+min(.125*height,(beam_height-height_f)*.5)
            entry = np.asarray([[-x,0],[-lip,0],[-lip,-deep],[lip,-deep],[lip,0],[x,0],[x,-beam_height],[-x,-beam_height]])
            v0,f0 = _solid(entry,entry,-slide/2-entry_slot_length,-slide/2)
            # 内环的四个点在台阶处重用，母件外沿的四个角也重用。
            corner = {8:0,13:n-3,14:n-2,15:n-1}
            mapping = [corner[i] if i in corner else 2*n+i if i<8 else 2*n+i-1 for i in range(16)]
            v = np.vstack([v,v0[:8],v0[9:13]])
            # 共面外侧的口沿拆点以保证台阶两侧完全焊接。
            f = f[:-2]+[f[-1]]
            f[0].insert(1,mapping[9])
            f[n-4].insert(1,mapping[12])
            f[0] = f[0][1:]+f[0][:1]
            f[n-4] = f[n-4][1:]+f[n-4][:1]
            f.extend([[mapping[i] for i in face] for face in f0[:-1]])
            f.append([mapping[9], *range(1,n-3), mapping[12],mapping[11],mapping[10]][::-1])
        add(v,f,'燕尾槽','mortise')
    if piece!='mortise':
        v,f = _solid(profile(width,False),profile(back_width,False),-slide/2-pullout,slide/2-pullout)
        add(v,f,'燕尾榫','tenon')
    axes = {'X':(1,0,2),'Y':(0,1,2),'Z':(0,2,1)}[slot_axis]
    return np.asarray(vertices)[:,axes],faces,dict(
        joiner='dovetail',piece=piece,slot_axis=slot_axis,width=width,back_width=back_width,
        neck=[width-2*height/slope,back_width-2*height/slope],slide=slide,
        clearance_m=clearance,entry_slot_length=entry_slot_length,components=components,
        summary=f'燕尾接合 · 滑长 {slide:g} 米 · 法向余隙 {clearance*1000:g} 毫米')

