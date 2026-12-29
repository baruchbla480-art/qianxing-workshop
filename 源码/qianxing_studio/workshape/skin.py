"""BOSL2 skin.scad 的轮廓对应、逐段放样与路径扫掠适配。见 BOSL2-BSD.txt。
使用共享顶点索引，变点数接缝不会另铺重合三角形。每组顶点只追加一次。
"""
import math
import numpy as np

_VALID = ('direct', 'reindex', 'distance', 'fast_distance', 'tangent')
_LIMIT = 50000


def _sample(ring, n, sampling):
    if n == len(ring):
        return ring,np.arange(n)
    # BOSL2 paths.scad subdivide_path / _sum_preserving_round。逐边传递余差，
    # 等价于先累计再取整并做差。保住原角点，等长边不靠微小浮点差异争抢余点。
    delta = np.roll(ring, -1, axis=0) - ring
    extra = n-len(ring)
    if sampling == 'segment':
        k = np.arange(1,len(ring)+1,dtype=np.int64)
        rounded = (2*k*extra+len(ring))//(2*len(ring))
    else:
        length = np.cumsum(np.linalg.norm(delta,axis=1))
        quota = length*(extra/length[-1])
        # 坐标相减和周长累计在半格处可能把同一轮廓舍到两侧。误差随
        # 坐标精度、边数和单位长度上的插点数传播，半格附近统一向上取整。
        epsilon = np.finfo(float).eps
        error = 8*extra*len(ring)*epsilon*(1+np.max(np.abs(ring))/length[-1])
        rounded = np.floor(quota+.5+min(error,.25)).astype(int)
    parts = 1+np.diff(rounded,prepend=0)
    i = np.repeat(np.arange(len(ring)), parts)
    starts = np.cumsum(parts)-parts
    t = (np.arange(n)-starts[i]) / parts[i]
    return ring[i]+delta[i]*t[:, None],starts


def _subdivide_pair(pair, starts_a, starts_b, n_a, n_b):
    """BOSL2 skin.scad 500–522。先在原轮廓配对，再对相邻配对线之间的两条边细分。"""
    a,b = starts_a[pair[0]],starts_b[pair[1]]
    # 若连线在一端汇聚，该端的步数为零，始终复用原有顶点。
    da = (np.roll(a,-1)-a)%n_a
    db = (np.roll(b,-1)-b)%n_b
    count = np.maximum(da,db)
    if not np.all(count):
        raise ValueError('截面对应中有重复连线')
    # 通常两边均为 refine 步或零步。共用截面被相邻 direct/reindex 补点时，
    # 按较密侧铺段，较疏侧共享索引，保住两侧全部顶点且不在过渡处增缝。
    row = np.repeat(np.arange(len(a)),count)
    step = np.arange(len(row))-(np.cumsum(count)-count)[row]
    def expand(base,advance):
        return base[row]+step*advance[row]//count[row]
    return expand(a,da),expand(b,db)


def _distance(a, b, rotate):
    # 与 skin 的 _dp_distance_row 同一递推。每行对前缀和使用累计最小值，
    # 保留每格的最短路径方向，末格才计首连线，闭合点只计一次。
    if rotate and len(a)>len(b):
        j,i = _distance(b,a,True)
        return i,j
    m,n = len(a),len(b)
    trials = n if rotate else 1
    if m*n*trials>80_000_000 or m*n>4_000_000:
        raise ValueError('最短连线求解过大，请降低 refine，指定 fast_distance 固定起点或改用 reindex')
    weights = np.linalg.norm(a[:,None,:]-b,axis=-1)
    best = math.inf
    trace = np.empty((m+1,n+1),np.uint8)
    trace[0,:] = 1
    trace[:,0] = 2
    for start in range(trials):
        idx = (np.arange(n+1)+start)%n
        prev = np.r_[0.,weights[0,idx[1:]].cumsum()]
        for i in range(1,m+1):
            cost = weights[i%m,idx]
            prefix = cost.cumsum()
            diag = np.r_[math.inf,prev[:-1]]
            base = np.minimum(diag,prev)
            row = prefix+np.minimum.accumulate(base-np.r_[0.,prefix[:-1]])
            if row.min()>best:
                break
            left = row[:-1]
            trace[i,1:] = np.where(diag[1:]<=np.minimum(left,prev[1:])+1e-12,0,
                                   np.where(left<=prev[1:],1,2))
            prev = row
        else:
            if prev[-1]>=best:
                continue
            best = prev[-1]
            path = []
            i,j = m,n
            while i or j:
                step = trace[i,j]
                i -= int(step!=1)
                j -= int(step!=2)
                path.append((i%m,(j+start)%n))
            pairs = np.array(path[::-1],int)
    return pairs.T


def _centroid(ring):
    # BOSL2 geometry.scad _polygon_centroid。以首点为局部原点，避免远离原点时
    # 大坐标相消。沿统一法线投影，各扇形三角保留面积符号，凹部会正确抵消。
    local = np.asarray(ring,dtype=float)-ring[0]
    crosses = np.cross(local[1:-1],local[2:])
    area = crosses.sum(axis=0)
    norm = np.linalg.norm(area)
    if norm <= 1.e-9:
        raise ValueError('相切截面有向面积为零，请检查共线、重合或自交')
    normal = area/norm
    if np.max(np.abs(local@normal)) > 1.e-9:
        raise ValueError('相切截面的所有顶点必须在同一平面上')
    weights = crosses@normal
    return ring[0]+weights@(local[1:-1]+local[2:])/(3*weights.sum())


def _tangent(a,b):
    # 取大环曲线相对于小环每条边张成的平面，比较切线正负号交界。
    if len(a)>len(b):
        j,i = _tangent(b,a)
        return i,j
    if len(a)*len(b)>15_000_000:
        raise ValueError('相切求解过大，请降低截面细分')
    offset = _centroid(a)-_centroid(b)
    curve = np.roll(b,-1,axis=0)-b
    cuts = []
    for start,end in zip(a,np.roll(a,-1,axis=0)):
        edge = end-start
        normal = np.cross(edge,b-start)
        signs = np.sign(np.einsum('ij,ij->i',normal,curve))
        choices = np.flatnonzero(signs!=np.roll(signs,-1))
        if not len(choices):
            raise ValueError('截面无法相切，请检查截面共面、反向或重合')
        distances = np.linalg.norm(np.cross(edge,b[choices]+offset-start),axis=1)
        cuts.append(choices[distances.argmin()])
    counts = (cuts-np.roll(cuts,1))%len(b)
    if counts.sum()!=len(b) or not np.all(counts):
        raise ValueError('相切对应不唯一，请给密环增加采样点，或对凹轮廓改用 distance')
    return np.repeat(np.arange(len(a)),counts), (np.arange(len(b))+cuts[-1]+1)%len(b)


def _match(a,b,how):
    if how in ('distance','fast_distance'):
        return _distance(a,b,how=='distance')
    if how=='tangent':
        return _tangent(a,b)
    indices = np.arange(len(a))
    if how=='direct':
        return indices,indices
    if len(a)**2>80_000_000:
        raise ValueError('重新对齐计算量过大，请降低截面细分或改用 direct')
    costs = np.array([np.linalg.norm(a-b[(indices+s)%len(b)],axis=1).sum() for s in indices])
    # 等价起点取原序中第一个。只合并可能由坐标舍入和距离求和产生的误差。
    error = 16*len(a)*np.finfo(float).eps*max(np.max(np.abs(a)),np.max(np.abs(b)))
    shift = np.flatnonzero(costs<=costs.min()+error)[0]
    return indices,(indices+shift)%len(a)


def _side(faces, low, high):
    for a,b,c,d in zip(low,np.roll(low,-1),np.roll(high,-1),high):
        # 两端分别按本环索引合并。一对多只在瘦端折成三角。
        face = list(dict.fromkeys((int(a),int(b),int(c),int(d))))
        if len(face)<3:
            raise ValueError('截面配对生成了零面积侧面')
        faces.append(face)


def _cap(ring,indices,starts,reverse=False):
    # 让 Blender 和网格校验都能从非共线的 3 点开始解析多边形。
    a = np.roll(ring,-1,axis=0)-ring
    turns = np.linalg.norm(np.cross(a,np.roll(a,-1,axis=0)),axis=1)
    # 新补的点必在原边内，即便平移到大坐标后叉积不再严格为零。
    corners = np.zeros(len(ring),bool)
    corners[starts-1] = True
    lengths = np.linalg.norm(a,axis=1)
    error = 8*np.finfo(float).eps*np.max(np.abs(ring))*(lengths+np.roll(lengths,-1))
    valid = np.flatnonzero(corners & (turns>np.maximum(1e-12,error)))
    if not len(valid):
        raise ValueError('端面没有面积')
    start = int(valid[0])
    if reverse:
        start = (start+2)%len(ring)
        return indices[(start-np.arange(len(ring)))%len(ring)].tolist()
    return np.roll(indices,-start).tolist()


def _specified(a,b,split):
    # BOSL2 skin.scad associate_vertices。支持在点数减少时反向指定，
    # 相同点的多条连线共用原顶点，避免导入 Blender 后出现重合顶点。
    if len(a)>len(b):
        right,left = _specified(b,a,split)
        return left,right
    if type(split) is int:
        split = [split]
    n = len(a)
    if (not isinstance(split,list) or n+len(split)!=len(b) or
            any(type(i)!=int or i<0 or i>=n for i in split)):
        raise ValueError(f'顶点对应有误。应给 {len(b)-n} 个分叉点，序号范围 0 到 {n-1}')
    return np.repeat(np.arange(n),np.bincount(split,minlength=n)+1),np.arange(len(b))


def _tangents(rings,pairs,closed,scale):
    # 一对多的接点取两侧对应点的平均位置计算切向，同一截面两侧保持一阶连续。
    backward,forward = {},{}
    def mean(indices,positions,n):
        total = np.zeros((n,3))
        np.add.at(total,indices,positions)
        return total/np.bincount(indices,minlength=n)[:,None]
    for i,(left,right) in enumerate(pairs):
        j = (i+1)%len(rings)
        forward[i] = mean(left,rings[j][right],len(rings[i]))
        backward[j] = mean(right,rings[i][left],len(rings[j]))
    return [(forward[i]-backward[i])*(.5*scale) if closed or i not in (0,len(rings)-1)
            else (forward[i]-r)*scale if i==0 else (r-backward[i])*scale for i,r in enumerate(rings)]


def loft(sections,cap=True,method='direct',sampling=None,refine=1,slices=0,closed=False,
         split=None,interpolation='linear',tension=0,caps=None):
    from .forms import points,count
    if not isinstance(sections,(tuple,list,np.ndarray)) or type(closed)!=bool or len(sections)<(3 if closed else 2):
        raise ValueError('放样需要至少两圈，首尾闭合需要至少三圈')
    n = len(sections)
    refine = refine if isinstance(refine,list) else [refine]*n
    if len(refine)!=n:
        raise ValueError('refine 请按每圈指定，共 '+str(n)+' 圈')
    for factor in refine:
        count(factor,1,256,'截面细分倍数')
    count(sum(len(r)*k for r,k in zip(sections,refine)),6,_LIMIT,'放样总点数')
    if sampling not in (None,'length','segment'):
        raise ValueError('采样方法应为 length 或 segment')
    spans = n if closed else n-1
    methods = method if isinstance(method,list) else [method]*spans
    extra = slices if isinstance(slices,list) else [slices]*spans
    if len(methods)!=spans or len(extra)!=spans or any(how not in _VALID for how in methods):
        raise ValueError('method 和 slices 请按每段指定，共 '+str(spans)+' 段')
    if caps is None:
        caps = [cap,cap] if not closed else [False,False]
    elif type(caps)==bool:
        caps = [caps,caps]
    if not isinstance(caps,list) or len(caps)!=2 or any(type(v)!=bool for v in caps) or (closed and any(caps)):
        raise ValueError('caps 按首末两端指定开关，闭合放样无端盖')
    if (interpolation not in ('linear','cubic') or type(tension) not in (int,float)
            or not 0<=tension<=1 or (tension and interpolation!='cubic')):
        raise ValueError('插值用 linear 或 cubic，平滑张力 tension 需在 0 到 1 之间')
    if split is not None:
        if not isinstance(split,list) or len(split)!=spans or method!='direct':
            raise ValueError('手定对应请逐段给 split，不与自动重排同时使用')
        methods = ['manual']*spans
        sampling = 'segment'
    rings = [points(section,'三维截面',3) for section in sections]
    for ring in rings:
        if np.any(np.linalg.norm(ring-np.roll(ring,1,axis=0),axis=1)<1e-7):
            raise ValueError('轮廓有重复相邻点，首尾不必重复')
    # 共用截面的两段必须使用同一套采样。相邻等点匹配段共用该组的最大采样数。
    size = [len(r)*k for r,k in zip(rings,refine)]
    paired = {}
    for i,mode in enumerate(methods):
        if mode in ('direct','reindex'):
            continue
        j = (i+1)%n
        if refine[i]!=refine[j]:
            raise ValueError(f'{mode} 两端细分倍数必须相同，请检查第 {i+1} 和 {j+1} 圈')
        a,b = rings[i],rings[j]
        paired[i] = _specified(a,b,split[i]) if mode=='manual' else _match(a,b,mode)
    if sampling is None:
        sampling = 'segment' if paired else 'length'
    start = next(((i+1)%n for i,m in enumerate(methods) if m not in ('direct','reindex')),0) if closed else 0
    group = [start]
    for i in range(start,start+spans+1):
        if i<start+spans and methods[i%n] in ('direct','reindex'):
            group.append((i+1)%n)
        else:
            maximum = max(size[j] for j in group)
            for j in group:
                size[j] = maximum
            group = [(i+1)%n]
    count(sum(size),6,_LIMIT,'补点后总点数')
    sampled = [_sample(r,k,sampling) for r,k in zip(rings,size)]
    rings,starts = zip(*sampled)
    pairs = []
    for i,mode in enumerate(methods):
        j = (i+1)%n
        if i in paired:
            pairs.append(_subdivide_pair(paired[i],starts[i],starts[j],size[i],size[j]))
        else:
            pairs.append(_match(rings[i],rings[j],mode))
    if interpolation=='cubic':
        tangent = _tangents(rings,pairs,closed,1-tension)
    vertices = list(rings)
    offsets = np.cumsum([0]+size)
    ids = [np.arange(offsets[i],offsets[i+1]) for i in range(n)]
    total = int(offsets[-1])
    faces = []
    for i,(mode,steps) in enumerate(zip(methods,extra)):
        count(steps,0,1024,'段内加层数')
        j = (i+1)%n
        left,right = pairs[i]
        low,high = ids[i][left],ids[j][right]
        count(total+steps*len(low),6,_LIMIT,'加层后总点数')
        for step in range(1,steps+1):
            t = step/(steps+1)
            a,b = rings[i][left],rings[j][right]
            if interpolation=='cubic':
                t2 = t*t
                u = t2*(3-2*t)
                vertices.append((1-u)*a+u*b+t*(1-t)**2*tangent[i][left]-t2*(1-t)*tangent[j][right])
            else:
                vertices.append((1-t)*a+t*b)
            mid = np.arange(total,total+len(low))
            total += len(low)
            _side(faces,low,mid)
            low = mid
        _side(faces,low,high)
    if caps[0]:
        faces.append(_cap(rings[0],ids[0],starts[0],True))
    if caps[1]:
        faces.append(_cap(rings[-1],ids[-1],starts[-1]))
    return np.vstack(vertices),faces


def _transport(up,a,b):
    # Rodrigues 最短弧转动，在转弯处保持截面方向连续。
    axis = np.cross(a,b)
    c = max(-1.,min(1.,float(a@b)))
    if 1+c<1e-9:
        raise ValueError('扫掠路径存在折返尖点，请在拐角增加过渡')
    out = up+np.cross(axis,up)+np.cross(axis,np.cross(axis,up))/(1+c)
    out -= b*(b@out)
    return out/np.linalg.norm(out)


def sweep(profile,path,cap=True,twist=0,end_scale=1,up_hint=None,closed=False,slices=None):
    from .forms import numeric,count
    if type(closed)!=bool or len(path)<(3 if closed else 2):
        raise ValueError('闭合路径至少需要三个控制点')
    scale = numeric(end_scale,'末端截面缩放')
    if scale.shape not in [(),(2,)] or np.any(scale<=0):
        raise ValueError('末端截面缩放应为正数或两个正数')
    angle = math.radians(float(numeric(twist,'扫掠扭转角',())))
    if closed and (np.any(scale!=1) or abs(math.remainder(angle,2*math.pi))>1.e-8):
        raise ValueError('闭合路径的末端缩放应为 1，扭转角应为整圈')
    delta = np.diff(np.vstack([path,path[0]]) if closed else path,axis=0)
    lengths = np.linalg.norm(delta,axis=1)
    if lengths.min()<1.e-7:
        raise ValueError('扫掠路径首尾不必重复')
    t = delta/lengths[:,None]
    tangent = t+np.roll(t,1,axis=0) if closed else np.vstack((t[0],t[:-1]+t[1:],t[-1]))
    norms = np.linalg.norm(tangent,axis=1)
    if np.min(norms)<1.e-7:
        raise ValueError('路径有原路折回的尖点')
    tangent /= norms[:,None]
    d = tangent[0]
    up = numeric(up_hint if up_hint is not None else [0,0,1],'截面上方',(3,))
    up = up-d*(up@d)
    if np.linalg.norm(up)<1e-8:
        if up_hint is not None:
            raise ValueError('截面上方不能为空或与起始路径平行')
        up = np.array([1.,0.,0.])-d*d[0]
    frames = [up/np.linalg.norm(up)]
    for a,b in zip(tangent,tangent[1:]):
        frames.append(_transport(frames[-1],a,b))
    if closed:
        end = _transport(frames[-1],tangent[-1],tangent[0])
        angle += math.atan2(np.cross(end,frames[0])@d,end@frames[0])
    # 参考 OpenSCAD linear_extrude 的逐层旋转。只在端环之间直插顶点会丢掉整圈扭转。
    # 保留工坊的角度方向与 loft 的 slices 约定，每段填写额外插入几圈。
    spans=len(lengths)
    fractions=lengths/lengths.sum()
    if slices is None:
        # 原有小角度保持原控制环。超过直角的跨度按每 30° 一段估算。
        extra=[math.ceil(turn/(math.pi/6))-1 if turn>math.pi/2 else 0
               for turn in abs(angle)*fractions]
    else:
        extra=slices if isinstance(slices,list) else [slices]*spans
        if len(extra)!=spans:
            raise ValueError('slices 请按扫掠路径逐段指定，共 '+str(spans)+' 段')
    for steps in extra:count(steps,0,1024,'扫掠段内加层数')
    count((len(path)+sum(extra))*len(profile),6,_LIMIT,'扫掠加层后总点数')
    sections = []
    def section(t,point,dirn,y):
        x = np.cross(y,dirn)
        co,si = math.cos(angle*t),math.sin(angle*t)
        plane = np.stack([co*x+si*y,-si*x+co*y])
        sections.append(point+(profile*(1+t*(scale-1)))@plane)
    for i,(t,point,dirn,y) in enumerate(zip(np.r_[0.,lengths.cumsum()]/lengths.sum(),path,tangent,frames)):
        section(t,point,dirn,y)
        if i==spans or not extra[i]:continue
        # 中间层沿原边插入。保持每个原拐点的切向和朝上方向，闭合段复用第一圈。
        j=(i+1)%len(path)
        for k in range(1,extra[i]+1):
            u=k/(extra[i]+1)
            direction=(1-u)*dirn+u*tangent[j]
            direction/=np.linalg.norm(direction)
            section(t+u*fractions[i],point+u*delta[i],direction,_transport(y,dirn,direction))
    return loft(sections,cap=cap,closed=closed)

