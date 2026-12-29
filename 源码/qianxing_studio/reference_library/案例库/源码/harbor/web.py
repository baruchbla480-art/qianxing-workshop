from .model import *
from stage4.kit import PREFAB,shape
import gzip,base64,io
from PIL import Image,ImageDraw
HERE=ROOT/'源码/harbor'

def thumb(a):
    v=np.array(a['v']).reshape(-1,3)
    p=v@np.array([[.84,.22],[.54,-.35],[0,-1]])
    p=(p-(p.max(0)+p.min(0))/2)*min(128/np.ptp(p[:,0]),106/np.ptp(p[:,1]))+[68,56]
    im=Image.new('RGBA',(136,112));g=ImageDraw.Draw(im)
    uv=np.array(a['uv']).reshape(-1,2)
    tex=Image.open(io.BytesIO(base64.b64decode(a['texture'].split(',')[1]))).convert('RGBA')
    for ix in sorted(np.array(a['tri']).reshape(-1,3),key=lambda ix:v[ix].mean(0)@[.54,-.84,.4]):
        u,w=uv[ix].mean(0).clip(0,.9999)
        col=tex.getpixel((int(u*tex.width),int(w*tex.height)))
        if col[3]>90:g.polygon([tuple(pt) for pt in p[ix]],fill=col)
    b=io.BytesIO();im.save(b,'PNG')
    return 'data:image/png;base64,'+base64.b64encode(b.getvalue()).decode()

@lru_cache(None)
def library():
    def display(row):
        face=hanging_face(row)
        return dict(row,mountFace=face) if face else row
    return dict(sets={s+str(n):[display(r) for r in recipe(s,n).values()] for s in ['wood','stone'] for n in range(3,6)},
                meta={i:dict(measure(i),thumb=thumb(asset(i))) for i in IDS},
                native={i:asset(i) for i in IDS},shapes={k:shape(k) for k in PREFAB})

def page(st=None,session=None,study=None):
    payload=dict(library(),initial=st or initial(),session=session)
    if study:payload['study']=study
    data=gzip.compress(serialize(payload),5,mtime=0)
    html=(HERE/'page.html').read_text('utf8')
    for k,v in [('VIEW',(HERE/'view.js').read_text('utf8')),('APP',(HERE/'app.js').read_text('utf8')),('SHA',digest(data)),('DATA',base64.b64encode(data).decode())]:
        html=html.replace('__'+k+'__',v)
    return html.encode('utf8')
if __name__=='__main__':(OUT/'潮汐渡口.html').write_bytes(page())

