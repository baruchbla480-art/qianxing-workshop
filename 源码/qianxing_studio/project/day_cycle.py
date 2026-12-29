"""一天循环，随作品保存。与文件协议的环境字段分开。"""
import math
WEATHER={'clear':('晴朗',1.,1.,1.),'thin':('薄云',.85,.98,1.04),'overcast':('阴天',.32,.85,.93),
         'haze':('暮霭',.55,1.25,.73),'starry':('星夜',.12,.62,1.2)}
LIMITS=dict(hour=24,sun=8,cloud=1,lamps=8)

def validate(keys):
    if not isinstance(keys,list) or len(keys)>1440:raise ValueError('全天光照最多 1440 个时刻')
    last=-1
    for key in keys:
        if type(key)!=dict or set(key)!=set(LIMITS)|{'weather'} or key['weather'] not in WEATHER:raise ValueError('请指定天气和时刻、日照、云量、关联灯亮度')
        for name,end in LIMITS.items():
            x=key[name]
            if type(x) not in (float,int) or not math.isfinite(x) or not 0<=x<=end:raise ValueError('光照参数越界 '+name)
        if not last<key['hour']<24:raise ValueError('时刻须升序不重复，午夜记为 0')
        last=key['hour']

def sample(keys,hour):
    if not keys:return None
    h=hour%24
    i=next((i for i,k in enumerate(keys) if k['hour']>h),len(keys))
    a,b=keys[i-1],keys[i%len(keys)]
    t=((h-a['hour'])%24)/((b['hour']-a['hour'])%24 or 24)
    def mix(x,y):return x+(y-x)*t
    out={k:mix(a[k],b[k]) for k in ('sun','cloud','lamps')}
    x,y=WEATHER[a['weather']],WEATHER[b['weather']]
    out.update(hour=h,weather=a['weather'],tint=[mix(x[j],y[j]) for j in (2,3)],
               direct=out['sun']*mix(x[1],y[1]),star=mix(float(a['weather']=='starry'),float(b['weather']=='starry')))
    return out

def plan(doc,r):
    p=doc.parts.get(r['id'])
    if not p or p.kind!='environment':raise ValueError('请先选中天色')
    keys=p.params.get('day_curve',[])
    action=r.get('action','inspect')
    operations=[]
    if action!='inspect':
        if action not in ('set','drop') or 'hour' not in r or not 0<=r['hour']<=24:raise ValueError('请指定 0 到 24 的时刻')
        h=round(r['hour']*60)%1440/60
        keep=[x for x in keys if x['hour']!=h]
        if action=='set':
            keep.append(dict(hour=h,weather=r.get('weather','clear'),sun=r.get('sun',1),cloud=r.get('cloud',.5),lamps=r.get('lamps',1)))
        elif len(keys)==len(keep):raise ValueError('该分钟没有光照记录')
        keys=sorted(keep,key=lambda x:x['hour'])
        validate(keys)
        operations=[dict(cmd='edit',id=p.uid,params=dict(day_curve=keys))]
    return dict(keys=keys,samples=[sample(keys,h) for h in range(24)] if keys else [],operations=operations,
                message=f'{p.name} · {len(keys)} 个光照时刻 · 只在工程中预览')
