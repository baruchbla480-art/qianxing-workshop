"""按同属、同色、同碰撞、同朝向、同截面且紧贴的条件归并，不按名称删件。"""
from .model import *
from stage4.delivery import request_row
from stage4_convert import _build,_offline,core,verify_vendor
from uuid import uuid4
from collections import defaultdict
import os,argparse,time

def merge(rows,keep=()):
    src={i:[i] for i in rows}
    data=copy.deepcopy(rows)
    for axis in (0,1,2):
        buckets=defaultdict(list)
        for i,r in data.items():
            if r['k']!='box' or r.get('manual') or r.get('lock') or r['o'] in keep or r.get('socket'):continue
            m=world(r);scale=np.linalg.norm(m[:3,:3],axis=0)
            basis=m[:3,:3]/scale
            if not np.allclose(basis.T@basis,np.eye(3),atol=1e-6):continue
            pos=basis.T@m[:3,3]
            other=[a for a in range(3) if a!=axis]
            group=(r['o'],r['g'],r['c'],r['solid'],tuple(basis.round(7).flat),tuple(scale[other].round(7)),tuple(pos[other].round(7)))
            buckets[group].append((pos[axis]-scale[axis]/2,pos[axis]+scale[axis]/2,i))
        for seq in buckets.values():
            start=None
            for a,b,i in sorted(seq):
                if start is None or abs(a-end)>5e-8:
                    start,end,first=a,b,i
                    continue
                m=world(data[first])
                v=m[:3,axis]/np.linalg.norm(m[:3,axis])
                m[:3,3]+=v*(b-end)/2
                m[:3,axis]=v*(b-start)
                data[first]['m']=m.flatten().tolist()
                src[first].extend(src.pop(i));del data[i]
                end=b
    return data,src

def prepare(rows,st,ident,budget=None):
    obj,links=merge(rows,st['keep']) if st['compact'] else (rows,{i:[i] for i in rows})
    source=dict(schema='harbor.source.1',**ident,state=st,parts=rows,origins=links,units='m, Blender +Z',
                in_game_verified=False,info={i:dict(uid=r.get('uid',digest(serialize([ident['instance_id'],i]))[:32])) for i,r in rows.items()})
    req=dict(schema='stage3.request.v1',**ident,parts=[],in_game_verified=False,mode='grouped',max_per_host=999,
             glb_basis='project_yup',source_sha256=digest(serialize(source)))
    if budget is not None:req['budget']=budget
    blobs={}
    for i,r in sorted(obj.items()):
        entry,blob=request_row(source,r,links[i])
        if blob:blobs[entry['glb']]=blob
        req['parts'].append(entry)
    return {'source.json':serialize(source),'request.json':serialize(req),**blobs}

def read_request(path):
    req=core.read_json(safe(path,file=True))
    doc=core.read_json(safe(path.parent/'source.json',file=True))
    _offline(req);_offline(doc)
    ident={k:doc[k] for k in ('project_id','instance_id','lineage_id','revision')}
    for name,b in prepare(doc['parts'],doc['state'],ident,req.get('budget')).items():
        if safe(path.parent/name,file=True).read_bytes()!=b:raise ValueError('输入或映射混版 '+name)
    core._validate_request(req)
    return req

def verify(path,out):
    req=read_request(path)
    for name in [core.GIA,core.RESULT,core.MANIFEST,core.READBACK]:
        p=safe(out/name,file=True)
        if name!=core.GIA:_offline(core.read_json(p))
    man=core.read_json(out/core.MANIFEST)
    if man['provenance']['commit']!=verify_vendor('offline_gia'):raise ValueError('编码器版本不符')
    result=core.verify_package(path,out)
    if not all(result['verification'][k] for k in ['python','node','source_checked']):raise ValueError('缺回读')
    return result

def convert(path,out):
    req=read_request(path);safe(out,new=True)
    tmp=safe(out.with_name('.pending-'+uuid4().hex),new=True)
    tmp.mkdir(parents=True)
    result=_build(req,path.parent,tmp,None)
    write(tmp/core.RESULT,result)
    verify(path,tmp)
    safe(out,new=True);tmp.rename(out)
    return result

def package(rows,st,ident,dest,budget=None):
    safe(dest,new=True);dest.mkdir(parents=True)
    for n,b in prepare(rows,st,ident,budget).items():write(dest/'输入'/n,b)
    return convert(dest/'输入/request.json',dest/'千星候选')

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--request',type=type(ROOT),required=True)
    ap.add_argument('--out-dir',type=type(ROOT),required=True)
    ap.add_argument('--verify',action='store_true')
    args=ap.parse_args()
    d=(verify if args.verify else convert)(args.request,args.out_dir)
    print({k:d[k] for k in ('ok','verification')})

