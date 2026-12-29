"""千星工坊 · Blender 5.3。除登记和命令入口外，协议模块也能独立运行。"""
bl_info={"name":"千星工坊","author":"千星工坊","version":(2,6,0),"blender":(5,3,0),
         "location":"3D 视图 > N > 千星工坊","category":"3D View"}
def command(request,*,actor='user'):
    from .commands import execute
    return execute(request,actor=actor)

def register():
    from . import ui
    ui.register()

def unregister():
    from . import ui
    ui.unregister()

def show_workbench():
    from . import ui
    ui.show()
