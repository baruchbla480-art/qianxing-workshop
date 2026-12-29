"""给 Atrium 规划器的只读 SceneState 数据。只接受 JSON 节点，不加载脚本或工程。"""
from types import SimpleNamespace
from .math3d import Vector3, Basis, Transform3D


def vector(value):
    if not isinstance(value,(list,tuple)) or len(value)!=3 or any(type(n) not in (float,int) for n in value):
        raise ValueError('节点向量需要 3 个数')
    v=Vector3(*value)
    if not v.is_finite():raise ValueError('节点向量必须有限')
    return v


def transform(data):
    if not isinstance(data,dict) or set(data)-{'basis','origin'}:
        raise ValueError('transform 只接受 basis 三个列向量和 origin')
    raw=data.get('basis',[[1,0,0],[0,1,0],[0,0,1]])
    if not isinstance(raw,list) or len(raw)!=3:raise ValueError('basis 需要三列')
    return Transform3D(Basis(*(vector(v) for v in raw)),vector(data.get('origin',[0,0,0])))


class ClassDB:
    @staticmethod
    def is_parent_class(name,parent):
        bodies={'Area3D','CollisionObject3D','PhysicsBody3D','StaticBody3D','AnimatableBody3D',
                'RigidBody3D','VehicleBody3D','CharacterBody3D','PhysicalBone3D'}
        if parent=='CollisionObject3D':return name in bodies
        return parent=='Node3D' and (name in bodies or name in {
            'Node3D','Marker3D','MeshInstance3D','MultiMeshInstance3D','Sprite3D','AnimatedSprite3D',
            'Label3D','Light3D','OmniLight3D','SpotLight3D','DirectionalLight3D','Camera3D','Skeleton3D',
            'CSGBox3D','CSGCombiner3D','GridMap','VisualInstance3D','GeometryInstance3D','Path3D',
            'BoneAttachment3D','SpringArm3D','RemoteTransform3D','GPUParticles3D','CPUParticles3D'})


class NodeTable:
    """保持场景节点顺序和父路径，供上游对位置、密封、碰撞和通行空间的判断使用。"""
    def __init__(self, nodes):
        if not isinstance(nodes,list):raise ValueError('visual_scene / packed_room 需要节点数组')
        self.nodes=[]
        for i,node in enumerate(nodes):
            if not isinstance(node,dict) or not isinstance(node.get('type'),str) or not isinstance(node.get('name'),str):
                raise ValueError('节点缺 type 或 name')
            path=node.get('path',node['name'] if i else '.')
            props=node.get('properties',{})
            if not isinstance(path,str) or not isinstance(props,dict) or set(node)-{'type','name','path','properties'}:
                raise ValueError('节点只接受 type、name、path、properties')
            pairs=[]
            for key,value in props.items():
                if key=='transform':value=transform(value)
                if key=='position':value=vector(value)
                if key=='shape':
                    value=(SimpleNamespace(size=vector(value.get('size'))) if isinstance(value,dict)
                           and value.get('type')=='BoxShape3D' else None)
                pairs.append((key,value))
            self.nodes.append((node['type'],node['name'],path,pairs))

    def get_state(self):return self
    def get_node_count(self):return len(self.nodes)
    def get_node_type(self,i):return self.nodes[i][0]
    def get_node_name(self,i):return self.nodes[i][1]
    def get_node_path(self,i):return self.nodes[i][2]
    def get_node_property_count(self,i):return len(self.nodes[i][3])
    def get_node_property_name(self,i,j):return self.nodes[i][3][j][0]
    def get_node_property_value(self,i,j):return self.nodes[i][3][j][1]
