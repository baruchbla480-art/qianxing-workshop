"""在导出副本上取控制线、共边和圆角。只处理未被另行雕刻的已登记形体。"""
from mathutils import Matrix,Vector
from mathutils.bvhtree import BVHTree

# 轴变换使用整数置换。对极细长的零件，单精度 cos(90°) 残量会被长宽比放大。
Z_TO_X=Matrix(((0,0,1,0),(0,1,0,0),(-1,0,0,0),(0,0,0,1)))
Z_TO_Y=Matrix(((1,0,0,0),(0,0,-1,0),(0,1,0,0),(0,0,0,1)))


def simplify(points,tolerance):
    """保留两端与转折。用点到线段而非无限直线的距离。"""
    ids={0,len(points)-1}
    stack=[(0,len(points)-1)]
    while stack:
        a,b=stack.pop()
        if b<=a+1:continue
        start=points[a];d=points[b]-start
        worst=0.;split=None
        for i in range(a+1,b):
            v=points[i]-start
            t=max(0,min(1,v.dot(d)/d.length_squared)) if d.length_squared else 0.
            err=(v-t*d).length_squared
            if err>worst:worst,split=err,i
        if worst>tolerance*tolerance:
            ids.add(split)
            stack.extend(((a,split),(split,b)))
    return sorted(ids)


def arch_ids(n,lod):
    if n!=45:raise ValueError('轮眉控制线的接点数已变。')
    count=10 if lod=='light' else 16
    return [0,1]+[2+round(i*40/count) for i in range(count+1)]+[43,44]


def shell_ids(points,n,m,lod):
    return simplify(points[0::m],.0044 if lod=='light' else .0019)


def shell_surface(v,n,m,lod):
    """腰线较直，不沿它复制每一个轮拱点。上下曲线可各自保留转折。"""
    columns=[0,2,4,5,8,10] if lod=='light' else [0,1,2,3,4,5,7,9,10]
    lines=[[v[i*m] for i in shell_ids(v,n,m,lod)]]
    for col in columns[1:]:
        line=v[col::m]
        tolerance=(.0023 if col<=5 else .0045) if lod!='light' else (.006 if col<=5 else .010)
        ids=simplify(line,tolerance)
        lines.append([line[i] for i in ids])
    return _surface(lines,axis=1,outward=1 if v[0].y>0 else -1)


def trim_paths(items,eligible,lod):
    """在已取样的侧围上贴合门缝和细线。手改、受保护及独立挪位的部件不参与。"""
    projected={}
    for suffix,direction in (('l',-1),('r',1)):
        shell='shell.'+suffix
        if not eligible(shell):continue
        obj=items[shell]
        pts=[v.co.copy() for v in obj.data.vertices]
        verts,faces=shell_surface(pts,len(pts)//11,11,lod)
        bvh=BVHTree.FromPolygons(verts,faces,all_triangles=True)
        for group in ('door.gap.','door.rear.','belt.blade.','belt.inlay.'):
            k=group+suffix
            if k not in items or not eligible(k) or items[k].matrix_world!=obj.matrix_world:continue
            curve=items[k].data
            fitted=[]
            controls=[Vector(control.co[:3]) for control in curve.splines[0].points]
            if group.startswith('door.'):
                # 车门上缘绕过圆肩，原控制线在此处的点距很大。沿纵剖面补点以免割入车身。
                path=[]
                for a,b in zip(controls,controls[1:]):
                    steps=max(1,round((a-b).length/.007))
                    path.extend(a.lerp(b,i/steps) for i in range(steps))
                controls=path+[controls[-1]]
            for p in controls:
                loc,normal,_,distance=bvh.find_nearest(p,.035)
                if loc is None:
                    fitted.append(p)
                    continue
                # 避免棱边附近朝向翻转。圆管稍吃进板面，另一半能露出来。
                if normal.y*direction<0:normal.negate()
                fitted.append(loc+normal*(curve.bevel_depth*.4))
            projected[k]=fitted
    return projected


def wire_ids(k,p,closed,lod):
    if k.startswith('arch.') and k.endswith('.trim'):return arch_ids(len(p),lod)
    if k=='hatch.edge':
        pts=p+[p[0]]
        return simplify(pts,.005 if lod=='light' else .0018)[:-1]
    if closed:
        count=min(len(p),12 if lod=='light' else 20)
        return [round(i*len(p)/count) for i in range(count)]
    if k.startswith('door.'):return simplify(p,.0013 if lod=='light' else .00085)
    eps=.0015
    if k.startswith(('bonnet.','deck.','belt.inlay.','door.gap.','door.rear.')):eps=.00095
    if k.startswith('roof.') and lod=='roof':eps=.0004
    if k.startswith('post.') and k.count('.')==3:return [0,4,8,12,16]
    return simplify(p,eps*(2.6 if lod=='light' else 1))


def centered(w,size,at=(0.,0.,0.)):
    return w@Matrix.Translation(at)@Matrix.Diagonal((*size,1.))


def round_panel(w,dims,corner):
    """厚度沿 X 的圆角板。相交的两平面错开不到 1 mm，避免闪烁。"""
    d,u,v=dims
    r=min(corner,u*.5,v*.5)
    if r<.009:
        yield 'box',centered(w,dims)
        return
    if r>.393*min(u,v):r=.5*min(u,v)
    a,b=u-2*r,v-2*r
    inset=min(.00085,d*.065)
    if a>.001:yield 'box',centered(w,(d,a,v))
    if b>.001:yield 'box',centered(w,(d-inset if a>.001 else d,u,b))
    if a<.001 and b<.001:inset=0
    axis=Z_TO_X
    for y in ((-a/2,a/2) if a>.001 else (0.,)):
        for z in ((-b/2,b/2) if b>.001 else (0.,)):
            yield 'cylinder',centered(w,(d-2*inset,2*r,2*r),(0,y,z))@axis


def bolster(w,dims,axis):
    """以椭圆截面的柱和两个半球保留头枕、细长保险杠的端部曲率。"""
    r=min(.45*dims[axis],min(dims)*.5)
    size=list(dims)
    size[axis]-=2*r
    orient=(Z_TO_X,Z_TO_Y,Matrix.Identity(4))[axis]
    yield 'cylinder',centered(w,size)@orient
    for sign in (-1,1):
        offset=[0.]*3
        offset[axis]=sign*size[axis]*.5
        cap=list(dims)
        cap[axis]=r*2
        yield 'sphere',centered(w,cap,offset)


def rigid(k,typ,w,guide,lod):
    size=guide['size']
    if typ=='cylinder':
        if k.startswith('mirror.case.') or k=='inside.knob':
            yield 'sphere',centered(w,size)
        else:yield 'cylinder',centered(w,size)
        return
    if typ=='panel' and (lod!='light' or k in ('nose.surround','nose.intake','hatch.skin') or k.startswith('lamp.')):
        yield from round_panel(w,size,guide['r'])
    elif k.endswith('.bumper') or k.endswith('.buffer') or (k.startswith('seat.') and k.endswith('.head')):
        yield from bolster(w,size,1)
    elif '.guard.' in k:
        yield from bolster(w,size,2)
    elif '.return.' in k or (k.startswith('door.grip.') and k.endswith('.bar')):
        yield from bolster(w,size,0)
    elif k.startswith('seat.') and k.endswith(('.back','.base')):
        yield from round_panel(w,size,.076)
    else:yield 'box',centered(w,size)


def _cross_section(rows,x):
    # 顺序可以是从车尾向前。输入是登记过的米制控制点。
    i=next((i for i in range(len(rows)-1)
        if (rows[i][0].x-x)*(rows[i+1][0].x-x)<=0),None)
    if i is None:raise ValueError('共边超出了盖板范围。')
    a,b=rows[i:i+2]
    t=(x-a[0].x)/(b[0].x-a[0].x)
    return [p.lerp(q,t) for p,q in zip(a,b)]


def _lateral(row,t):
    u=(1+t)*.5*(len(row)-1)
    j=min(int(u),len(row)-2)
    return row[j].lerp(row[j+1],u-j)


def _surface(lines,axis=2,outward=1):
    # 盖面朝上。多条纵向线允许各有不同的点数。
    points=[];faces=[]
    def emit(a,b,c):
        z=(points[b]-points[a]).cross(points[c]-points[a])[axis]*outward
        if abs(z)<1.e-13:raise ValueError('车身共边三角形退化。')
        faces.append((a,b,c) if z>0 else (a,c,b))
    prev=[]
    for line in lines:
        cur=list(range(len(points),len(points)+len(line)))
        points.extend(line)
        if prev:
            i=j=0
            while i+1<len(prev) or j+1<len(cur):
                # 尽量取短对角线，避免稀疏腰线上出现细长的扇形三角斑。
                if j+1>=len(cur) or (i+1<len(prev) and
                    (points[prev[i+1]]-points[cur[j]]).length_squared <=
                    (points[cur[j+1]]-points[prev[i]]).length_squared):
                    emit(prev[i],cur[j],prev[i+1]);i+=1
                else:
                    emit(prev[i],cur[j],cur[j+1]);j+=1
        prev=cur
    return points,faces


def connected_patches(items,lod,eligible):
    """把两道真实筋线镶回前盖网格，两侧与翼子板共边。任何手工改形保留原件并退出预设。"""
    result={}
    for name in ('bonnet','deck'):
        parent=name+'.skin'
        ridges=['bonnet.ridge.l','bonnet.ridge.r'] if name=='bonnet' else []
        keys=[parent,*ridges,'shell.l','shell.r']
        if not all(k in items and eligible(k) for k in keys):continue
        if any(items[k].matrix_world!=items[parent].matrix_world for k in keys):continue
        def rows(k,m):
            v=[p.co.copy() for p in items[k].data.vertices]
            if len(v)%m:raise ValueError('盖板控制网格不匹配。')
            return [v[i:i+m] for i in range(0,len(v),m)]
        sheet=rows(parent,29)
        x0,x1=sheet[0][0].x,sheet[-1][0].x
        edges=[]
        for key in ('shell.l','shell.r'):
            body=rows(key,11)
            ids=shell_ids([p for row in body for p in row],len(body),11,lod)
            part=[body[i][0] for i in ids]
            edge=[p for p in part if min(x0,x1)<p.x<max(x0,x1)]
            if x0>x1:edge.reverse()
            index=0 if key.endswith('l') else -1
            edge=[sheet[0][index],*edge,sheet[-1][index]]
            edges.append(edge)
        if not ridges:
            stations=[sheet[i] for i in ([0,6,12,18] if lod=='light' else [0,4,8,13,18])]
            lines=[[_lateral(row,t) for row in stations] for t in (-.84,-.60,-.30,0.,.30,.60,.84)]
            result[parent]=_surface([edges[0],*lines,edges[1]])
            continue
        left,right=(rows(k,11) for k in ridges)
        ids=[0,3,7,13,19,23] if lod=='light' else [0,2,4,6,9,12,15,18,21,23]
        # 筋线本体与盖板拼在同一条线上，不用上面浮一层的做法。
        stations=[sheet[0],*[_cross_section(sheet,left[i][0].x) for i in ids],sheet[-1]]
        def strip(t):
            return [_lateral(row,t) for row in stations]
        chunks=[[edges[0],strip(-.84),strip(-.68)],
                [strip(-.18),strip(0.),strip(.18)],
                [strip(.68),strip(.84),edges[1]]]
        cover=[]
        for rid,k in enumerate(ridges):
            raw=left if rid==0 else right
            columns=[0,5,10] if lod=='light' else [0,2,5,8,10]
            lines=[[raw[i][col] for i in ids] for col in columns]
            result[k]=_surface(lines)
            ends=[]
            for edge in (lines[0],lines[-1]):
                def extend(point,row):
                    return _lateral(row,point.y/row[-1].y)
                ends.append([extend(edge[0],sheet[0]),*edge,extend(edge[-1],sheet[-1])])
            chunks[rid].append(ends[0])
            chunks[rid+1].insert(0,ends[1])
            # 两个短帽接上筋线端部每一个顶点，避免立体起伏处留下缝。
            for end in (0,-1):
                cross=[col[end] for col in lines]
                a,b=ends[0][end],ends[1][end]
                fan=[a,*cross,b]
                faces=[]
                for j in range(1,len(fan)-1):
                    sign=(fan[j]-a).cross(fan[j+1]-a).z
                    faces.append((0,j,j+1) if sign>0 else (0,j+1,j))
                cover.append((fan,faces))
        pts=[];tris=[]
        for patch,faces in [*map(_surface,chunks),*cover]:
            tris.extend([tuple(i+len(pts) for i in f) for f in faces])
            pts.extend(patch)
        result[parent]=pts,tris
    return result
