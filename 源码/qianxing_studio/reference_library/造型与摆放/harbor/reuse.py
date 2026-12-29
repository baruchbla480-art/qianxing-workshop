"""重用题。拆分共享 GLB 单面、原位换纹样、改形，并做不依赖部位名的对照。"""
import copy
from .model import *
from stage4_glb.source import unpack_glb,pack,patch_texture,surfaces,_access
from .pack import merge
from .learned import matches

def edit_glb(blob,node,index,patch,scale):
    # 先让旧解析器拒绝缺图和不支持的通道。复制共享网格、底色、纹理、贴图。
    edited=patch_texture(blob,node,index,(9,9),patch)
    doc,binary=unpack_glb(edited)
    target=doc['meshes'][doc['nodes'][node]['mesh']]['primitives'][index]
    ref=target['attributes']['POSITION']
    a=copy.deepcopy(doc['accessors'][ref])
    v=_access(doc,binary,ref,{'VEC3'}).astype('<f4')
    if not .5<=scale<=1.5 or a['componentType']!=5126 or 'sparse' in a:raise ValueError('需要实数静态坐标和局部比例')
    center=(v.max(0)+v.min(0))*.5
    v[:,0]=(v[:,0]-center[0])*scale+center[0]
    raw=v.tobytes()
    a.update(bufferView=len(doc['bufferViews']),byteOffset=0,min=v.min(0).tolist(),max=v.max(0).tolist())
    doc['bufferViews'].append(dict(buffer=0,byteOffset=len(binary),byteLength=len(raw),target=34962))
    target['attributes']['POSITION']=len(doc['accessors']);doc['accessors'].append(a)
    result=pack(doc,binary+raw)
    surfaces(result)
    return result

def bookend(rows):
    k=Kit('spines')
    for key,r in rows.items():
        if r['k']!='box':continue
        m=world(r);w,t,h=np.linalg.norm(m[:3,:3],axis=0)
        if not .6<w/h<.8 or t>h*.35:continue
        k.focus(r['g'],r['o'],'书刊题签')
        a=k.box('label.'+key,(0,0,0),(1,1,1),INK if r['c']==STONE else STONE)
        a['m']=clean((m@matrix([0,-.55,.22],[.67,.11,.15])).flat)
    return {**rows,**k.parts}

def transformed(rows,angle=.72,scales=(-1.4,.8,1.15)):
    # 沿每件自身轴非均匀缩放、中心随整组世界缩放。箱件镜像后恢复正手系，保留实际轮廓。
    ret={}
    for j,row in enumerate(rows.values()):
        if row['k'] not in ('box','cyl'):raise ValueError('非对称网格需烘焙')
        r=copy.deepcopy(row);key='unit.%03d'%j;r['i']=key;r['l']='陌生部位'
        m=world(row)
        m[:3,3]*=scales
        m[:3,:3]*=np.abs(scales)
        if scales[0]<0:m[0,:3]*=-1;m[:3,0]*=-1
        m[:3]=rot(0,0,angle)@m[:3];r['m']=clean(m.flat)
        ret[key]=r
    return ret

def duplicate(rows,members,delta,uid):
    # 必须包含全部内部依赖，外部接点保持原挂件到原梁的关系。
    if not members or set(members)-rows.keys():raise ValueError('未知组合')
    remap={i:uid+'.'+str(j) for j,i in enumerate(sorted(members))}
    if rows.keys()&set(remap.values()):raise ValueError('组合编号冲突')
    out={}
    for i,new in remap.items():
        r=copy.deepcopy(rows[i]);r['i']=new;r['uid']=digest(serialize([uid,i]))[:32]
        if r.get('host') and r['host'] not in remap and any(delta):raise ValueError('不能擅自脱开外部挂点')
        if r.get('host'):r['host']=remap.get(r['host'],r['host'])
        m=world(r);m[:3,3]+=delta;r['m']=clean(m.flat)
        if 'at' in r:r['at']=clean(np.array(r['at'])+delta)
        out[new]=r
    return out

def real_rows(dest):
    from .pack import verify
    from stage4.kit import BASIS
    verify(dest/'输入/request.json',dest/'千星候选')
    rb=json.loads((dest/'千星候选/readback.json').read_bytes())
    src=json.loads((dest/'输入/source.json').read_bytes())
    rows=[]
    for q in rb['records']:
        ids=src['origins'][q['part_id']]
        a=src['parts'][ids[0]].copy();a['sources']=ids;a['gia']=q['gia_id']
        a['m']=np.array(q['world_matrix'])[BASIS,:][:,BASIS].flatten().tolist()
        if q['appearance'].get('color_rgb') is not None:a['c']='%06X'%q['appearance']['color_rgb']
        rows.append(a)
    return rows

def glb_rows(blob):
    rows=[]
    for n,s in enumerate(surfaces(blob)):
        v=s.v[:,[0,2,1]];tris=s.f
        row=dict(i='patch.'+str(n),k='mesh',o=str(s.node),g='lamp',l='提灯',m=np.eye(4).flatten().tolist(),
                 c='%02X%02X%02X'%tuple(s.rgb.reshape(-1,3).mean(0).astype(int)),v=v.tolist(),f=tris.tolist())
        if s.uv is not None and s.rgb.ndim==3:row.update(pixels=s.rgb.tolist(),texcoord=s.uv.tolist())
        rows.append(row)
    return rows

