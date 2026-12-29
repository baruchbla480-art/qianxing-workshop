"""读实际包与源件。同机位叠合、滑动和局部追溯。"""
from .web import *
from .reuse import real_rows,glb_rows
from .pack import verify

def comparison():
    entries={}
    assets={i:asset(i) for i in IDS}
    for key,sty,label in [('wood','wood','木构挑檐'),('stone','stone','石拱铜顶'),('rack','rack','斜顶书报架')]:
        variants={}
        for level in ['原拼','合并']:
            variants[level]=real_rows(WORK/'转换'/label/level)
        if key=='rack':variants['加题签']=real_rows(WORK/'转换/书报架题签')
        entries[key]=dict(name=label,source=list(recipe(sty).values()),variants=variants)
    f=ROOT/'样板/第四阶段/贴图试验/提灯同预算/共享试件/同源两灯.glb'
    a=glb_rows(f.read_bytes());b=glb_rows((WORK/'共享灯局改.glb').read_bytes())
    for j,rows in enumerate([a,b]):
        for row in rows:
            if 'pixels' not in row:continue
            im=Image.fromarray(np.array(row.pop('pixels'),dtype='u1'));buf=io.BytesIO();im.save(buf,format='PNG')
            idx=30000000+len(assets)
            assets[idx]=dict(v=np.array(row['v']).flatten().tolist(),tri=np.array(row['f']).flatten().tolist(),uv=np.array(row.pop('texcoord')).flatten().tolist(),texture='data:image/png;base64,'+base64.b64encode(buf.getvalue()).decode())
            row.update(k='native',a=idx)
    entries['lamp']=dict(name='共享提灯',source=a,variants={'局改':b})
    payload=gzip.compress(serialize(dict(entries=entries,native=assets,meta=library()['meta'],shapes=library()['shapes'])),6,mtime=0)
    raw=(HERE/'compare.html').read_text('utf8')
    for key,s in [('VIEW',(HERE/'view.js').read_text('utf8')),('DATA',base64.b64encode(payload).decode()),('SHA',digest(payload))]:
        raw=raw.replace('__'+key+'__',s)
    return raw.encode()

if __name__=='__main__':(OUT/'拼法对照.html').write_bytes(comparison())

