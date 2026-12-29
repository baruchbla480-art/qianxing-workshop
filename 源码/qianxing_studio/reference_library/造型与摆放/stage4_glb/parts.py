"""把有几何证据的盒、对称棱柱和棱台分成实体。无匹配即停止，保留原稿。"""
from __future__ import annotations

from collections import Counter
from itertools import combinations, product
import numpy as np

from stage4_car.simplify import simplify_mesh
from .regions import code, raster_plan, islands
from .source import require, surfaces

BOX, PRISM, CYLINDER = 10009001, 20001925, 10009008
THIN = .0001
X,Y,Z = np.eye(3)
LENGTH = np.linalg.norm
TOL = 2.e-7


def unit(v):
    d = LENGTH(v)
    require(d > 1.e-8,'存在退化轴')
    return v/d


def match(a,b):
    d = LENGTH(a[:,None,:] - b[None,:,:],axis=2)
    return max(d.min(0).max(),d.min(1).max()) < TOL


def oriented_box(v):
    require(len(v)==8,'不是盒状角点')
    origin = v[0]
    for a,b,c in combinations(v[1:]-origin,3):
        axes = np.stack((a,b,c),axis=1)
        normalized = axes/LENGTH(axes,axis=0)
        if np.max(abs(normalized.T @ normalized - np.eye(3))) > 2.e-6:
            continue
        corners = origin+np.array(list(product((0,1),repeat=3))) @ axes.T
        if match(corners,v):
            return v.mean(0),axes
    raise ValueError('八个点不能组成正交盒，不能用包围盒抹去形状')


def check_solid(points,faces):
    v,ids = np.unique(points,axis=0,return_inverse=True)
    tri = ids.reshape(-1)[faces]
    edges = Counter(tuple(sorted((int(i),int(j)))) for f in tri for i,j in zip(f,np.roll(f,1)))
    require(set(edges.values()) == {2} and len(v)-len(edges)+len(faces) == 2,
            '几何有开缝、孔洞或非流形，不能直接实体化')
    a,b,c = v[tri].transpose(1,0,2)
    normal = np.cross(b-a,c-a)
    normal /= LENGTH(normal,axis=1,keepdims=True)
    d = np.einsum('ik,ijk->ij',normal,v[None,:,:]-a[:,None,:])
    require((d.min(1) >= -TOL).all() or (d.max(1) <= TOL).all(),'几何不是一致绕序的凸体')
    return v


def section(v):
    """只接受两端沿 Y 对齐、端面中心可设置为网格扇心的凸体。"""
    ys = np.unique(v[:,1])
    require(len(ys)==2,'缺少两层水平端面')
    ends = []
    for y in ys:
        q = v[v[:,1] == y]
        center = q.mean(0)
        q = q[LENGTH(q-center,axis=1)>TOL]
        theta = np.arctan2(q[:,2]-center[2],q[:,0]-center[0])
        ends.append(q[theta.argsort()])
    low, high = ends
    require(len(low) == len(high) and len(low)>=4,'棱台两端不匹配')
    return low, high


def plate_frame(s):
    """从原始 UV 反算 3D 坐标，只接受两片满幅、共面、无翻折的矩形。"""
    uv = s.uv
    require(uv is not None and len(s.f)==2 and s.rgb.ndim==3,'要求一张由两片构成的独立徽记')
    q = np.array([[0,0],[1,0],[0,1],[1,1]])
    require(np.all(np.isin(uv,[0.,1.])) and len(np.unique(uv,axis=0))==4,'贴图不是满幅 UV')
    t = uv[s.f]
    v = np.array([s.v[np.flatnonzero((uv==p).all(axis=1))[0]] for p in q])
    u0,v0 = v[1]-v[0],v[2]-v[0]
    require(abs(unit(u0) @ unit(v0)) < 1.e-6 and
            LENGTH(v[0]+uv[:,0,None]*u0+uv[:,1,None]*v0-s.v,axis=-1).max()<TOL,
            'UV 不连续或存在扭曲，不跨缝合并')
    a,b = t[:,1]-t[:,0],t[:,2]-t[:,0]
    winding = a[:,0]*b[:,1]-a[:,1]*b[:,0]
    common = np.array(list(set(map(tuple,t[0])) & set(map(tuple,t[1]))))
    require(winding[0]==winding[1]!=0 and len(common)==2 and
            np.all(abs(common[0]-common[1])==1),'UV 有重复覆盖或漏片')
    # project_yup 对 x 做了一次反射，故绕序也要翻转。
    normal = unit(np.cross(u0,v0)) * -winding[0]
    return v[0],u0,v0,normal


class Elements:
    def __init__(self,s):
        self.s = s
        self.rows = []
        self.ink = int(code(s.rgb)) if s.rgb.ndim == 1 else None
        self.region = None

    def _add(self,kind,point,axes):
        a = np.array(axes,dtype=float).T
        norm = a / LENGTH(a,axis=0)
        require(np.max(abs(norm.T @ norm - np.eye(3))) <= 2.e-6,'非正交构件不得近似为盒或棱柱')
        if np.linalg.det(a)<0:
            a[:,0] *= -1  # 盒中心或棱柱厚度轴对称，翻转不改变形状。
        wm = np.eye(4)
        wm[:3,:3],wm[:3,3] = a,point
        tag = f'node{self.s.node:02}.primitive{self.s.index:02}'
        row = {'owner_id':tag,'part_id':f'{tag}.{len(self.rows):03}',
               'source_part':tag, 'source_uid':tag, 'protected':True,
               'kind':'native' if kind==PRISM else 'primitive','prefab_id':kind,
               'collision':{'is_active':True,'penetrable':False},
               'appearance':{'color':f'#{self.ink:06X}','opacity':100.,'blend_mode':6700},
               'world_matrix':wm.tolist()}
        if self.region is not None:
            row['uv_rect_px'] = self.region
        self.rows.append(row)

    def rect(self,center,a,b,c):
        self._add(BOX,center,[a,b,c])

    def wedge(self,p,a,b,thick):
        # 使用原生三棱柱的实际长度，枢轴在厚度中面。X 朝厚度，直角边 +Y 和 -Z。
        self._add(PRISM,p,[thick/.1,a/1.3,-b/2.7])

    def cap(self,q,y,height):
        """按真实 z 分带，带内中段填矩形，两边填直角三棱柱。"""
        bands = []
        for z in sorted(np.unique(q[:,2])):
            if bands and abs(bands[-1][0]-z)<TOL:
                continue
            xs = q[abs(q[:,2]-z)<TOL,0]
            require(len(xs)<=2, '端面不是凸多边形')
            bands.append((z,xs.min(),xs.max()))
        for (z0,l0,h0),(z1,l1,h1) in zip(bands,bands[1:]):
            left,right = max(l0,l1),min(h0,h1)
            require(left <= right+TOL,'截带不规则')
            if right-left>TOL:
                self.rect(np.array([(left+right)/2,y,(z0+z1)/2]),X*(right-left),Y*height,Z*(z1-z0))
            for u0,u1,u in [(l0,l1,left),(h0,h1,right)]:
                if abs(u0-u1) <= TOL:
                    continue
                z,other,x = (z1,z0,u1) if abs(u-u0)<TOL else (z0,z1,u0)
                self.wedge(np.array([u,y,z]),X*(x-u),Z*(other-z),Y*height)

    def solid(self,v,*,round_base=False):
        if len(v)==8:
            center,a = oriented_box(v)
            self.rect(center,*a.T)
            return '八角点正交盒'
        b,t = section(v)
        y0,y1 = b[0,1],t[0,1]
        if match(b+Y*(y1-y0),t):
            if round_base and len(b)>=16:
                center = (b.mean(0) + t.mean(0))/2
                r = LENGTH(b-b.mean(0),axis=1)
                require(np.ptp(r)<TOL and np.ptp(LENGTH(b-np.roll(b,1,0),axis=1))<TOL,
                        '不规则多边形不能当作圆柱')
                self._add(CYLINDER,center,[X*2*r.mean(),Y*(y1-y0),Z*2*r.mean()])
                return '等半径多边形转白模圆柱'
            self.cap(b,(y0+y1)/2,y1-y0)
            return '等截面实体分带'
        # 端面厚度朝内，保存原稿曲面轮廓。保留所有接合处，不靠远景遮挡删件。
        self.cap(b,y0+THIN/2,THIN)
        self.cap(t,y1-THIN/2,THIN)
        for p,r,q,s in zip(b,np.roll(b,-1,0),t,np.roll(t,-1,0)):
            a = (p+r)/2
            d = (q+s)/2-a
            l,h = q-d,s-d
            require((l-p) @ (r-p)>0 and (r-h) @ (r-p)>0 and
                    LENGTH(unit(s-q)-unit(r-p))<2.e-6 and
                    abs(unit(d) @ unit(r-p))<2.e-6, '棱台侧面不是可分解的等腰梯形')
            thick = unit(np.cross(s-q,d))*THIN
            self.rect((q+h)/2,s-q,d,thick)
            self.wedge(l,p-l,d,thick)
            self.wedge(h,r-h,d,thick)
        return '棱台端面分带及梯形侧面'

    def badge(self,mode,protect):
        origin,u,v,n = plate_frame(self.s)
        require(n @ (-Z)>.999999,'徽记正反与当前试件不符')
        boxes,plan = raster_plan(self.s.rgb,'exact' if mode in ('vector','distant') else mode,protect)
        h,w = self.s.rgb.shape[:2]
        plan['rotated_rectangles'] = 0
        if mode in ('vector','distant'):
            # 剪掉对角线处的像素台阶，只对同一层单一连通色区尝试。
            # 原像素中心一个不变，像素内部另作加密取样，不能称作无损。
            require(abs(LENGTH(u)/w-LENGTH(v)/h)<1.e-8,'非正方形像素不拟合旋转矩形')
            yy,xx = np.indices((h,w))
            d,e = xx+yy+1,xx-yy
            rest = []
            for color,level in sorted({(c,k) for c,k,*_ in boxes}):
                group = [r for r in boxes if r[:2] == (color,level)]
                mask = np.zeros((h,w),bool)
                for _,_,x0,y0,x1,y1 in group:
                    mask[y0:y1,x0:x1] = True
                for island in islands(mask):
                    lines = [r for r in group if island[r[3],r[2]]]
                    lo,hi = float(d[island].min()-.5),float(d[island].max()+.5)
                    a,b = float(e[island].min()-.5),float(e[island].max()+.5)
                    fitted = (d > lo) & (d < hi) & (e > a) & (e < b)
                    if (len(lines)<3 or (fitted!=island).any() or (lo+a)<0 or (hi+b)>2*w
                            or (lo-b)<0 or (hi-a)>2*h):
                        rest.extend(lines)
                        continue
                    alpha,beta = (u/w+v/h)/2,(u/w-v/h)/2
                    p = origin + alpha*((lo+hi)/2) + beta*((a+b)/2)
                    self.ink = color
                    self.region = {'x+y':[lo,hi],'x-y':[a,b],'layer':level}
                    self.rect(p+n*((level-.5)*THIN),alpha*(hi-lo),beta*(b-a),n*THIN)
                    plan['rotated_rectangles'] += 1
            boxes = rest
        for self.ink,k,x0,y0,x1,y1 in boxes:
            p = origin + u*((x1+x0)/2/w) + v*((y1+y0)/2/h)
            self.region = [x0,y0,x1,y1,k]
            self.rect(p+n*((k-.5)*THIN),u*((x1-x0)/w),v*((y1-y0)/h),n*THIN)
        plan['rectangles_before_rotation'] = plan['submitted_boxes']
        plan['submitted_boxes'] = len(self.rows)
        return plan


def convert_rows(blob, mode, protect):
    """适配此类整灯，选择拆法只按几何特征。父工程可直接调用纯贴图函数。"""
    surfaces_in = surfaces(blob)
    rows,ledger = [],[]
    for s in surfaces_in:
        builder = Elements(s)
        locked = range(len(s.v)) if s.uv is not None else ()
        v,f,stats = simplify_mesh(s.v,s.f, .01,2,locked=locked,snap=False)
        info = {'instance':s.node, 'primitive':s.index, 'material':s.material, 'world':s.world.tolist(),
                'input_triangles':len(s.f),'coalesced_triangles':len(f),
                'locked_vertices':stats['locked_boundary_vertices']+stats['locked_extra_vertices'],
                'piece_estimate_if_direct':stats['pieces_before'] if s.uv is None else None,
                'piece_estimate_after_collapse':stats['pieces_after'] if s.uv is None else None,
                'max_change_mm_bound':stats['max_change_mm_bound']}
        if s.rgb.ndim == 3:
            info['method'] = 'UV 等色矩形'
            info['color_plan'] = builder.badge(mode,protect)
        else:
            require(s.uv is None,'不跨未知贴图缝减面')
            original = check_solid(s.v,s.f)
            # 折叠后未被引用的共面扇心不能成为新实体的角点。
            # 分带仍取原端面，逐点核验折叠后外缘与原顶点相符。
            points = np.unique(v[np.unique(f)],axis=0)
            if len(original)>8:
                outer = np.vstack(section(original))
                require(match(outer,points) or match(original,points),'扇心折叠改变了外缘')
            else:
                require(match(original,points),'盒角改变')
            info['method'] = builder.solid(points,round_base=mode == 'distant')
        info['rows'] = len(builder.rows)
        info['prefabs'] = dict(Counter(str(r['prefab_id']) for r in builder.rows))
        ledger.append(info)
        rows.extend(builder.rows)
    return rows, ledger
