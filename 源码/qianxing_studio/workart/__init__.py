"""美术计算入口。无 Blender、网络或文件系统副作用。"""
from .texture import split_texture, merge_rectangles
from .knowledge import query
from .reference import fit_reference_camera_pnp, compare_silhouette_iou
from .notes import lighting, update_notes, memo_text
from .archive import source_path

__all__ = ['split_texture', 'merge_rectangles', 'query', 'fit_reference_camera_pnp', 'compare_silhouette_iou',
           'lighting', 'update_notes', 'memo_text']
