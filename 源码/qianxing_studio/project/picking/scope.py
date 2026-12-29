"""自家 441f40d miliastra_studio/ui/edit_scope.py。改用主稿层级与真实材质、相邻面。"""
import bpy
from ...protocol.blender_groups.ownership import Hierarchy


def wall(p):
    return p and (p.semantic_role in {'splittable_wall','wall_opening'} or
                  bool(p.params.get('splittable_wall')) or
                  (p.params.get('type') == 'wall' and p.kind in {'group','parametric'}))


def classify(doc,obs,key,face=None,expand=False):
    if key not in obs:
        raise ValueError('找不到要指认的零件')
    part = doc.parts[key]
    ob = obs[key]
    parent = doc.parts.get(part.parent_uid)
    # 窗梃可能挂在窗框、窗扇等多层之下。只在明确扩大范围时回到所属墙。
    seen={key}
    while parent and not wall(parent):
        if parent.uid in seen:
            raise ValueError('父子关系形成循环，无法判断要联动的范围')
        seen.add(parent.uid)
        parent=doc.parts.get(parent.parent_uid)
    linked=[p.uid for p in doc.active_parts() if p.uid!=key and part.link and p.link
            and p.link.get('family')==part.link.get('family') and p.link.get('member')==part.link.get('member')]
    base = dict(target_uid=key,target_name=part.name,minimum_editable_uids=[key],
                linked_uids=linked,locked=sorted(k for k,v in part.locks.items() if v), face=face)
    if part.kind in {'native','native_asset','proxy'}:
        detail = ('只能动整栋。可原位换房屋，或拆下后重建立面，不能单改表面的窗。'
                  if part.params.get('is_whole_building') else
                  '只能改整件。附着的细节需要换件或重建，整栋上的窗也不例外。')
        return dict(base, scope_mode='native_whole_asset', highlight_color='#FF9800',
                    forbid_fake_outer_shell=True,can_edit_sub_feature_directly=False,
                    explanation=f'{part.name} 是原生件，'+detail,
                    alternatives=[dict(option='swap_whole_native',estimated_delta_parts=0),
                                  dict(option='rebuild_splittable_facade',estimated_delta_parts=None)])
    if wall(parent) or wall(part):
        root = part if wall(part) else parent
        affected = list(Hierarchy(doc,obs).descendants(root.uid,include_self=True))
        if root != part and not expand:
            return dict(base,scope_mode='splittable_wall_subpart_guarded', parent_uid=root.uid,
                        parent_name=root.name, escalated_uids=affected, highlight_color='#29B6F6',
                        requires_explicit_expand=True, explanation=f'只改 {part.name}。扩大到 {root.name} 会牵动 {len(affected)} 件。')
        return dict(base, scope_mode='splittable_wall', minimum_editable_uids=affected, highlight_color='#42A5F5',
                    forbid_fake_outer_shell=False,can_edit_sub_feature_directly=True,
                    explanation=f'{root.name} 是可拆墙，洞口、窗台和联动墙片共 {len(affected)} 件。')
    if (part.kind in {'free_mesh','external_part','manual'} or
        (part.source_meta.get('canonical_mesh') and part.mesh_digest!=part.source_meta['canonical_mesh'])) and ob.type=='MESH':
        mesh=ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
        if face is not None and (type(face) is not int or not 0<=face<len(mesh.polygons)):
            raise ValueError('该面的编号已过期，请重新点选')
        ring=[]
        if face is not None:
            poly=mesh.polygons[face]
            edges=set(poly.edge_keys)
            ring=[p.index for p in mesh.polygons if p.index!=face and edges.intersection(p.edge_keys)]
            used={poly.material_index}
        else:
            used={p.material_index for p in mesh.polygons}
        materials={sl.material for i,sl in enumerate(ob.material_slots) if sl.material and i in used}
        peers=[k for k,other in obs.items() if k!=key and any(s.material in materials for s in other.material_slots)]
        local=face is not None and any(p.index!=face and p.material_index in used for p in mesh.polygons)
        return dict(base,scope_mode='connected_free_mesh',highlight_color='#AB47BC',transition_faces=ring,
                    shared_material_peer_uids=peers,forbid_fake_outer_shell=False,
                    can_edit_sub_feature_directly=True,clone_material_on_recolor=local or bool(peers),
                    explanation=f'{part.name} 是连体网格。' + (f'面 {face} 连接 {len(ring)} 个相邻面。' if face is not None else '请点具体面。')
                        + (f'先分离材质，避免串色。另有 {len(peers)} 件共用。' if peers or local else '改形时要补接缝。'))
    return dict(base,scope_mode='independent_part',highlight_color='#66BB6A',forbid_fake_outer_shell=False,
                can_edit_sub_feature_directly=True,explanation=(f'{part.name} 另有 {len(linked)} 处联动。要单改，请设为例外。'
                if linked else f'{part.name} 可以单独修改。'))
