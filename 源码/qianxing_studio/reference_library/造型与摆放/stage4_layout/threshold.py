"""原型 12 号高门槛旁路反例。以实际表面横断面重测，不调用旧工程读取入口。"""
import math

from .clearance import audit_route
from .fixtures import Fixture


def gate(angle=45., case="high"):
    """单位为度。high 为 0.72 米高槛和旁路，normal 为 8 厘米槛，flush 为居中接平。

    旧问题的关键尺度为洞宽 1.20 米，旁路中心横移 1.20 米，旁路宽 1.18 米。
    high 亦沿用门外沿与旁路相距 5 厘米。flush 明确把铺装端接到门槛边。
    """
    if case not in ("high","normal","flush"):
        raise ValueError("门槛试验只认 high、normal、flush")
    f = Fixture()
    a = math.radians(angle)
    c,s = math.cos(a),math.sin(a)
    def at(x,y,z):
        return [x*c-y*s,x*s+y*c,z]
    def box(key, pos, size, colour, walk=False):
        f.box("gate/"+key,at(*pos),size,colour,yaw=a,walk=walk)
    h = .08 if case=="normal" else .72
    box("base",(0.,0.,-.11),(7.35,7.4,.22),"stone",True)
    box("sill",(0.,0.,h/2),(1.2,.2,h),"accent" if case=="high" else "oak",True)
    box("lintel",(0.,0.,(3.2+h+2.1)/2),(1.2,.2,3.2-h-2.1),"wood")
    for k in (-1,1):
        box(f"wall/{k}",(k*1.8,0.,1.6),(2.4,.2,3.2),"cream")
        offset,depth,width = (0.,1.75,1.4) if case=="flush" else (1.2,1.8,1.18)
        box(f"side/{k}",(offset,k*depth,.36),(width,3.3,.72),"teal",True)
    path = [at(0.,y,.72 if case=="flush" else 0.) for y in (-3.,3.)]
    return f, path


def check_gate(angle=45., case="high", *, actual=None):
    f, path = gate(angle,case)
    measured = actual or f
    if set(measured.parts)!=set(f.parts):
        raise ValueError("门槛试件缺件")
    result = audit_route(measured.meshes(),path,radius=.35,height=1.80,max_step=.35,
                         spacing=.067,eye=1.60)
    result.update({"case":case, "angle_deg":angle, "path":path})
    return result
