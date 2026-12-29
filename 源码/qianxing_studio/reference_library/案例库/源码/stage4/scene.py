"""由可替换方案得到可编辑的初始网格。续改时只替换已对照的受影响参数。"""
from .kit import Kit,shape
from .house import THEMES,parameters,structure,awning,MIN_WIDTH,max_width
from .roofs import roofs
from .fittings import inside,sign
from .shore import shore,routes


def model(p):
    t=THEMES[p['code']]
    k=Kit(p['code'])
    structure(k,t,p)
    roofs(k,t,p)
    awning(k,t,p)
    inside(k,t,p)
    sign(k,t,p)
    shore(k,t,p)
    return k.parts


def startup(code,**kw):
    return model(parameters(code,**kw))


def cameras(code):
    # 两方案外观共用世界空间机位。店内的取景点随真实店深变化。
    t=THEMES[code]
    x=t['width']/2
    cy=3.27 if code=='A' else 4.4
    return {
        'main':[[9.0,-17.9,9.32],[-.42,.64,1.837],39],
        'gate':[[.04,-7.74,1.68],[0,.24,1.64],54],
        'shore':[[13.9,-4.88,4.68],[.04,1.62,1.77],48],
        'back':[[-8.3,16.86,7.916],[0,2.03,2.05],46],
        'inside':[[.734,.576,1.61],[-.528,cy+.83,1.324],73],
        'look':[[x-.924,t['depth']*.5+(.375 if code=='B' else -.37),1.674],[x+4.83,t['depth']*.5+.526,-.46],59],
        'out':[[1.317,cy+.443,1.6],[-.328,-1.25,1.415],73],
        'approach':[[-7.925,-5.69,1.133],[.036,-.368,1.97],55],
        'plan':[[0,1.384,22.0],[0,1.385,0],42],
        'sign':[[-2.292,-5.268,2.57],[-x+.51,-t['awn']-.832,2.318],38],
    }
