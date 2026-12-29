"""带变位的渐开线外齿、单斜齿和人字齿。配对轴距沿用已有计算。
根据 BOSL2 gears.scad 的 spur_gear、_gear_tooth_profile 适配至米制网格。许可见 BOSL2-BSD.txt。
"""
from math import atan, atan2, cos, sin, tan, pi, radians, degrees, sqrt, ceil
import numpy as np


def _flank(teeth,module,pressure,helical,shift,quality):
    # 横向节距、基圆、齿顶、齿根。angle 为法向压力角。
    angle = radians(pressure)
    mt = module/cos(helical)
    alpha = atan(tan(angle)/cos(helical))
    pitch = teeth*mt/2
    base = pitch*cos(alpha)
    root = pitch-module*(1.25-shift)
    outer = pitch+module*(1+shift)
    half = (pi/2+2*shift*tan(angle))/teeth
    phase = half+tan(alpha)-alpha
    if not 0<root<pitch<outer or not 0<half<pi/teeth:
        raise ValueError('变位过大，齿根、分度圆或齿顶顺序错误')
    # 按齿条运动包络求根切边界，参照 gears.scad 的 undercut_lup。
    ax = module*(pi/4-tan(angle))
    a = np.arange(atan2(ax,root),-pi/2,-pi/180)
    x = ax-a*pitch
    y = pitch-module+module*shift
    r = np.hypot(x,y)
    ang = np.arctan2(y,x)-a+pi/teeth-pi/2
    i = r.argmin()
    r,ang = r[i:],ang[i:]
    depth = 12 if quality=='fine' else 6
    start = root+.25*module
    radii = sorted([pitch]+[value for value in np.linspace(start,outer,depth+1)
                            if abs(value-pitch)>module*1.e-7])
    flank = []
    for rad in radii:
        t = sqrt(max(0,(rad/base)**2-1))
        width = phase-(t-atan(t))
        if r[0]<=rad<=r[-1]:
            width = min(width,np.interp(rad,r,ang))
        if width>=pi/teeth:
            continue
        if width<=.005*module/rad:
            raise ValueError('齿顶过尖，请降低变位或压力角')
        flank.append((rad*cos(width),rad*sin(width)))
    if len(flank)<3:
        raise ValueError('缺少有效齿面，请减小倾角或变位')
    # 谷底与齿侧相切的圆角，圆心位于两条切线的角平分线。
    mid = pi/teeth
    valley = root*np.array([cos(mid),sin(mid)])
    axis = np.array([sin(mid),-cos(mid)])
    next_point = np.array(flank[0])
    direction = np.subtract(flank[1],next_point)
    direction /= np.linalg.norm(direction)
    cross = float(axis[0]*direction[1]-axis[1]*direction[0])
    if abs(cross)<1.e-8:
        raise ValueError('齿侧与齿谷相切，无法生成有效过渡')
    x,y = next_point-valley
    reach = (x*direction[1]-y*direction[0])/cross
    corner = valley+reach*axis
    run = float((next_point-corner)@direction)
    if min(reach,run)<=0:
        raise ValueError('齿面在根部相交，请降低压力角或变位')
    turn = atan2(cross,axis@direction)
    radius = min(.25*module, .97*min(reach,run)/tan(turn/2))
    if radius<=0:
        raise ValueError('根切过深，齿根没有过渡余量')
    begin = corner-axis*radius*tan(turn/2)
    normal = np.array([-axis[1],axis[0]])
    center = begin+normal*radius
    arc = [center+radius*(axis*sin(theta)-normal*cos(theta))
           for theta in np.linspace(0,turn,9 if quality=='fine' else 5)]
    return np.array([valley,*arc,*flank]),pitch,root,outer


def build(teeth,module,bore,depth,pressure,quality,helical_deg=0,profile_shift1=0,
          herringbone=False,helical_steps=None):
    from .forms import count,numeric
    angle = radians(float(numeric(helical_deg,'螺旋角',())))
    shift = float(numeric(profile_shift1,'第一轮变位',()))
    if abs(helical_deg)>85 or not -3<=shift<=3:
        raise ValueError('螺旋角限 ±85°，变位限 ±3')
    if type(herringbone)!=bool or (herringbone and angle==0):
        raise ValueError('人字齿需要非零螺旋角')
    half,pitch,root,outer = _flank(teeth,module,pressure,angle,shift,quality)
    if bore>=2*root:
        raise ValueError('轴孔不能切穿齿根')
    tooth = np.vstack([half*[1,-1],half[:0:-1]])
    rim = np.vstack([tooth@np.array([[cos(a),sin(a)],[-sin(a),cos(a)]])
                     for a in np.arange(teeth)*(2*pi/teeth)])
    n = len(rim)
    twist = depth*tan(angle)/pitch
    repeats = 2 if herringbone else 1
    if helical_steps is None:
        helical_steps = max(1,ceil(abs(twist)*teeth*(12 if quality=='fine' else 6)/(repeats*2*pi)))
    steps = count(helical_steps,1,256,'齿宽方向分段数')*repeats
    if abs(twist)/steps>=pi/teeth:
        raise ValueError('单层扭转超过半个齿距，请增加 helical_steps 或减小倾角')
    # 径向直边的两端角度相同，不能按外齿逐点投影到轴孔。
    # 每个齿的两侧接到轴孔上正对齿中心的固定点，齿谷之间用等分圆周补齐。
    # 轴孔的上下环共用相同的角度，螺旋只作用于外齿。
    per = 12 if quality=='fine' else 6
    m = teeth*per
    count((steps+1)*n+2*m,6,50000,'齿轮总点数')
    count((steps+2)*n+3*m,6,50000,'齿轮总面数')
    phase = np.arange(m)*(2*pi/m)
    bore_xy = .5*bore*np.column_stack((np.cos(phase),np.sin(phase)))
    levels = []
    faces = []
    for i in range(steps+1):
        z = i/steps-.5
        a = (.5-abs(z) if herringbone else z)*twist
        rot = np.array([[cos(a),sin(a)],[-sin(a),cos(a)]])
        levels.append(np.column_stack([rim@rot,np.full(n,z*depth)]))
        low = n*i
        if i<steps:
            for j in range(n):
                p,q = low+j,low+(j+1)%n
                faces.append([p,q,q+n,p+n])
            if i>0:
                continue
        start = len(faces)
        shaft = (steps+1)*n + (m if i else 0)
        for j in range(teeth):
            valley = j*len(tooth)
            pivot = j*per+round(a*m/(2*pi))
            for k in range(valley,valley+len(tooth)):
                faces.append([low+k,low+(k+1)%n,shaft+pivot%m])
            for k in range(pivot-per,pivot):
                faces.append([low+valley,shaft+(k+1)%m,shaft+k%m])
        if not i:
            faces[start:] = [face[::-1] for face in faces[start:]]
    for z in (-depth/2,depth/2):
        levels.append(np.column_stack([bore_xy,np.full(m,z)]))
    for j in range(m):
        p,q = (steps+1)*n+j,(steps+1)*n+(j+1)%m
        faces.append([p,p+m,q+m,q])
    vertices = np.vstack(levels)
    caps = np.array([face for face in faces if len(face)==3])
    a,b,c = vertices[caps].transpose(1,0,2)
    if np.any(np.cross(b-a,c-a)[:,2]*np.sign(a[:,2])<=1.e-12):
        raise ValueError('齿面与轴孔相交，请减小孔径或调整变位')
    return vertices,faces,dict(pitch_radius_1=pitch,root_radius=root,outer_radius=outer,
                 helical_deg=helical_deg,twist_deg=degrees(twist)/repeats,herringbone=herringbone,
                 helical_steps=helical_steps,profile_shift1=shift)

