# 2026-12-26 主对话从拱窗等厚真孔·石券步桥接入。使用项目内构件和独立实物核对。
"""所有测量都从真实零件的世界变换与实际顶点开始。平面投影只适用于本题的凸实体。"""
from math import sin,cos,pi,atan2
import numpy as np
from stage4.kit import geometry,world,tx
from .arch import design,local_basis,unit,end_on
TOL=2e-5

def need(ok,msg):
    if not ok:raise ValueError(msg)
def cross(a,b):return a[...,0]*b[...,1]-a[...,1]*b[...,0]
def hull(pts):
    def chain(seq):
        out=[]
        for v in seq:
            while len(out)>1 and cross(out[-1]-out[-2],v-out[-1])<=0.:out.pop()
            out.append(v)
        return out
    v=np.unique(np.round(pts,11),axis=0)  # 拱心重复点约 1e-16，先去重，叉积不用正阈值
    return np.array(chain(v)[:-1]+chain(v[::-1])[:-1])
def area(v):
    v=v-v[0]
    return .5*abs(cross(v,np.roll(v,-1,axis=0)).sum())
def contains(poly,pts,eps=TOL):
    u=np.roll(poly,-1,axis=0)-poly
    length=np.linalg.norm(u,axis=1)
    use=length>1.e-9
    u=u[use]/length[use,None]
    return (cross(u[None,:,:],np.asarray(pts)[:,None,:]-poly[None,use,:])>=-eps).all(axis=1)
def inspect(p,rows):
    outer,inner=design(p)
    w,h,r,t,s,D=p['width'],p['height'],p['rise'],p['rim'],p['sill'],p['wall_d']
    R=local_basis(p)
    xyz={a['i']:(tx(geometry(a)[0],world(a))-p['at'])@R for a in rows}
    need(len(xyz)==len(rows),'有重复编号')
    pp={i:hull(v[:,[0,2]]) for i,v in xyz.items()}
    depth={i:(float(v[:,1].min()),float(v[:,1].max())) for i,v in xyz.items()}
    owners={a['i']:a['o'] for a in rows}
    panel=p['mode']=='panel';bridge=p['mode']=='bridge'
    H=p['wall_h']-(.19 if p['mode']=='window' and p['trim'] else 0.)
    maxerr=area_delta=thickness=slip=0.;contacts=[];curves=[];tchecks=[]
    def near(a,b,tag):
        nonlocal maxerr
        diff=float(np.max(np.abs(np.asarray(a)-b)));maxerr=max(diff,maxerr)
        need(diff<TOL,tag+' 偏差 %.5f mm'%(diff*1000))
    def verify_patch(keys,outline,dep,what):
        nonlocal area_delta,slip
        need(len(keys)>0,'缺少 '+what)
        a=hull(np.array(outline))
        actual=np.vstack([pp[i] for i in keys])
        err=np.linalg.norm(a[:,None]-actual[None,:],axis=2).min(axis=1)
        near(err,0.,what+' 角点')
        near([depth[i] for i in keys],dep,what+' 厚度')
        need(contains(a,actual).all(),what+' 越界')
        err=float(abs(sum(area(pp[i]) for i in keys)-area(a)))
        area_delta=max(area_delta,err)
        need(err<max(5e-7,area(a)*6e-6),what+' 面积')
        # 每条内接边两侧的实物顶点须彼此落在对方边上，避免以一边多料抵另一边缺料。
        for key in keys:
            poly=pp[key]
            for x,y in zip(poly,np.roll(poly,-1,axis=0)):
                if np.linalg.norm(y-x)<5e-6:continue
                pts=x[None,:]+np.array([.12,.5,.88])[:,None]*(y-x)
                u=np.roll(a,-1,axis=0)-a
                dist=np.abs(cross((u/np.linalg.norm(u,axis=1)[:,None])[None,:,:],pts[:,None,:]-a[None,:,:])).min(axis=1)
                probe=pts[dist>2e-5]
                if not len(probe):continue
                best=np.full(len(probe),np.inf)
                for other in keys:
                    if other==key:continue
                    seg=pp[other];q=np.roll(seg,-1,axis=0)-seg
                    lam=((probe[:,None,:]-seg[None,:,:])*q).sum(-1)/np.maximum((q*q).sum(-1),1.e-22)
                    foot=seg+np.clip(lam,0.,1.)[:,:,None]*q
                    best=np.minimum(best,np.linalg.norm(probe[:,None,:]-foot,axis=2).min(axis=1))
                need(best.max()<TOL,what+' 内接边开缝')
                slip=max(slip,float(best.max()))
        return actual
    if panel:
        # 单独按作者角度定义和两组实测输入复算，不以造物程序输出代替参考值。
        theta=pi-np.arange(p['cuts']+2)*pi/(p['cuts']+1)
        for shape,a,b in ((outer,w/2,r),(inner,w/2-t,r-t)):
            u=np.column_stack([a*np.cos(theta),s+h+b*np.sin(theta)])
            near(shape,u,'原作弦')
    for j,(a,b,c,d) in enumerate(zip(outer,outer[1:],inner[1:],inner)):
        depth_half=D/2+(0. if panel else .06)
        keys=[i for i in pp if owners[i]=='arch.%02d'%j]
        corners=verify_patch(keys,[a,b,c,d],[-depth_half,depth_half],'拱券 %d'%j)
        wall=[i for i in pp if i.startswith('haunch.%02d.'%j)]
        wall_pts=verify_patch(wall,[a,b,[b[0],H],[a[0],H]],[-D/2,D/2],'上肩 %d'%j)
        abcd=np.array([corners[np.linalg.norm(corners-x,axis=1).argmin()] for x in (a,b,c,d)])
        contacts.extend(np.linalg.norm(abcd[:2,None]-wall_pts[None,:],axis=2).min(axis=1).tolist())
        if curves:contacts.extend(np.linalg.norm(curves[-1][[1,2]]-abcd[[0,3]],axis=1).tolist())
        curves.append(abcd)
        if not panel:
            ts=np.abs(cross(unit(abcd[1]-abcd[0]),abcd[2:]-abcd[0]))
            tchecks.extend(ts.tolist());near(ts,t,'法向厚')
        else:
            yy=-D/2+p['arch_recess'];pan=[i for i in pp if i.startswith('pane.%02d.'%j)]
            verify_patch(pan,[d,c,[c[0],inner[0,1]],[d[0],inner[0,1]]],[yy,yy+.016],'顶嵌板 %d'%j)
    near(contacts,0.,'拱肩或券石间结点')
    for sign,chord in [(-1,curves[0][[0,3]]),(1,curves[-1][[1,2]])]:
        side=pp['jamb.'+str(sign)]
        near(np.ptp(side[:,0]),t,'直框宽')
        near(side[:,1].min(),s,'拱脚底')
        tip=np.vstack([side,pp.get('scarf.'+str(sign),side)])
        near(np.linalg.norm(chord[:,None]-tip[None,:],axis=2).min(axis=1),0.,'拱脚斜接')
        wall=pp['wall.'+str(sign)]
        near(np.abs(wall[:,0]).min(),w*.5,'接墙')
    report=dict(segments=len(curves),max_vertex_error_mm=maxerr*1000,inner_joint_error_mm=slip*1000,
                max_shoulder_or_ring_seam_mm=max(contacts)*1000,max_section_delta_mm2=area_delta*1e6,
                width_m=float(max(i[1,0] for i in curves)-min(i[0,0] for i in curves)),
                sampled_arch_rise_m=float(max(i[1,1] for i in curves)-s-h),clear_span_m=w-2*t,
                wall_m=p['wall_w'],frame_depth_m=2*depth_half)
    if panel:
        near(depth['pane'][0],-D/2+p['window_recess'],'窗板进深')
        report.update(arch_recess_m=min(e[0] for k,e in depth.items() if k.startswith('pane.'))+D/2,
                      window_recess_m=depth['pane'][0]+D/2,panel=True)
        return report
    report['normal_thickness_mm']=[min(tchecks)*1000,max(tchecks)*1000]
    points=[];groups=0
    if bridge:
        for x in np.linspace(-w/2+t+.035,w/2-t-.035,81):
            for z in np.linspace(.028,np.interp(x,inner[:,0],inner[:,1])-.035,33):points.append([x,z])
        groups=1
        # 沿桥横向，在每对斜撑的下扇中测一条穿透线。
        spacing=(p['wall_w']-.42)/p['bays']
        for i in range(p['bays']):
            x=(i-(p['bays']-1)/2)*spacing
            points.append([x,p['wall_h']+.116+.27]);groups+=1
        near(pp['deck'][:,1].min(),p['wall_h'],'桥面')
        for i in (-1,1):
            near(pp['foot.'+str(i)][:,1].min(),0.,'桥墩落脚')
            near(pp['pier.top.'+str(i)][:,1].max(),p['wall_h'],'墩顶')
        need(np.mean(pp['seal'][:,0])<0.,'单端标志反向')
    else:
        lo=s+t;hi=inner[0,1]-t;b=p['bar'];n=p['cols'];m=p['rows']
        dx=(w-2*t+b)/n;dz=(hi-lo+b)/m
        for i in range(n):
            for j in range(m):
                groups+=1
                for u in np.linspace(.08,.92,7):
                    for v in np.linspace(.08,.92,7):
                        points.append([-w/2+t+i*dx+u*(dx-b),lo+j*dz+v*(dz-b)])
        for i in range(1,n):
            shape=pp['upright.%02d'%i]
            near([shape[:,1].min(),shape[:,1].max()],[lo,hi],'格条插接')
        for j in range(1,m):
            for i in range(n):
                shape=pp['rail.%02d.%02d'%(j,i)]
                near([shape[:,0].min(),shape[:,0].max()],[-w*.5+t+i*dx,-w*.5+t+(i+1)*dx-b],'横格接头')
        origin=np.array([0.,inner[0,1]-t*.44]);half=w*.5-t
        for j in range(p['fan']+1):
            groups+=1
            a=pi*(j+.5)/(p['fan']+1)
            ray=unit(np.array([half*cos(a),(r-t)*sin(a)]))
            finish,_=end_on(inner,origin,ray)
            for u in np.linspace(.42,.88,8):points.append(origin+(finish-origin)*u)
        for j in range(1,p['fan']+1):
            a=pi*j/(p['fan']+1)
            ray=unit(np.array([half*cos(a),(r-t)*sin(a)]))
            finish,_=end_on(inner,origin,ray)
            spoke=pp['spoke.%02d'%j]
            near(((spoke-origin)@ray).max(),np.linalg.norm(finish-origin)+.003,'辐条入拱')
        need('pane' not in pp,'开口意外有玻璃')
    pts=np.array(points)
    for i,poly in pp.items():
        test=np.all((pts>=poly.min(axis=0)-TOL)&(pts<=poly.max(axis=0)+TOL),axis=1)
        if test.any():
            hit=contains(poly,pts[test])
            if hit.any():raise ValueError('贯通射线被挡 '+i+' '+str(pts[test][hit][0]))
    report.update(openings=groups,through_rays=len(points),max_vertex_error_mm=maxerr*1000)
    return report
