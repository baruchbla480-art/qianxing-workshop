"""轻量外观配方。只缩减有明确远看拼法的成组部位，每项列原件和代价。"""
from __future__ import annotations

import numpy as np
from .kit import tx,world


def tier(s,rows,links,check):
    report=[]
    def can(ks):
        return ks and all(k in rows for k in ks) and check(s,[j for k in ks for j in links[k]],palette=False)
    def replace(ks,repl,kind,loss):
        if not can(ks):return
        counts=sum(len(links[k]) for k in ks)
        old={k:links[k] for k in ks}
        if set(ks)!={x for r,items in repl for x in items}:raise ValueError('远观替换漏了部位')
        for k in ks:del rows[k],links[k]
        for r,items in repl:
            dest=r['i']
            if dest in rows:raise ValueError('轻量重名 '+dest)
            rows[dest]=r;links[dest]=[j for k in items for j in old[k]]
        report.append(dict(section=kind,before=counts,after=len(repl),loss=loss))
    def spaced(ks,step,kind,loss,*,last=False):
        if not can(ks):return
        keep=ks[::step]
        if last and keep[-1]!=ks[-1]:keep.append(ks[-1])
        sets={k:[] for k in keep}
        for j,k in enumerate(ks):
            target=min(keep,key=lambda q:abs(ks.index(q)-j))
            sets[target].append(k)
        replace(ks,[(rows[k],sets[k]) for k in keep],kind,loss)
    def slabs(ks,axis,kind,loss,*,count=2,space=0.):
        if not can(ks):return
        repl=[]
        for j in range(0,len(ks),count):
            batch=ks[j:j+count]
            matrices=np.array([world(rows[k]) for k in batch])
            if any(rows[k]['k']!='box' for k in batch):return
            lengths=np.linalg.norm(matrices[:,:3,axis],axis=1)
            direction=matrices[0,:3,axis]/lengths[0]
            if not np.allclose(matrices[:,:3,[j for j in range(3) if j!=axis]],matrices[0,:3,[j for j in range(3) if j!=axis]].T,
                               atol=3.e-6,rtol=0.):return
            if len(batch)>1:
                dif=np.diff(matrices[:,:3,3],axis=0)
                if not np.allclose(dif,((lengths[:-1]+lengths[1:])*.5+space)[:,None]*direction,
                                   atol=2.e-6,rtol=0.):return
            m=matrices[0].copy()
            m[:3,3]=(matrices[0,:3,3]+matrices[-1,:3,3])*.5
            m[:3,axis]=direction*(sum(lengths)+space*(len(batch)-1))
            # 留交替色节奏。只改表面的用色与分块密度，不改支撑边界。
            base=rows[batch[(j//count)%len(batch)]]
            repl.append((dict(base,i=batch[0],m=m.ravel().tolist()),batch))
        replace(ks,repl,kind,loss)
    for key in sorted(list(rows)):
        if key.startswith('roof.wing.') and can([key]):
            parts,stats=fold_wing(rows[key])
            replace([key],[(p,[key]) for p in parts],key,'高处的连曲挑角换成六段有厚度斜板，保留翘梢和包边')
            report[-1].update(stats)
    # 山墙圆饰原本有完整深色底板，保持底板和格条。不能套给有真孔的茶招。
    if s['p']['code']=='A':
        for side,sgn in [('L',-1),('R',1)]:
            backing='roof.vent.'+side
            gold=[f'roof.round.{side}.{i:02}' for i in range(12)]
            if not can([backing,*gold]) or rows[backing]['k']!='cyl':continue
            mm=world(rows[backing])
            rim=mm.copy();center=mm.copy()
            rim[:3,:2]*=.94/.93;rim[:3,2]*=1.14;rim[0,3]+=sgn*.007
            center[:3,:2]*=.81/.93;center[:3,2]*=.08;center[0,3]+=sgn*.066
            replace([backing,*gold],[(dict(rows[backing],m=center.ravel().tolist()),[backing]),
                (dict(rows[gold[0]],k='cyl',m=rim.ravel().tolist()),gold)],'圆饰'+side,
                '实心山墙圆饰用深色面板叠金底，十二段棱角变圆。茶招的孔洞保持敞开')
    for name in ('front','back'):
        for j in range(5):
            family=f'roof.roll.{name}.{j}.'
            spaced(sorted(k for k in rows if k.startswith(family)),2,family,'保留九道主垄，瓦楞间距变大',last=True)
        for category in ('tail','tipcap'):
            family=f'roof.{category}.{name}.'
            spaced([family+str(i) for i in range(13)],2,family,'间隔一根保留露头木椽及端饰',last=True)
    spaced(sorted(k for k in rows if k.startswith('floor.seam.')),2,'floor.seam','减少细拼缝，整块承重地板不动')
    for j in range(4):
        slabs([f'paving.{j}.{i}' for i in range((7,8,7,8)[j])],0,'paving.'+str(j),'铺石分块加宽，部分石色色差合成一种')
    slabs([f'bank.ashlar.{i}' for i in range(11)],0,'bank.ashlar','水线砌石减为四段，减少小接缝与颜色变化',count=3,space=.019)
    for family,n,axis in (('walk.in.',26,0),('walk.side.',28,1)):
        slabs([family+f'{i:02}' for i in range(n)],axis,family,'相邻两板换一块宽板，承重面等高')
    for j in range(3):
        slabs([f'awn.fabric.{i:02}.{j}' for i in range(11)],0,'awn.fabric.'+str(j),'布面色条加宽，三段折线保留',count=3)
    slabs([f'awn.valance.{i:02}' for i in range(11)],0,'awn.valance','雨棚前沿的颜色变宽',count=3)
    slabs([f'awn.drop.{i:02}' for i in range(11)],0,'awn.drop','金边留较少分缝',space=.014,count=3)
    for i in range(7):
        spaced([f'lotus.pad.{i}.{j}' for j in range(4)],2,f'lotus.pad.{i}','远处叶簇少两片')
        spaced([f'lotus.petal.{i}.{j}' for j in range(5)],2,f'lotus.petal.{i}','保留花心与三片花瓣')
    for i in (0,1):
        for label in ('foliage','bloom'):
            family=f'pot.{label}.{i}.'
            spaced([family+str(j) for j in range(6)],2,family,'花和叶各保留三簇，原生盆不换')
    for k in list(rows):
        if (k.startswith('jar.') or k.startswith('store.')) and k.endswith('.body'):
            prefix=k[:-4]
            body,ring,lid,knob=[prefix+n for n in ('body','ring','lid','knob')]
            if not can([body,ring,lid,knob]):continue
            # 罐身、盖、稀有标签仍是独立有厚度的三维件。
            m=world(rows[lid]);a=world(rows[knob])
            lo=m[2,3]-.5*m[2,2];hi=a[2,3]+.5*a[2,2]
            m[2,3]=(lo+hi)*.5;m[2,2]=hi-lo
            replace([body,ring,lid,knob],[(rows[body],[body,ring]),(dict(rows[lid],m=m.ravel().tolist()),[lid,knob])],
                    prefix,'茶罐去细圈，盖钮归入平盖，保留主体色与纸签')
    for i in range(3):
        keys=[f'pack.{i}.{n}.{q}' for n in range(4) for q in range(3)]
        for k in keys:
            if not k.endswith('.0') or k not in rows:continue
            batch=[k[:-1]+str(q) for q in range(3)]
            bands=[j.replace('pack.','pack.band.') for j in batch]
            if not can(bands):continue
            m=world(rows[bands[1]])
            m[2,2]*=3.
            replace(bands,[(dict(rows[bands[1]],m=m.ravel().tolist()),bands)],k,'一叠茶包共用一条纸封')
    return report


def fold_wing(r):
    v=tx(r['v'],world(r)).reshape(4,4,3)
    parts=[];errors=[]
    for j in range(3):
        base=v[j:j+2]
        for q in range(2):
            def mix(a,b,f):return a+(b-a)*f
            a,b=base[:,0],base[:,1]
            low=mix(a,b,q/2);hi=mix(a,b,(q+1)/2)
            top=np.array([low[0],hi[0],hi[1],low[1]])
            bottom=top+base[0,3]-base[0,0]
            u=(hi-low).mean(0);u/=np.linalg.norm(u)
            tangent=top[2]+top[3]-top[1]-top[0]
            normal=np.cross(u,tangent)
            normal=normal/np.linalg.norm(normal)*np.sign(normal[2])
            side=np.cross(normal,u)
            rot=np.column_stack([u,side,normal])
            mid=np.mean(np.vstack([top,bottom]),0)
            allpts=(np.vstack([top,bottom])-mid)@rot
            size=np.ptp(allpts,axis=0)
            size[:2]+=.012
            size[2]=abs((base[0,3]-base[0,0])@normal)
            errors.append(float(np.max(abs(allpts[:4,2]-size[2]*.5))))
            mat=np.eye(4);mat[:3,:3]=rot*size;mat[:3,3]=mid
            record={k:value for k,value in r.items() if k not in ('v','f')}
            record.update(k='box',i=r['i']+'~fold'+str(j*2+q),m=mat.ravel().tolist())
            parts.append(record)
    return parts,dict(max_sampled_corner_plane_m=max(errors),checked_corners=24,join_allowance_m=.012)
