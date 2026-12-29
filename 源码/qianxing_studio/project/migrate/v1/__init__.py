"""miliastra-scene.v1 的只读模板兼容层。保留旧式参数和每实例覆盖。"""
from .parametric import compile_scene, ParametricConstraintError
from .schema import validate_scene_doc, SchemaError
