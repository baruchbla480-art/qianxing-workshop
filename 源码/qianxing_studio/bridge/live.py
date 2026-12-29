# Bars · Blender Agent Studio 3f4fc0a26825 · MIT，完整许可见 licenses/BlenderAgent*.txt
"""Blender Agent Studio's bounded local viewport bridge.

Capture/picking approach inspired by MCP for Blender (MIT); see LICENSE.txt.
工坊改动：接入结构化命令、八兆上限与扩展生命周期。禁止执行任意脚本。
"""
bl_info = {"name": "Blender Agent Studio Live", "author": "Bars",
           "version": (0, 1, 0), "blender": (4, 5, 0),
           "location": "3D View > Sidebar > Agent Studio", "category": "Interface"}

import atexit
import base64
import hashlib
import json
import math
import os
from pathlib import Path
import secrets
import socket
import stat
import struct
import tempfile
import time
import zlib

import bpy
from bpy.app.handlers import persistent
from mathutils import Vector

PROTOCOL = 1
MAX_REQUEST = 8 * 1024 * 1024
_bridge = None


def connection_path():
    return Path(os.environ.get("BAS_VIEWPORT_CONNECTION", "") or
                str(Path(tempfile.gettempdir()) / "blender-agent-studio" / "viewport.json"))


def png_bytes(width, height, pixels):
    """Encode bottom-up RGBA bytes without creating Blender image datablocks."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    stride = width * 4
    rows = b"".join(b"\x00" + pixels[y * stride:(y + 1) * stride]
                    for y in range(height - 1, -1, -1))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 3)) + chunk(b"IEND", b""))


def viewport():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                region = next((r for r in area.regions if r.type == "WINDOW"), None)
                if region and region.width > 1 and region.height > 1:
                    return window, area, region, area.spaces.active
    raise ValueError("Open a 3D Viewport in Blender, then refresh.")


def object_info(obj):
    return {"name": obj.name_full, "type": obj.type,
            "id": str(obj.session_uid),
            "location": list(obj.matrix_world.translation),
            "dimensions": list(obj.dimensions)}


def invalid_number(value):
    raise ValueError('命令中不能使用非有限数')


def response(*,result=None,error=None):
    payload={'ok':True,'result':result} if error is None else {'ok':False,'error':str(error)}
    if error is not None and getattr(error,'feasible_range',None):
        payload.update(object_id=getattr(error,'object_id',None),feasible_range=error.feasible_range,
                       alternatives=getattr(error,'alternatives',[]))
    return memoryview((json.dumps(payload,allow_nan=False,ensure_ascii=False,separators=(',',':'))+'\n').encode('utf8'))


def scene_key():
    scene=getattr(getattr(bpy,'context',None),'scene',None)
    return scene.as_pointer() if scene else None


def gesture_active():
    """不要在用户拖动一半时写入工坊历史，也不要把视图导航当作完成的取景。"""
    wm=getattr(getattr(bpy,'context',None),'window_manager',None)
    if not wm:return False
    for win in wm.windows:
        for op in win.modal_operators:
            ids=(op.bl_idname,op.bl_rna.identifier)
            if any(key.upper().replace('.','_OT_').startswith(('TRANSFORM_OT_','MESH_OT_','SCULPT_OT_','CURVE_OT_',
                   'OBJECT_OT_','VIEW3D_OT_','PAINT_OT_','POSE_OT_','ARMATURE_OT_')) for key in ids):
                return True
    return False


class Bridge:
    def __init__(self):
        self.token = secrets.token_hex(32)
        self.session = secrets.token_hex(16)
        self.revision = 0
        self.sequence = 0
        self.capture = None
        self.signature = None
        self.view = None
        self.clients = []
        self.path = connection_path()
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(4)
        self.server.setblocking(False)
        descriptor = {"protocol": PROTOCOL, "port": self.server.getsockname()[1],
                      "token": self.token, "sessionId": self.session, "pid": os.getpid()}
        temporary = None
        try:
            default_path = not os.environ.get("BAS_VIEWPORT_CONNECTION")
            self.path.parent.mkdir(mode=0o700 if default_path else 0o777, parents=True, exist_ok=True)
            if default_path and hasattr(os, "getuid"):
                status = self.path.parent.lstat()
                if (not stat.S_ISDIR(status.st_mode) or status.st_uid != os.getuid()
                        or status.st_mode & 0o022):
                    raise PermissionError("The default connection directory must be owned by the current user "
                                          "and must not be writable by others or be a symlink. "
                                          "Set BAS_VIEWPORT_CONNECTION to use another path.")
            temporary = self.path.with_name(self.path.name + "." + self.session + ".tmp")
            with temporary.open("x", encoding="utf8") as stream:
                os.chmod(temporary, 0o600)
                json.dump(descriptor, stream)
            os.replace(temporary, self.path)
        except Exception:
            self.server.close()
            if temporary is not None:
                temporary.unlink(missing_ok=True)
            raise

    def close(self):
        self.server.close()
        for client in self.clients:
            client["socket"].close()
        self.clients.clear()
        try:
            if json.loads(self.path.read_text(encoding="utf8")).get("sessionId") == self.session:
                self.path.unlink()
        except (OSError, ValueError):
            pass

    def state_key(self, window, space, region):
        r3d = space.region_3d
        # Depsgraph events cover evaluated edits; matrices cover interactive navigation.
        value = [self.revision, bpy.data.filepath, window.scene.name_full,
                 window.view_layer.name, window.scene.frame_current,window.scene.frame_subframe,
                 window.scene.get('qx_revision'),window.scene.unit_settings.scale_length,
                 [o.session_uid for o in window.view_layer.objects if o.visible_get(view_layer=window.view_layer,viewport=space)],
                 region.width, region.height, space.shading.type, space.shading.color_type,
                 space.overlay.show_overlays, space.shading.show_xray,
                 space.shading.show_shadows,space.shading.show_object_outline,space.shading.show_cavity,
                 space.shading.light, space.clip_start, space.clip_end, space.lens,
                 [list(row) for row in r3d.view_matrix],
                 [list(row) for row in r3d.window_matrix],
                 sorted(str(o.session_uid) for o in window.view_layer.objects if o.select_get())]
        return hashlib.sha256(json.dumps(value).encode()).hexdigest()

    def snapshot(self, params):
        from ..project import live, picking
        live.sync()
        if getattr(self,'_temporary',False):
            self._temporary=False
            params=dict(params,force=True)
        return picking.decorate_frame(self, self.raw_snapshot(params))

    def raw_snapshot(self, params):
        import gpu
        import numpy as np
        window, area, region, space = viewport()
        maximum = params.get("maxEdge", 1000)
        if type(maximum) is not int or not 256 <= maximum <= 1600:
            raise ValueError("maxEdge must be an integer from 256 to 1600.")
        key = self.state_key(window, space, region)
        if params.get("force") or self.capture is None or self.signature != key or self.capture["maxEdge"] != maximum:
            scale = min(1.0, maximum / max(region.width, region.height))
            width, height = max(1, int(region.width * scale)), max(1, int(region.height * scale))
            view_matrix = space.region_3d.view_matrix.copy()
            projection = space.region_3d.window_matrix.copy()
            if params.get('atmosphere') or params.get('mode',space.shading.type.lower())=='rendered':
                from .camera import render_pixels
                pixels=render_pixels(width,height,view_matrix,projection,window,space,params)
            else:
                offscreen = gpu.types.GPUOffScreen(width, height)
                try:
                    with bpy.context.temp_override(window=window, area=area, region=region):
                        offscreen.draw_view3d(window.scene, window.view_layer, space, region,
                                             view_matrix, projection, do_color_management=True)
                        buf = offscreen.texture_color.read()
                        buf.dimensions = width * height * 4
                        pixels = np.asarray(buf, dtype=np.uint8).tobytes()
                finally:
                    offscreen.free()
            self.pixels=pixels
            self.sequence += 1
            objects = sorted((o for o in window.view_layer.objects if o.visible_get(view_layer=window.view_layer, viewport=space)), key=lambda o: o.name_full)
            self.capture = {"sessionId": self.session, "seq": self.sequence, "revision": self.revision,
                            "file": bpy.data.filepath, "scene": window.scene.name_full,
                            "frame": window.scene.frame_current, "capturedAt": time.time(),
                            "width": width, "height": height, "maxEdge": maximum,
                            "objectCount": len(objects), "objects": [object_info(o) for o in objects[:250]],
                            "png": base64.b64encode(png_bytes(width, height, pixels)).decode("ascii")}
            self.view = (view_matrix, projection, window.scene, window.view_layer, space)
            self.signature = self.state_key(window, space, region)
        result = dict(self.capture)
        if params.get("since") == self.sequence:
            result.pop("png")
        return result

    def require_capture(self, params):
        if not self.capture or params.get("seq") != self.sequence:
            raise ValueError("This capture has expired. Refresh before selecting an object.")
        window, area, region, space = viewport()
        if self.signature != self.state_key(window, space, region):
            raise ValueError("Blender changed since this capture. Refresh before selecting an object.")
        return window, area, region, space

    def pick(self, params):
        from ..project import picking
        return picking.bridge_pick(self, params)

    def raw_pick(self, params):
        window, area, region, space = self.require_capture(params)
        with bpy.context.temp_override(window=window, area=area, region=region):
            if "objectId" in params:
                obj = next((o for o in window.view_layer.objects if str(o.session_uid) == params["objectId"]), None)
                if not obj or not obj.visible_get(view_layer=window.view_layer, viewport=space):
                    raise ValueError("That object is no longer visible. Refresh the viewport.")
            else:
                x, y = params.get("x"), params.get("y")
                if any(type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 1 for v in (x, y)):
                    raise ValueError("Pick coordinates must be between zero and one.")
                view, projection, scene, layer, _ = self.view
                inverse = (projection @ view).inverted()
                def unproject(depth):
                    point = inverse @ Vector((2 * x - 1, 1 - 2 * y, depth, 1))
                    return point.xyz / point.w
                start, end = unproject(-1), unproject(1)
                hit, _, _, _, obj, _ = scene.ray_cast(bpy.context.evaluated_depsgraph_get(), start, (end - start).normalized())
                obj = obj.original if hit and obj else None
                if obj and not obj.visible_get(view_layer=layer, viewport=space):
                    raise ValueError("The ray hit hidden geometry. Use the visible object list instead.")
            return {"sessionId": self.session, "seq": self.sequence,
                    "object": object_info(obj) if obj else None}

    def navigate(self, params):
        self.require_capture(params)
        window, area, region, space = viewport()
        action = params.get("action")
        def bounded(name):
            value = params.get(name)
            if type(value) not in (int, float) or not math.isfinite(value) or not -1 <= value <= 1:
                raise ValueError(name + " must be a finite number between -1 and 1.")
            return value
        # Validate the complete gesture before applying any viewport changes.
        dx, dy = (bounded("dx"), bounded("dy")) if action in ("ORBIT", "PAN") else (0, 0)
        amount = bounded("amount") if action == "ZOOM" else 0
        with bpy.context.temp_override(window=window, area=area, region=region):
            smooth = bpy.context.preferences.view.smooth_view
            try:
                # A capture must show the final view, not the first frame of
                # Blender's animated navigation. Restore the user preference.
                bpy.context.preferences.view.smooth_view = 0
                if action in ("FRONT", "BACK", "LEFT", "RIGHT", "TOP", "BOTTOM"):
                    bpy.ops.view3d.view_axis(type=action, align_active=False)
                elif action in ("ORBIT_LEFT", "ORBIT_RIGHT", "ORBIT_UP", "ORBIT_DOWN"):
                    bpy.ops.view3d.view_orbit(type=action.replace("_", ""), angle=math.radians(15))
                elif action in ("ZOOM_IN", "ZOOM_OUT"):
                    space.region_3d.view_distance = max(0.001, min(1e6, space.region_3d.view_distance * (0.8 if action == "ZOOM_IN" else 1.25)))
                elif action == "ORBIT":
                    if dx:
                        bpy.ops.view3d.view_orbit(type="ORBITRIGHT" if dx > 0 else "ORBITLEFT", angle=abs(dx) * math.pi)
                    if dy:
                        bpy.ops.view3d.view_orbit(type="ORBITUP" if dy > 0 else "ORBITDOWN", angle=abs(dy) * math.pi)
                elif action == "PAN":
                    r3d = space.region_3d
                    r3d.view_location += r3d.view_rotation @ Vector((-dx, dy, 0)) * r3d.view_distance
                elif action == "ZOOM":
                    space.region_3d.view_distance = max(0.001, min(1e6, space.region_3d.view_distance * math.exp(amount)))
                elif action == "FRAME_ALL":
                    bpy.ops.view3d.view_all(center=False)
                else:
                    raise ValueError("Unsupported view action.")
                space.region_3d.update()
            finally:
                bpy.context.preferences.view.smooth_view = smooth
            area.tag_redraw()
        return self.snapshot({"force": True})

    def authorize(self, request):
        token=request.get('token','') if isinstance(request,dict) else ''
        if (not isinstance(request,dict) or type(request.get('protocol'))!=int or request['protocol']!=PROTOCOL
                or not isinstance(token,str) or not token.isascii() or not secrets.compare_digest(token,self.token)):
            raise ValueError("Viewport bridge authentication failed.")
        params = request.get("params", {})
        if not isinstance(params, dict):
            raise ValueError("Expected an object of parameters.")
        if params.get("sessionId") not in (None, self.session):
            raise ValueError("A different Blender session is connected. Reopen the viewport.")
        return request.get("command"),params

    def dispatch(self, request):
        command,params=self.authorize(request)
        if command == "tool":
            from .api import call_tool
            return call_tool(params.get('tool'),params.get('arguments',{}),'ai')
        if command == "workshop":
            from .api import call_tool
            if params.get('cmd') not in ('viewport_pick','viewport_navigate','pick_box','pick_surface'):
                params={k:v for k,v in params.items() if k!='sessionId'}
            return call_tool('workshop',dict(request=params),'ai')
        if command == "snapshot":
            return self.snapshot(params)
        if command == "pick":
            return self.pick(params)
        if command == "navigate":
            return self.navigate(params)
        raise ValueError("Unsupported viewport command.")

    def tick(self):
        # Nonblocking socket IO and all bpy calls stay on Blender's main thread.
        try:
            connection, _ = self.server.accept()
            connection.setblocking(False)
            if len(self.clients) >= 4:
                connection.close()
            else:
                self.clients.append({"socket": connection, "input": bytearray(), "output": None, "deadline": time.monotonic() + 15})
        except BlockingIOError:
            pass
        for client in list(self.clients):
            sock = client["socket"]
            try:
                if time.monotonic() > client["deadline"]:
                    raise ConnectionError("Timed out")
                if client["output"] is None:
                    if 'request' not in client:
                        data=sock.recv(262144)
                        if not data:
                            raise ConnectionError("Disconnected")
                        client["input"]+=data
                        if len(client["input"])>MAX_REQUEST:
                            raise ConnectionError("Request too large")
                        if b"\n" not in data:
                            continue
                        try:
                            request=json.loads(client.pop("input").split(b"\n",1)[0],parse_constant=invalid_number)
                            self.authorize(request)
                        except (ValueError,TypeError,RecursionError) as error:
                            client['output']=response(error=error)
                        else:
                            client.update(request=request,scene=scene_key(),deadline=time.monotonic()+110)
                    if 'request' in client:
                        if gesture_active():
                            # Discard abandoned requests. Never apply an edit after a disconnected client leaves.
                            try:
                                waiting=sock.recv(1,socket.MSG_PEEK)
                            except BlockingIOError:
                                continue
                            if not waiting:raise ConnectionError("Disconnected")
                            raise ConnectionError("One request per connection")
                        try:
                            if scene_key()!=client['scene']:
                                raise ValueError('等候期间已更换稿件，请重新读取')
                            result=self.dispatch(client.pop('request'))
                            client["output"]=response(result=result)
                        except Exception as error:
                            client["output"]=response(error=error)
                        client["deadline"]=time.monotonic()+45
                if client["output"] is not None:
                    sent = sock.send(client["output"])
                    client["output"] = client["output"][sent:]
                    if not client["output"]:
                        raise ConnectionError("Complete")
            except BlockingIOError:
                pass
            except (OSError, ValueError):
                sock.close()
                if client in self.clients:self.clients.remove(client)
        return 0.01 if self.clients else 0.05


@persistent
def changed(*args):
    # view_layer.update() can emit a scene-only notification on every request.
    # A real object, collection, material, transform or frame change still expires
    # the capture. state_key independently compares view, layer and selection.
    if len(args)>1 and isinstance(args[1],bpy.types.Depsgraph):
        updates=list(args[1].updates)
        if updates and all(isinstance(u.id,bpy.types.Scene) and not (u.is_updated_transform or
            u.is_updated_geometry or u.is_updated_shading) for u in updates):
            return
    for frame in (_bridge, globals().get('_panel_view')):
        if frame:
            frame.revision += 1


def tick():
    if _bridge:
        return _bridge.tick()
    return None


def start():
    global _bridge
    if _bridge is None:
        _bridge = Bridge()
        atexit.register(_bridge.close)
        bpy.app.timers.register(tick, first_interval=0.1, persistent=True)


def stop():
    global _bridge
    if bpy.app.timers.is_registered(tick):
        bpy.app.timers.unregister(tick)
    if _bridge:
        atexit.unregister(_bridge.close)
        _bridge.close()
        _bridge = None
    if __package__:
        from . import approval
        approval.clear()


_handlers = (bpy.app.handlers.depsgraph_update_post, bpy.app.handlers.load_post,
             bpy.app.handlers.undo_post, bpy.app.handlers.redo_post)

def handles(cmd):
    from .api import COMMANDS
    return cmd in COMMANDS


def dispatch(doc, obs, request, actor='user'):
    from .api import dispatch as run
    result = run(doc, obs, request, actor)
    if actor == 'user' and hasattr(bpy.types.Scene, 'qx_bridge'):
        from .panel import remember
        remember(request['cmd'], result)
    return result


def draw(layout, context):
    from .panel import draw as show
    show(layout, context)


@persistent
def reset_drafts(*_):
    from . import approval,workspace,api,camera
    api._requests.clear()
    camera._marks.clear()
    approval.clear()
    workspace._metadata.clear()


def register():
    if __package__:
        from . import panel
        panel.register()
        if reset_drafts not in bpy.app.handlers.load_pre:bpy.app.handlers.load_pre.append(reset_drafts)
    for handlers in _handlers:
        if changed not in handlers:
            handlers.append(changed)

def unregister():
    stop()
    if __package__:
        from . import jobs,panel
        if reset_drafts in bpy.app.handlers.load_pre:bpy.app.handlers.load_pre.remove(reset_drafts)
        jobs.shutdown()
        panel.unregister()
    for handlers in _handlers:
        if changed in handlers:
            handlers.remove(changed)
