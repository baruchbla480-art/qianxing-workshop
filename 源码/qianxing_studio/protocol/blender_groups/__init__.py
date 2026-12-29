"""工坊活稿的组、选根、镜像和输出变换。只在 Blender 内加载。"""
from .identity import prepare_copies

from .actions import handles, dispatch
from .ownership import export_groups
from .prefabs import needs_group_export, collect, build_models, output_matrix, world_matrices

from .interface import ui_classes, draw, register, unregister
