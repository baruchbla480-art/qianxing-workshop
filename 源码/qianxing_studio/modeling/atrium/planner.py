"""Atrium 1.17.0 room_creator/src/next 规划算法的 Python 移植。

Copyright (c) 2026 sempitern0. MIT. 完整许可在 ../../licenses/Atrium.txt。
逐类保留上游文件位置、枚举顺序、种子消费顺序、失败码和规划约束。
不加载引擎编辑器。可选 PackedScene 输入在 profiles.py 读取静态节点，
这里只计算其插槽、碰撞、转向和选用资格。
"""
from __future__ import annotations

from copy import deepcopy
from enum import IntEnum
from math import atan2, degrees as rad_to_deg, floor, inf as INF, isfinite as is_finite
from math import pi as PI, radians as deg_to_rad
import hashlib
import posixpath

from .math3d import Basis, RandomNumberGenerator, Transform3D, Vector2, Vector2i, Vector3
from .profiles import ClassDB


def posmod(n, d):
    return n % d


def clampf(x, low, high):
    return min(max(x, low), high)


def snappedf(x, step):
    return floor(x / step + 0.5) * step if step else x


def _find_item(items, key):
    return items.index(key) if key in items else -1


# room_footprint.gd
class RoomFootprint:
    class Shape(IntEnum):
        RECTANGLE = 0
        CROSS = 1
        L_SHAPE = 2
        T_SHAPE = 3


    @staticmethod
    def cells(shape, turns=0):
        occupied = []
        match shape:
            case RoomFootprint.Shape.RECTANGLE:
                for z in range(3):
                    for x in range(3):
                        occupied.append(Vector2i(x, z))
            case RoomFootprint.Shape.CROSS:
                occupied = [Vector2i(1, 1), Vector2i(1, 0), Vector2i(0, 1), Vector2i(2, 1), Vector2i(1, 2)]
            case RoomFootprint.Shape.L_SHAPE:
                occupied = [Vector2i(0, 0), Vector2i(0, 1), Vector2i(0, 2), Vector2i(1, 1), Vector2i(1, 2), Vector2i(2, 2)]
            case RoomFootprint.Shape.T_SHAPE:
                occupied = [Vector2i(1, 0), Vector2i(0, 1), Vector2i(1, 1), Vector2i(2, 1)]
            case _:
                return []
        for i in range(len(occupied)):
            for j in range(posmod(turns, 4)):
                pos = occupied[i]
                occupied[i] = Vector2i(2 - pos.y, pos.x)
        return occupied

    @staticmethod
    def supports_wall(shape, turns, wall):
        cell = Vector2i(1, 0)
        match wall:
            case RoomOpening.Wall.BACK:
                cell = Vector2i(1, 2)
            case RoomOpening.Wall.LEFT:
                cell = Vector2i(0, 1)
            case RoomOpening.Wall.RIGHT:
                cell = Vector2i(2, 1)
        return cell in RoomFootprint.cells(shape, turns)

    @staticmethod
    def is_valid_shape(shape):
        return shape >= RoomFootprint.Shape.RECTANGLE and shape <= RoomFootprint.Shape.T_SHAPE


# room_opening.gd
class RoomOpening:
    class Wall(IntEnum):
        FRONT = 0
        BACK = 1
        LEFT = 2
        RIGHT = 3

    class Kind(IntEnum):
        DOOR = 0
        WINDOW = 1
        ARCH = 2

    def __init__(self):
        self.stable_id = "opening_01"
        self.wall = RoomOpening.Wall.FRONT
        self.kind = RoomOpening.Kind.DOOR
        self.offset = 0.0
        self.width = 1.5
        self.height = 2.2
        self.sill_height = 0.0
        self.enabled = True


# room_blueprint.gd
class RoomBlueprint:
    def __init__(self):
        self.stable_id = "room_01"
        self.shape = RoomFootprint.Shape.RECTANGLE
        self.shape_rotation = 0
        self.room_size = Vector3(8.0, 3.5, 8.0)
        self.wall_thickness = 0.2
        self.floor_thickness = 0.2
        self.ceiling_thickness = 0.2
        self.include_ceiling = True
        self.openings = []
        self.wall_material = None
        self.floor_material = None
        self.ceiling_material = None
        self.agent_radius = 0.35
        self.agent_height = 1.8
        self.collision_layer = 1
        self.collision_mask = 1


# room_validation_report.gd
class RoomValidationReport:
    def __init__(self):
        self.errors = []
        self.warnings = []

    def add_error(self, code, detail):
        self.errors.append("%s: %s" % (code, detail))

    def add_warning(self, code, detail):
        self.warnings.append("%s: %s" % (code, detail))

    def is_valid(self):
        return not self.errors

    def summary(self):
        if self.is_valid():
            return "Valid (%d warnings)" % len(self.warnings)
        return "Invalid (%d errors, %d warnings): %s" % (len(self.errors), len(self.warnings), self.errors[0])


# dungeon/level_layout.gd
class LevelLayout:
    SCHEMA_VERSION = 1
    def __init__(self):
        self.schema_version = LevelLayout.SCHEMA_VERSION
        self.seed = 0
        self.grid_size = Vector2i()
        self.room_size = Vector3()
        self.column_positions = []
        self.row_positions = []
        self.independent_room_offsets_enabled = False
        self.maximum_room_offset = 0.0
        self.dogleg_corridors_enabled = False
        self.free_yaw_enabled = False
        self.maximum_yaw_degrees = 0.0
        self.maximum_free_yaw_shift = 0.0
        self.offgrid_socket_packing_enabled = False
        self.maximum_socket_pack_gap = 0.0
        self.wall_thickness = 0.2
        self.floor_thickness = 0.2
        self.ceiling_thickness = 0.2
        self.include_ceiling = True
        self.player_radius = 0.35
        self.player_height = 1.8
        self.collision_layer = 1
        self.collision_mask = 1
        self.wall_material = None
        self.floor_material = None
        self.ceiling_material = None
        self.exterior_doors_enabled = False
        self.exterior_door_width = 1.6
        self.exterior_door_height = 2.3
        self.entrance_id = ""
        self.exit_id = ""
        self.minimum_critical_rooms = 2
        self.expected_room_count = 0
        self.expected_loops = 0
        self.critical_path_ids = []
        self.rooms = []
        self.connections = []


# building/building_layout.gd
class BuildingLayout(LevelLayout):
    def __init__(self):
        super().__init__()
        self.floors = []
        self.access_room_ids = []
        self.floor_origins = []
        self.floor_height = 4.0
        self.stair_width = 1.8


# dungeon/room_placement_data.gd
class RoomPlacementData:
    class Role(IntEnum):
        ENTRANCE = 0
        MAIN = 1
        EXIT = 2
        BRANCH = 3

    def __init__(self):
        self.purpose = ""
        self.stable_id = ""
        self.edit_locked = False
        self.lock_topology_signature = ""
        self.authored_override_active = False
        self.authored_override_origin = Vector3.ZERO
        self.cell = Vector2i.ZERO
        self.room_size = Vector3.ZERO
        self.world_transform = Transform3D()
        self.role = RoomPlacementData.Role.MAIN
        self.module_profile = None
        self.structural_prefab = None
        self.structural_turns = 0
        self.exterior_wall = -1
        self.exterior_id = ""
        self.exterior_offset = 0.0
        self.shape = RoomFootprint.Shape.RECTANGLE
        self.shape_rotation = 0


# dungeon/room_connection_data.gd
class RoomConnectionData:
    def __init__(self):
        self.stable_id = ""
        self.from_room_id = ""
        self.to_room_id = ""
        self.from_wall = RoomOpening.Wall.FRONT
        self.to_wall = RoomOpening.Wall.BACK
        self.clear_width = 1.6
        self.clear_height = 2.3
        self.route_points = []
        self.from_offset = 0.0
        self.to_offset = 0.0


# dungeon/dungeon_build_result.gd
class DungeonBuildResult:
    def __init__(self):
        self.success = False
        self.layout = None
        self.report = RoomValidationReport()
        self.seed = 0
        self.attempts = 0
        self.expansions = 0


# dungeon/dungeon_config.gd
class DungeonConfig:
    class Algorithm(IntEnum):
        CRITICAL_PATH = 0
        DEPTH_FIRST_TREE = 1
        RANDOM_FRONTIER_TREE = 2
        HALLWAY_HOUSE = 3

    def __init__(self):
        self.algorithm = DungeonConfig.Algorithm.CRITICAL_PATH
        self.floor_count = 1
        self.floor_height = 4.0
        self.stair_width = 1.8
        self.seed = 12345
        self.grid_size = Vector2i(12, 12)
        self.critical_path_min = 8
        self.critical_path_max = 10
        self.branch_count = 6
        self.loop_count = 0
        self.max_attempts = 12
        self.search_budget_per_attempt = 4000
        self.rectangle_weight = 10
        self.cross_weight = 0
        self.l_shape_weight = 0
        self.t_shape_weight = 0
        self.room_size = Vector3(8.0, 3.5, 8.0)
        self.wall_thickness = 0.2
        self.floor_thickness = 0.2
        self.ceiling_thickness = 0.2
        self.include_ceiling = True
        self.room_modules = []
        self.require_room_modules = False
        self.module_chance = 1.0
        self.structural_prefabs = []
        self.structural_prefab_chance = 0.70
        self.vary_room_sizes = False
        self.min_room_scale = 0.80
        self.max_room_scale = 1.00
        self.use_variable_grid_spacing = False
        self.min_corridor_gap = 1.0
        self.max_corridor_gap = 4.0
        self.enable_independent_room_offsets = False
        self.room_position_jitter = 0.75
        self.placement_attempts = 16
        self.enable_dogleg_corridors = False
        self.dogleg_frequency = 0.65
        self.enable_free_yaw_dungeons = False
        self.free_yaw_max_degrees = 24.0
        self.free_yaw_shift = 0.75
        self.free_yaw_candidates = 12
        self.free_yaw_search_budget = 3000
        self.enable_offgrid_socket_packing = False
        self.socket_pack_min_gap = 9.0
        self.socket_pack_max_gap = 13.0
        self.door_width = 1.6
        self.door_height = 2.3
        self.player_radius = 0.35
        self.player_height = 1.8
        self.generate_exterior_doors = True
        self.wall_material = None
        self.floor_material = None
        self.ceiling_material = None
        self.collision_layer = 1
        self.collision_mask = 1


# room_geometry_builder.gd
class RoomGeometryBuilder:
    EPSILON = 0.0001

    @staticmethod
    def validate(blueprint):
        report = RoomValidationReport()
        if blueprint is None:
            report.add_error("BLUEPRINT_MISSING", "Assign a RoomBlueprint resource.")
            return report
        size = blueprint.room_size
        if not size.is_finite() or size.x <= 0.0 or size.y <= 0.0 or size.z <= 0.0:
            report.add_error("ROOM_SIZE", "Room dimensions must be finite and positive.")
            return report
        if not is_finite(blueprint.wall_thickness) or blueprint.wall_thickness <= 0.0 or blueprint.wall_thickness * 2.0 >= min(size.x, size.z):
            report.add_error("WALL_THICKNESS", "Wall thickness must fit inside the room.")
        if not is_finite(blueprint.floor_thickness) or blueprint.floor_thickness <= 0.0:
            report.add_error("FLOOR_THICKNESS", "Floor thickness must be positive.")
        if not is_finite(blueprint.ceiling_thickness) or blueprint.ceiling_thickness <= 0.0:
            report.add_error("CEILING_THICKNESS", "Ceiling thickness must be positive.")
        if blueprint.agent_radius <= 0.0 or blueprint.agent_height <= 0.0:
            report.add_error("AGENT_METRICS", "Agent dimensions must be positive.")
        if not RoomFootprint.is_valid_shape(int(blueprint.shape)) or blueprint.shape_rotation < 0 or blueprint.shape_rotation > 3:
            report.add_error("ROOM_SHAPE", "Invalid shape or rotation.")
            return report
        seen_ids = {}
        for opening in blueprint.openings:
            if opening is None:
                report.add_error("OPENING_NULL", "Remove None entries from openings.")
                continue
            if not opening.enabled:
                continue
            if not opening.stable_id or (opening.stable_id in seen_ids):
                report.add_error("OPENING_ID", "Opening IDs must be nonempty and unique: %s" % opening.stable_id)
            seen_ids[opening.stable_id] = True
            along_x = opening.wall == RoomOpening.Wall.FRONT or opening.wall == RoomOpening.Wall.BACK
            wall_length = size.x if along_x else size.z - 2.0 * blueprint.wall_thickness
            if blueprint.shape != RoomFootprint.Shape.RECTANGLE:
                wall_length = (size.x if along_x else size.z) / 3.0
                if not RoomFootprint.supports_wall(blueprint.shape, blueprint.shape_rotation, opening.wall):
                    report.add_error("SHAPE_CONNECTOR", "Opening %s is not supported by the room silhouette." % opening.stable_id)
                if abs(opening.offset) > RoomGeometryBuilder.EPSILON:
                    report.add_error("SHAPE_OFFSET", "Nonrectangular rooms currently support centered outer-wall openings only.")
                if opening.width > wall_length - 2.0 * blueprint.wall_thickness:
                    report.add_error("SHAPE_CLEARANCE", "Opening %s is too wide for a silhouette wall section." % opening.stable_id)
            if not is_finite(opening.offset) or not is_finite(opening.width) or not is_finite(opening.height) or not is_finite(opening.sill_height):
                report.add_error("OPENING_FINITE", "Non-finite coordinates in %s" % opening.stable_id)
                continue
            if opening.width <= 0.0 or opening.height <= 0.0 or opening.sill_height < 0.0:
                report.add_error("OPENING_SIZE", "Opening %s has invalid dimensions." % opening.stable_id)
                continue
            if abs(opening.offset) + opening.width * 0.5 > wall_length * 0.5 - blueprint.wall_thickness - RoomGeometryBuilder.EPSILON:
                report.add_error("OPENING_MARGIN", "Opening %s is too near a wall end." % opening.stable_id)
            if opening.sill_height + opening.height > size.y - RoomGeometryBuilder.EPSILON:
                report.add_error("OPENING_TOP", "Opening %s extends beyond the room ceiling." % opening.stable_id)
            if opening.kind == RoomOpening.Kind.DOOR or opening.kind == RoomOpening.Kind.ARCH:
                if abs(opening.sill_height) > RoomGeometryBuilder.EPSILON:
                    report.add_error("DOOR_SILL", "Walkable opening %s must start at floor level." % opening.stable_id)
                if opening.width + RoomGeometryBuilder.EPSILON < 2.0 * blueprint.agent_radius:
                    report.add_error("DOOR_WIDTH", "Opening %s is narrower than the player diameter." % opening.stable_id)
                if opening.height + RoomGeometryBuilder.EPSILON < blueprint.agent_height:
                    report.add_error("DOOR_HEIGHT", "Opening %s has insufficient standing clearance." % opening.stable_id)
        for i in range(len(blueprint.openings)):
            a = blueprint.openings[i]
            if a is None or not a.enabled:
                continue
            for j in range(i + 1, len(blueprint.openings)):
                b = blueprint.openings[j]
                if b is None or not b.enabled or a.wall != b.wall:
                    continue
                horizontal_overlap = abs(a.offset - b.offset) < (a.width + b.width) * 0.5 - RoomGeometryBuilder.EPSILON
                vertical_overlap = a.sill_height < b.sill_height + b.height - RoomGeometryBuilder.EPSILON and b.sill_height < a.sill_height + a.height - RoomGeometryBuilder.EPSILON
                if horizontal_overlap and vertical_overlap:
                    report.add_error("OPENINGS_OVERLAP", "Openings %s and %s intersect." % (a.stable_id, b.stable_id))
        return report


# dungeon/dungeon_spatial_embedder.gd
class DungeonSpatialEmbedder:
    EPS = 0.001

    @staticmethod
    def embed(config, layout, rng):
        layout.column_positions = []
        layout.row_positions = []
        if not config.use_variable_grid_spacing:
            return
        layout.column_positions = DungeonSpatialEmbedder._make_axis(layout.grid_size.x, layout.room_size.x, config.min_corridor_gap, config.max_corridor_gap, rng)
        layout.row_positions = DungeonSpatialEmbedder._make_axis(layout.grid_size.y, layout.room_size.z, config.min_corridor_gap, config.max_corridor_gap, rng)
        for room in layout.rooms:
            room.world_transform.origin = DungeonSpatialEmbedder.expected_origin(layout, room.cell)

    @staticmethod
    def expected_origin(layout, cell):
        x = float(cell.x) * layout.room_size.x
        z = float(cell.y) * layout.room_size.z
        if len(layout.column_positions) == layout.grid_size.x and cell.x >= 0 and cell.x < len(layout.column_positions):
            x = layout.column_positions[cell.x]
        if len(layout.row_positions) == layout.grid_size.y and cell.y >= 0 and cell.y < len(layout.row_positions):
            z = layout.row_positions[cell.y]
        return Vector3(x, 0.0, z)

    @staticmethod
    def validate(layout):
        report = RoomValidationReport()
        if layout is None:
            report.add_error("MISSING_LAYOUT", "No level layout supplied.")
            return report
        columns = len(layout.column_positions)
        rows = len(layout.row_positions)
        if columns == 0 and rows == 0:
            # Legacy scenes store no embedding arrays and imply a regular grid.
            return report
        if columns != layout.grid_size.x or rows != layout.grid_size.y:
            report.add_error("AXIS_COUNT", "Spatial arrays must each have one position per respective grid coordinate.")
            return report
        DungeonSpatialEmbedder._validate_axis(layout.column_positions, layout.room_size.x, "X", report)
        DungeonSpatialEmbedder._validate_axis(layout.row_positions, layout.room_size.z, "Z", report)
        return report

    @staticmethod
    def _make_axis(size, cell_size, min_gap, max_gap, rng):
        values = []
        values.append(0.0)
        for i in range(1, size):
            gap = clampf(snappedf(rng.randf_range(min_gap, max_gap), 0.25), min_gap, max_gap)
            values.append(values[-1] + cell_size + gap)
        return values

    @staticmethod
    def _validate_axis(values, cell_size, name, report):
        if not values or not is_finite(values[0]) or abs(values[0]) > DungeonSpatialEmbedder.EPS:
            report.add_error("AXIS_START", "%s spacing array must start at world coordinate zero." % name)
            return
        for i in range(1, len(values)):
            if not is_finite(values[i]) or values[i] - values[i - 1] < cell_size - DungeonSpatialEmbedder.EPS:
                report.add_error("AXIS_ORDER", "%s grid columns/rows overlap or contain non-finite positions at index %d." % (name, i))
                return


# dungeon/dungeon_corridor_router.gd
class DungeonCorridorRouter:
    EPS = 0.001

    @staticmethod
    def build_route(layout, edge, a, b):
        size_a = DungeonPlanner.actual_size(layout, a)
        size_b = DungeonPlanner.actual_size(layout, b)
        x_axis = edge.from_wall == RoomOpening.Wall.RIGHT or edge.from_wall == RoomOpening.Wall.LEFT
        sign_direction = -1.0 if edge.from_wall == RoomOpening.Wall.LEFT or edge.from_wall == RoomOpening.Wall.FRONT else 1.0
        p0 = Vector3(*a.world_transform.origin)
        p3 = Vector3(*b.world_transform.origin)
        if x_axis:
            p0.x += sign_direction * size_a.x * 0.5
            p3.x -= sign_direction * size_b.x * 0.5
            p0.z += edge.from_offset
            p3.z += edge.to_offset
        else:
            p0.z += sign_direction * size_a.z * 0.5
            p3.z -= sign_direction * size_b.z * 0.5
            p0.x += edge.from_offset
            p3.x += edge.to_offset
        p1 = Vector3(*p0)
        p2 = Vector3(*p3)
        if x_axis:
            p1.x = (p0.x + p3.x) * 0.5
            p2.x = p1.x
        else:
            p1.z = (p0.z + p3.z) * 0.5
            p2.z = p1.z
        return [p0, p1, p2, p3]

    @staticmethod
    def rectangles(layout, edge, route):
        shapes = []
        if len(route) != 4:
            return shapes
        half = edge.clear_width * 0.5 + layout.wall_thickness
        for i in range(3):
            start = route[i]
            finish = route[i + 1]
            span = finish - start
            if span.length() <= DungeonCorridorRouter.EPS:
                continue
            x_axis = abs(span.x) > abs(span.z)
            shapes.append({"center": (start + finish) * 0.5,
                "half": Vector2(abs(span.x) * 0.5 if x_axis else half, half if x_axis else abs(span.z) * 0.5)})
        # Include each corner's joint clearance so a capsule can actually turn.
        for index in [1, 2]:
            shapes.append({"center": route[index], "half": Vector2(half, half)})
        return shapes

    @staticmethod
    def validate_route(layout, edge, route, a, b):
        if len(route) != 4:
            return False
        expected = DungeonCorridorRouter.build_route(layout, edge, a, b)
        for i in range(4):
            if not route[i].is_finite() or route[i].distance_to(expected[i]) > DungeonCorridorRouter.EPS:
                return False
        delta = b.world_transform.origin - a.world_transform.origin
        x_axis = edge.from_wall == RoomOpening.Wall.RIGHT or edge.from_wall == RoomOpening.Wall.LEFT
        sign_direction = -1.0 if edge.from_wall == RoomOpening.Wall.LEFT or edge.from_wall == RoomOpening.Wall.FRONT else 1.0
        axial = delta.x if x_axis else delta.z
        sa = DungeonPlanner.actual_size(layout, a)
        sb = DungeonPlanner.actual_size(layout, b)
        span = (sa.x + sb.x) * 0.5 if x_axis else (sa.z + sb.z) * 0.5
        gap = axial * sign_direction - span
        # Short connectors cannot fit two turning junctions without intersecting
        # their own room walls. Try another seeded position instead.
        if gap < edge.clear_width + 2.0 * layout.wall_thickness + 0.1:
            return False
        # A selected dogleg may be nearly straight. Keep its route persisted:
        # rejecting a tiny lateral offset would cause unnecessary search failures.
        return True

    @staticmethod
    def overlap_xz(a, b):
        ca = a["center"]
        cb = b["center"]
        ha = a["half"]
        hb = b["half"]
        return abs(ca.x - cb.x) < ha.x + hb.x - DungeonCorridorRouter.EPS and abs(ca.z - cb.z) < ha.y + hb.y - DungeonCorridorRouter.EPS


# dungeon/dungeon_room_offset_solver.gd
class DungeonRoomOffsetSolver:
    EPS = 0.001

    @staticmethod
    def assign(config, layout, rng):
        layout.independent_room_offsets_enabled = config.enable_independent_room_offsets
        layout.maximum_room_offset = config.room_position_jitter if config.enable_independent_room_offsets else 0.0
        layout.dogleg_corridors_enabled = config.enable_dogleg_corridors
        if not config.enable_independent_room_offsets:
            return True
        # Route selection is seeded once per layout (not once per attempt).
        # Straight edges still enforce coaxial placement; routed edges may bend.
        routed_edges = {}
        for edge in layout.connections:
            routed_edges[edge.stable_id] = config.enable_dogleg_corridors and rng.randf() < config.dogleg_frequency
        x_groups = {}
        z_groups = {}
        for room in layout.rooms:
            x_groups[room.stable_id] = room.stable_id
            z_groups[room.stable_id] = room.stable_id
        for edge in layout.connections:
            if routed_edges.get(edge.stable_id, False):
                continue
            if edge.from_wall == RoomOpening.Wall.FRONT or edge.from_wall == RoomOpening.Wall.BACK:
                DungeonRoomOffsetSolver._join(x_groups, edge.from_room_id, edge.to_room_id)
            else:
                DungeonRoomOffsetSolver._join(z_groups, edge.from_room_id, edge.to_room_id)
        for attempt in range(config.placement_attempts):
            x_offsets = {}
            z_offsets = {}
            for room in layout.rooms:
                x_id = DungeonRoomOffsetSolver._find(x_groups, room.stable_id)
                z_id = DungeonRoomOffsetSolver._find(z_groups, room.stable_id)
                if x_id not in x_offsets:
                    x_offsets[x_id] = snappedf(rng.randf_range(-config.room_position_jitter, config.room_position_jitter), 0.05)
                if z_id not in z_offsets:
                    z_offsets[z_id] = snappedf(rng.randf_range(-config.room_position_jitter, config.room_position_jitter), 0.05)
                center = DungeonSpatialEmbedder.expected_origin(layout, room.cell)
                center.x += x_offsets[x_id]
                center.z += z_offsets[z_id]
                room.world_transform.origin = center
            for edge in layout.connections:
                edge.route_points = []
                if not routed_edges.get(edge.stable_id, False):
                    continue
                from_room = None
                to_room = None
                for room in layout.rooms:
                    if room.stable_id == edge.from_room_id:
                        from_room = room
                    elif room.stable_id == edge.to_room_id:
                        to_room = room
                if from_room is None or to_room is None:
                    continue
                route = DungeonCorridorRouter.build_route(layout, edge, from_room, to_room)
                if DungeonCorridorRouter.validate_route(layout, edge, route, from_room, to_room):
                    edge.route_points = route
            if DungeonRoomOffsetSolver.validate(layout).is_valid():
                return True
        return False

    @staticmethod
    def validate(layout):
        report = RoomValidationReport()
        if layout is None:
            report.add_error("MISSING_LAYOUT", "Missing level layout.")
            return report
        if layout.free_yaw_enabled:
            # General world-space route validation belongs to DungeonFreeYawRouter,
            # not the legacy axis/coaxial F2.5 validator.
            return report
        if not layout.independent_room_offsets_enabled:
            if layout.dogleg_corridors_enabled:
                report.add_error("OFFSET_REQUIRED", "Dogleg corridors require independent room offsets.")
            for edge in layout.connections:
                if edge.route_points:
                    report.add_error("UNEXPECTED_ROUTE", "Routed corridor requires independent room offsets.")
            return report
        if not is_finite(layout.maximum_room_offset) or layout.maximum_room_offset < 0.0 or layout.maximum_room_offset > 6.0:
            report.add_error("ROOM_OFFSET_LIMIT", "Persisted maximum room offset is outside safe bounds.")
            return report
        by_id = {}
        for room in layout.rooms:
            if room is None:
                report.add_error("NULL_ROOM", "Null room in spatial embedding.")
                return report
            by_id[room.stable_id] = room
            expected = DungeonSpatialEmbedder.expected_origin(layout, room.cell)
            displaced = room.world_transform.origin - expected
            if not displaced.is_finite() or abs(displaced.x) > layout.maximum_room_offset + DungeonRoomOffsetSolver.EPS or abs(displaced.z) > layout.maximum_room_offset + DungeonRoomOffsetSolver.EPS or abs(displaced.y) > DungeonRoomOffsetSolver.EPS or not room.world_transform.basis.is_equal_approx(Basis.IDENTITY):
                report.add_error("ROOM_OFFSET_BOUNDS", "%s has an invalid independent placement." % room.stable_id)
        corridors = []
        for edge in layout.connections:
            if edge.from_room_id not in by_id or edge.to_room_id not in by_id:
                report.add_error("MISSING_EDGE_ENDPOINT", "Edge %s refers to an absent room." % edge.stable_id)
                continue
            a = by_id[edge.from_room_id]
            b = by_id[edge.to_room_id]
            delta = b.world_transform.origin - a.world_transform.origin
            x_direction = edge.from_wall == RoomOpening.Wall.LEFT or edge.from_wall == RoomOpening.Wall.RIGHT
            if edge.route_points:
                if not layout.dogleg_corridors_enabled or not DungeonCorridorRouter.validate_route(layout, edge, edge.route_points, a, b):
                    report.add_error("INVALID_DOGLEG", "Invalid route or disabled routing on %s." % edge.stable_id)
                    continue
                for rect in DungeonCorridorRouter.rectangles(layout, edge, edge.route_points):
                    rect["id"] = edge.stable_id
                    rect["a"] = edge.from_room_id
                    rect["b"] = edge.to_room_id
                    corridors.append(rect)
                continue
            lateral = (delta.z + edge.to_offset - edge.from_offset) if x_direction else (delta.x + edge.to_offset - edge.from_offset)
            if abs(lateral) > DungeonRoomOffsetSolver.EPS:
                report.add_error("UNALIGNED_PORTAL", "Door sockets on edge %s are no longer coaxial." % edge.stable_id)
                continue
            expected_sign = -1.0 if edge.from_wall == RoomOpening.Wall.LEFT or edge.from_wall == RoomOpening.Wall.FRONT else 1.0
            axial = delta.x if x_direction else delta.z
            size_a = DungeonPlanner.actual_size(layout, a)
            size_b = DungeonPlanner.actual_size(layout, b)
            extent_a = size_a.x if x_direction else size_a.z
            extent_b = size_b.x if x_direction else size_b.z
            gap = abs(axial) - 0.5 * (extent_a + extent_b)
            if axial * expected_sign < -DungeonRoomOffsetSolver.EPS or gap < -DungeonRoomOffsetSolver.EPS:
                report.add_error("NEGATIVE_CORRIDOR_GAP", "Edge %s would reverse or overlap its connected room walls." % edge.stable_id)
                continue
            if gap <= DungeonRoomOffsetSolver.EPS:
                continue
            p0 = Vector3(*a.world_transform.origin)
            p1 = Vector3(*b.world_transform.origin)
            if x_direction:
                p0.z += edge.from_offset
                p1.z += edge.to_offset
            else:
                p0.x += edge.from_offset
                p1.x += edge.to_offset
            signed_axis = 1.0 if axial >= 0.0 else -1.0
            if x_direction:
                p0.x += signed_axis * extent_a * 0.5
                p1.x -= signed_axis * extent_b * 0.5
            else:
                p0.z += signed_axis * extent_a * 0.5
                p1.z -= signed_axis * extent_b * 0.5
            half_width = edge.clear_width * 0.5 + layout.wall_thickness
            width = gap * 0.5 if x_direction else half_width
            depth = half_width if x_direction else gap * 0.5
            corridors.append({"id": edge.stable_id, "a": edge.from_room_id, "b": edge.to_room_id, "center": (p0 + p1) * 0.5, "half": Vector2(width, depth)})
        for corridor in corridors:
            for room in layout.rooms:
                if room.stable_id == corridor["a"] or room.stable_id == corridor["b"]:
                    continue
                size = DungeonPlanner.actual_size(layout, room)
                if DungeonOrientedBounds.overlaps(
                    DungeonOrientedBounds.corridor(corridor["center"], corridor["half"]),
                    DungeonOrientedBounds.room(room, size)
                ):
                    report.add_error("CORRIDOR_ROOM_OVERLAP", "Connector %s crosses an unrelated room %s." % (corridor["id"], room.stable_id))
                    break
        for i in range(len(corridors)):
            for j in range(i + 1, len(corridors)):
                a = corridors[i]
                b = corridors[j]
                if a["a"] == b["a"] or a["a"] == b["b"] or a["b"] == b["a"] or a["b"] == b["b"]:
                    continue
                if DungeonOrientedBounds.overlaps(DungeonOrientedBounds.corridor(a["center"], a["half"]), DungeonOrientedBounds.corridor(b["center"], b["half"])):
                    report.add_error("CORRIDOR_CROSSING", "Unconnected corridors %s and %s physically intersect." % (a["id"], b["id"]))
        return report

    @staticmethod
    def _overlaps_xz(a, half_a, b, half_b):
        return abs(a.x - b.x) < half_a.x + half_b.x - DungeonRoomOffsetSolver.EPS and abs(a.z - b.z) < half_a.y + half_b.y - DungeonRoomOffsetSolver.EPS

    @staticmethod
    def _find(parent, room_id):
        candidate = parent[room_id]
        while candidate != parent[candidate]:
            candidate = parent[candidate]
        return candidate

    @staticmethod
    def _join(parent, a, b):
        x = DungeonRoomOffsetSolver._find(parent, a)
        y = DungeonRoomOffsetSolver._find(parent, b)
        if x != y:
            parent[y] = x


# dungeon/dungeon_socket_offset_placer.gd
class DungeonSocketOffsetPlacer:
    EPS = 0.001

    @staticmethod
    def resolve(layout):
        original_routes = {}
        for edge in layout.connections:
            original_routes[edge.stable_id] = edge.route_points.copy()
            edge.from_offset = 0.0
            edge.to_offset = 0.0
        for room in layout.rooms:
            room.exterior_offset = 0.0
        # No behavioral change for existing F2.7 scenes using centered prefabs.
        for room in layout.rooms:
            if room.structural_prefab is None:
                continue
            DungeonSocketOffsetPlacer._set_profile_offsets(layout, room)
            if not DungeonSocketOffsetPlacer._rebuild_routes(layout, original_routes) or not DungeonRoomOffsetSolver.validate(layout).is_valid():
                # Do not output a prefab that would create a diagonal straight
                # corridor, collide with a neighbor, or fail a required dogleg.
                room.structural_prefab = None
                room.structural_turns = 0
                DungeonSocketOffsetPlacer._set_profile_offsets(layout, room)
                DungeonSocketOffsetPlacer._rebuild_routes(layout, original_routes)

    @staticmethod
    def _set_profile_offsets(layout, room):
        profile = room.structural_prefab
        room.exterior_offset = profile.rotated_socket_offset(room.exterior_wall, room.structural_turns) if profile is not None and room.exterior_wall >= 0 else 0.0
        for edge in layout.connections:
            if edge.from_room_id == room.stable_id:
                edge.from_offset = profile.rotated_socket_offset(edge.from_wall, room.structural_turns) if profile is not None else 0.0
            elif edge.to_room_id == room.stable_id:
                edge.to_offset = profile.rotated_socket_offset(edge.to_wall, room.structural_turns) if profile is not None else 0.0

    @staticmethod
    def _rebuild_routes(layout, original_routes):
        rooms = {}
        for room in layout.rooms:
            rooms[room.stable_id] = room
        for edge in layout.connections:
            a = rooms[edge.from_room_id]
            b = rooms[edge.to_room_id]
            lateral = b.world_transform.origin.z - a.world_transform.origin.z + edge.to_offset - edge.from_offset if edge.from_wall == RoomOpening.Wall.RIGHT or edge.from_wall == RoomOpening.Wall.LEFT else b.world_transform.origin.x - a.world_transform.origin.x + edge.to_offset - edge.from_offset
            original = original_routes[edge.stable_id]
            if not original and abs(lateral) <= DungeonSocketOffsetPlacer.EPS:
                edge.route_points = []
            else:
                if not layout.dogleg_corridors_enabled:
                    return False
                route = DungeonCorridorRouter.build_route(layout, edge, a, b)
                if not DungeonCorridorRouter.validate_route(layout, edge, route, a, b):
                    return False
                edge.route_points = route
        return True


# dungeon/dungeon_oriented_bounds.gd
class DungeonOrientedBounds:
    EPS = 0.0001

    @staticmethod
    def rectangle(center, size, basis=Basis.IDENTITY):
        x = Vector2(basis.x.x, basis.x.z).normalized()
        z = Vector2(basis.z.x, basis.z.z).normalized()
        return {"center": Vector2(center.x, center.z), "half": size * 0.5, "x_axis": x, "z_axis": z}

    @staticmethod
    def room(room_data, extent):
        return DungeonOrientedBounds.rectangle(room_data.world_transform.origin, Vector2(extent.x, extent.z), room_data.world_transform.basis)

    @staticmethod
    def corridor(center, half_extent, basis=Basis.IDENTITY):
        return DungeonOrientedBounds.rectangle(center, half_extent * 2.0, basis)

    @staticmethod
    def overlaps(a, b, clearance=0.0):
        # Separating-axis theorem: four normals suffice for rectangles. Tangency
        # counts as clear, avoiding false positive at deliberate socket seams.
        d = b["center"] - a["center"]
        for axis in [a["x_axis"], a["z_axis"], b["x_axis"], b["z_axis"]]:
            radius_a = DungeonOrientedBounds._radius(a, axis)
            radius_b = DungeonOrientedBounds._radius(b, axis)
            if abs(d.dot(axis)) >= radius_a + radius_b + clearance - DungeonOrientedBounds.EPS:
                return False
        return True

    @staticmethod
    def contains_point(rect, point, inset=0.0):
        delta = Vector2(point.x, point.z) - (rect["center"])
        x = rect["x_axis"]
        z = rect["z_axis"]
        half = rect["half"]
        return abs(delta.dot(x)) <= half.x - inset + DungeonOrientedBounds.EPS and abs(delta.dot(z)) <= half.y - inset + DungeonOrientedBounds.EPS

    @staticmethod
    def _radius(rect, axis):
        half = rect["half"]
        x = rect["x_axis"]
        z = rect["z_axis"]
        return abs(x.dot(axis)) * half.x + abs(z.dot(axis)) * half.y


# dungeon/dungeon_free_yaw_router.gd
class DungeonFreeYawRouter:
    EPS = 0.005

    @staticmethod
    def socket_pose(layout, room, wall, offset):
        size = DungeonPlanner.actual_size(layout, room)
        point = Vector3.ZERO
        normal = Vector3.ZERO
        match wall:
            case RoomOpening.Wall.FRONT:
                point = Vector3(offset, 0.0, -size.z * 0.5)
                normal = Vector3.FORWARD
            case RoomOpening.Wall.BACK:
                point = Vector3(offset, 0.0, size.z * 0.5)
                normal = Vector3.BACK
            case RoomOpening.Wall.LEFT:
                point = Vector3(-size.x * 0.5, 0.0, offset)
                normal = Vector3.LEFT
            case RoomOpening.Wall.RIGHT:
                point = Vector3(size.x * 0.5, 0.0, offset)
                normal = Vector3.RIGHT
        yaw = atan2(-normal.x, -normal.z)
        return room.world_transform * Transform3D(Basis(Vector3.UP, yaw), point)

    @staticmethod
    def build_route(layout, edge, a, b):
        from_pose = DungeonFreeYawRouter.socket_pose(layout, a, edge.from_wall, edge.from_offset)
        to_pose = DungeonFreeYawRouter.socket_pose(layout, b, edge.to_wall, edge.to_offset)
        start = from_pose.origin
        end = to_pose.origin
        direction_a = (from_pose.basis * Vector3.FORWARD).normalized()
        direction_b = (to_pose.basis * Vector3.FORWARD).normalized()
        stub = edge.clear_width * 0.5 + layout.wall_thickness + 1.35
        return [start, start + direction_a * stub, end + direction_b * stub, end]

    @staticmethod
    def valid_route(layout, edge, route, a, b):
        if len(route) != 4 or edge.clear_width < layout.player_radius * 2.0 + 0.1:
            return False
        expected = DungeonFreeYawRouter.build_route(layout, edge, a, b)
        for i in range(4):
            if not route[i].is_finite() or route[i].distance_to(expected[i]) > DungeonFreeYawRouter.EPS:
                return False
        dir_first = route[1] - route[0]
        dir_mid = route[2] - route[1]
        dir_last = route[3] - route[2]
        if dir_first.length() < edge.clear_width or dir_mid.length() < edge.clear_width * 1.5 or dir_last.length() < edge.clear_width:
            return False
        # Both doorway stubs must move away from their wall into the exterior.
        from_out = DungeonFreeYawRouter.socket_pose(layout, a, edge.from_wall, edge.from_offset).basis * Vector3.FORWARD
        to_out = DungeonFreeYawRouter.socket_pose(layout, b, edge.to_wall, edge.to_offset).basis * Vector3.FORWARD
        if dir_first.normalized().dot(from_out) < 0.999 or (-dir_last).normalized().dot(to_out) < 0.999:
            return False
        # Reject self-folding connectors or hairpins that cannot accommodate a capsule.
        if dir_first.normalized().dot(dir_mid.normalized()) < -0.45 or dir_mid.normalized().dot(dir_last.normalized()) < -0.45:
            return False
        # The corridor must not pierce its OWN source/target through a different
        # wall. The first segment is allowed to touch only its source socket and
        # the last segment only its destination socket. All other envelopes must
        # remain outside both solid room footprints, even when yaw > 90 degrees.
        a_obb = DungeonOrientedBounds.room(a, DungeonPlanner.actual_size(layout, a))
        b_obb = DungeonOrientedBounds.room(b, DungeonPlanner.actual_size(layout, b))
        regions = DungeonFreeYawRouter.envelopes(layout, edge, route)
        for i in range(len(regions)):
            if i != 0 and DungeonOrientedBounds.overlaps(regions[i], a_obb):
                return False
            if i != 2 and DungeonOrientedBounds.overlaps(regions[i], b_obb):
                return False
        return True

    @staticmethod
    def envelopes(layout, edge, route):
        result = []
        if len(route) != 4:
            return result
        width = edge.clear_width + layout.wall_thickness * 2.0
        for i in range(3):
            delta = route[i + 1] - route[i]
            yaw = atan2(-delta.x, -delta.z)
            result.append(DungeonOrientedBounds.rectangle((route[i] + route[i + 1]) * 0.5, Vector2(width, delta.length()), Basis(Vector3.UP, yaw)))
        for i in [1, 2]:
            # Enclose the turn swept by the capsule between angled segments.
            result.append(DungeonOrientedBounds.rectangle(route[i], Vector2(width * 1.45, width * 1.45)))
        return result

    @staticmethod
    def validate(layout):
        report = RoomValidationReport()
        if layout is None:
            report.add_error("MISSING_LAYOUT", "No free-yaw layout supplied.")
            return report
        if not layout.free_yaw_enabled:
            return report
        if not is_finite(layout.maximum_yaw_degrees) or layout.maximum_yaw_degrees < 0.0 or layout.maximum_yaw_degrees > 180.0 or not is_finite(layout.maximum_free_yaw_shift) or layout.maximum_free_yaw_shift < 0.0 or layout.maximum_free_yaw_shift > 5.0:
            report.add_error("FREE_YAW_CONTRACT", "Persisted yaw or placement bounds are invalid.")
            return report
        if layout.offgrid_socket_packing_enabled and (not is_finite(layout.maximum_socket_pack_gap) or layout.maximum_socket_pack_gap < 7.0 or layout.maximum_socket_pack_gap > 30.0):
            report.add_error("OFFGRID_GAP_CONTRACT", "The off-grid socket placement's persisted search bounds are invalid.")
        by_id = {}
        for room in layout.rooms:
            if room is None:
                report.add_error("NULL_ROOM", "Null room in free-yaw layout.")
                return report
            by_id[room.stable_id] = room
            expected = DungeonSpatialEmbedder.expected_origin(layout, room.cell)
            delta = room.world_transform.origin - expected
            max_offset = layout.maximum_room_offset + layout.maximum_free_yaw_shift + DungeonFreeYawRouter.EPS
            invalid_position = not room.world_transform.origin.is_finite() or abs(delta.y) > DungeonFreeYawRouter.EPS
            if layout.offgrid_socket_packing_enabled:
                invalid_position = invalid_position or abs(room.world_transform.origin.x) > 100000.0 or abs(room.world_transform.origin.z) > 100000.0
            else:
                invalid_position = invalid_position or abs(delta.x) > max_offset or abs(delta.z) > max_offset
            if invalid_position or not DungeonYawDockingSolver._rigid_yaw(room.world_transform):
                report.add_error("FREE_YAW_POSE", "Room has invalid off-grid transform: %s." % room.stable_id)
            radians = room.world_transform.basis.get_euler().y
            if abs(rad_to_deg(radians)) > layout.maximum_yaw_degrees + 0.05:
                report.add_error("FREE_YAW_BOUND", "Room yaw exceeds the configured limit: %s." % room.stable_id)
        walls = []
        for edge in layout.connections:
            if edge.from_room_id not in by_id or edge.to_room_id not in by_id:
                report.add_error("FREE_YAW_ENDPOINT", "Missing room endpoint.")
                continue
            a = by_id[edge.from_room_id]
            b = by_id[edge.to_room_id]
            if not DungeonFreeYawRouter.valid_route(layout, edge, edge.route_points, a, b):
                report.add_error("FREE_YAW_ROUTE", "Physical rotated socket route invalid: %s." % edge.stable_id)
                continue
            for rect in DungeonFreeYawRouter.envelopes(layout, edge, edge.route_points):
                walls.append({"shape": rect, "edge": edge.stable_id, "from": edge.from_room_id, "to": edge.to_room_id})
        for room in layout.rooms:
            size = DungeonPlanner.actual_size(layout, room)
            obb = DungeonOrientedBounds.room(room, size)
            for rect in walls:
                if rect["from"] == room.stable_id or rect["to"] == room.stable_id:
                    continue
                if DungeonOrientedBounds.overlaps(obb, rect["shape"]):
                    report.add_error("FREE_YAW_ROOM_CROSSING", "Unrelated connector %s crosses %s." % (rect["edge"], room.stable_id))
                    break
        for i in range(len(walls)):
            for j in range(i + 1, len(walls)):
                if walls[i]["edge"] == walls[j]["edge"]:
                    continue
                if walls[i]["from"] == walls[j]["from"] or walls[i]["from"] == walls[j]["to"] or walls[i]["to"] == walls[j]["from"] or walls[i]["to"] == walls[j]["to"]:
                    continue
                if DungeonOrientedBounds.overlaps(walls[i]["shape"], walls[j]["shape"]):
                    report.add_error("FREE_YAW_CORRIDOR_CROSSING", "Unrelated angled corridors collide: %s / %s." % (walls[i]["edge"], walls[j]["edge"]))
        return report


# dungeon/dungeon_free_yaw_placement.gd
class DungeonFreeYawPlacement:

    @staticmethod
    def assign(config, layout, rng):
        layout.free_yaw_enabled = config.enable_free_yaw_dungeons
        layout.maximum_yaw_degrees = config.free_yaw_max_degrees if config.enable_free_yaw_dungeons else 0.0
        layout.maximum_free_yaw_shift = config.free_yaw_shift if config.enable_free_yaw_dungeons else 0.0
        layout.offgrid_socket_packing_enabled = config.enable_offgrid_socket_packing
        layout.maximum_socket_pack_gap = config.socket_pack_max_gap if config.enable_offgrid_socket_packing else 0.0
        if not config.enable_free_yaw_dungeons:
            return True
        origins = {}
        for room in layout.rooms:
            origins[room.stable_id] = room.world_transform.origin
        assigned = {}
        budget = [config.free_yaw_search_budget]
        succeeded = None
        if config.enable_offgrid_socket_packing:
            succeeded = DungeonSocketGraphPacker.assign(config, layout, rng)
            if succeeded:
                for room in layout.rooms:
                    assigned[room.stable_id] = room
        else:
            succeeded = DungeonFreeYawPlacement._search(layout, rng, origins, assigned, 0, budget, config.free_yaw_candidates, config.free_yaw_max_degrees, config.free_yaw_shift)
        if not succeeded:
            for room in layout.rooms:
                room.world_transform = Transform3D(Basis.IDENTITY, origins[room.stable_id])
            return False
        for edge in layout.connections:
            a = assigned[edge.from_room_id]
            b = assigned[edge.to_room_id]
            edge.route_points = DungeonFreeYawRouter.build_route(layout, edge, a, b)
        return DungeonFreeYawRouter.validate(layout).is_valid()

    @staticmethod
    def _search(layout, rng, origins, assigned, index, budget, candidates, max_yaw, max_shift):
        if index >= len(layout.rooms):
            return True
        current = layout.rooms[index]
        base = origins[current.stable_id]
        for trial in range(candidates):
            if budget[0] <= 0:
                return False
            budget[0] -= 1
            degrees = snappedf(rng.randf_range(-max_yaw, max_yaw), 0.5)
            shift_x = snappedf(rng.randf_range(-max_shift, max_shift), 0.25)
            shift_z = snappedf(rng.randf_range(-max_shift, max_shift), 0.25)
            # Baseline is a deterministic safe fallback after exploring real yaw
            # variants; do not use it on the first candidate.
            if trial == candidates - 1:
                degrees = 0.0
                shift_x = 0.0
                shift_z = 0.0
            current.world_transform = Transform3D(Basis(Vector3.UP, deg_to_rad(degrees)), base + Vector3(shift_x, 0.0, shift_z))
            if not DungeonFreeYawPlacement._fits(layout, current, assigned):
                continue
            assigned[current.stable_id] = current
            if DungeonFreeYawPlacement._search(layout, rng, origins, assigned, index + 1, budget, candidates, max_yaw, max_shift):
                return True
            assigned.pop(current.stable_id, None)
        current.world_transform = Transform3D(Basis.IDENTITY, base)
        return False

    @staticmethod
    def _fits(layout, candidate, assigned):
        candidate_box = DungeonOrientedBounds.room(candidate, DungeonPlanner.actual_size(layout, candidate))
        for key in assigned:
            other = assigned[key]
            if DungeonOrientedBounds.overlaps(candidate_box, DungeonOrientedBounds.room(other, DungeonPlanner.actual_size(layout, other))):
                return False
        segments = []
        for edge in layout.connections:
            if edge.from_room_id not in assigned and edge.from_room_id != candidate.stable_id:
                continue
            if edge.to_room_id not in assigned and edge.to_room_id != candidate.stable_id:
                continue
            a = candidate if edge.from_room_id == candidate.stable_id else assigned[edge.from_room_id]
            b = candidate if edge.to_room_id == candidate.stable_id else assigned[edge.to_room_id]
            points = DungeonFreeYawRouter.build_route(layout, edge, a, b)
            if not DungeonFreeYawRouter.valid_route(layout, edge, points, a, b):
                return False
            for rectangle in DungeonFreeYawRouter.envelopes(layout, edge, points):
                segments.append({"edge": edge.stable_id, "a": a.stable_id, "b": b.stable_id, "bounds": rectangle})
        for fragment in segments:
            for key in assigned:
                if key == fragment["a"] or key == fragment["b"]:
                    continue
                room = assigned[key]
                if DungeonOrientedBounds.overlaps(fragment["bounds"], DungeonOrientedBounds.room(room, DungeonPlanner.actual_size(layout, room))):
                    return False
            if fragment["a"] != candidate.stable_id and fragment["b"] != candidate.stable_id and DungeonOrientedBounds.overlaps(fragment["bounds"], candidate_box):
                return False
        for i in range(len(segments)):
            for j in range(i + 1, len(segments)):
                aa = segments[i]
                bb = segments[j]
                if aa["edge"] == bb["edge"] or aa["a"] == bb["a"] or aa["a"] == bb["b"] or aa["b"] == bb["a"] or aa["b"] == bb["b"]:
                    continue
                if DungeonOrientedBounds.overlaps(aa["bounds"], bb["bounds"]):
                    return False
        return True


# dungeon/dungeon_socket_graph_packer.gd
class DungeonSocketGraphPacker:

    @staticmethod
    def assign(config, layout, rng):
        original = {}
        for room in layout.rooms:
            original[room.stable_id] = room.world_transform
        assigned = {}
        budget = [config.free_yaw_search_budget]
        if not DungeonSocketGraphPacker._search(layout, rng, assigned, 0, budget, config):
            for room in layout.rooms:
                room.world_transform = original[room.stable_id]
            return False
        return True

    @staticmethod
    def _search(layout, rng, placed, index, budget, config):
        if index >= len(layout.rooms):
            return True
        room = layout.rooms[index]
        parent = None
        link = None
        parent_wall = -1
        child_wall = -1
        child_offset = 0.0
        parent_offset = 0.0
        if index > 0:
            # Branches are appended after their parent and every critical-path
            # room is appended after its predecessor, so a seeded DFS always has
            # at least one already placed socket to attach to.
            for edge in layout.connections:
                if edge.from_room_id == room.stable_id and (edge.to_room_id in placed):
                    parent = placed[edge.to_room_id]
                    link = edge
                    parent_wall = edge.to_wall
                    parent_offset = edge.to_offset
                    child_wall = edge.from_wall
                    child_offset = edge.from_offset
                    break
                if edge.to_room_id == room.stable_id and (edge.from_room_id in placed):
                    parent = placed[edge.from_room_id]
                    link = edge
                    parent_wall = edge.from_wall
                    parent_offset = edge.from_offset
                    child_wall = edge.to_wall
                    child_offset = edge.to_offset
                    break
            if parent is None or link is None:
                return False
        for trial in range(config.free_yaw_candidates):
            if budget[0] <= 0:
                return False
            budget[0] -= 1
            yaw = None
            position = Vector3.ZERO
            if parent is None:
                yaw = snappedf(rng.randf_range(-config.free_yaw_max_degrees, config.free_yaw_max_degrees), 0.5)
            else:
                parent_yaw = rad_to_deg(parent.world_transform.basis.get_euler().y)
                relative = rng.randf_range(-min(config.free_yaw_max_degrees, 35.0), min(config.free_yaw_max_degrees, 35.0))
                yaw = clampf(snappedf(parent_yaw + relative, 0.5), -config.free_yaw_max_degrees, config.free_yaw_max_degrees)
                world_port = DungeonFreeYawRouter.socket_pose(layout, parent, parent_wall, parent_offset)
                outward = world_port.basis * Vector3.FORWARD
                tangent = world_port.basis * Vector3.RIGHT
                distance = snappedf(rng.randf_range(config.socket_pack_min_gap, config.socket_pack_max_gap), 0.25)
                sideways = snappedf(rng.randf_range(-config.free_yaw_shift, config.free_yaw_shift), 0.25)
                desired_port = world_port.origin + outward * distance + tangent * sideways
                old_transform = room.world_transform
                room.world_transform = Transform3D()
                local_port = DungeonFreeYawRouter.socket_pose(layout, room, child_wall, child_offset).origin
                room.world_transform = old_transform
                position = desired_port - Basis(Vector3.UP, deg_to_rad(yaw)) * local_port
            room.world_transform = Transform3D(Basis(Vector3.UP, deg_to_rad(yaw)), position)
            if not DungeonFreeYawPlacement._fits(layout, room, placed):
                continue
            placed[room.stable_id] = room
            if DungeonSocketGraphPacker._search(layout, rng, placed, index + 1, budget, config):
                return True
            placed.pop(room.stable_id, None)
        return False


# dungeon/dungeon_topology_algorithms.gd
class DungeonTopologyAlgorithms:

    @staticmethod
    def create(config, rng):
        if config.algorithm == DungeonConfig.Algorithm.HALLWAY_HOUSE:
            return DungeonTopologyAlgorithms._house(config, rng)
        cells = [Vector2i.ZERO]
        parents = [-1]
        occupied = {Vector2i.ZERO: 0}
        active = [0]
        target = config.critical_path_max + config.branch_count
        while len(cells) < target and active:
            slot = len(active) - 1
            if config.algorithm == DungeonConfig.Algorithm.RANDOM_FRONTIER_TREE:
                slot = rng.randi_range(0, len(active) - 1)
            parent = active[slot]
            options = []
            for direction in DungeonPlanner._shuffled_directions(rng):
                cell = cells[parent] + direction
                if DungeonPlanner._inside(cell, config.grid_size) and cell not in occupied:
                    options.append(cell)
            if not options:
                active.pop(slot)
                continue
            chosen = options[0]
            occupied[chosen] = len(cells)
            active.append(len(cells))
            cells.append(chosen)
            parents.append(parent)
        if len(cells) != target:
            return None
        path = [cells[0], cells[1]]
        layout = DungeonPlanner._assemble_path(config, path)
        layout.rooms.clear()
        layout.connections.clear()
        for i in range(len(cells)):
            layout.rooms.append(DungeonPlanner._make_room(layout, cells[i], RoomPlacementData.Role.BRANCH))
            if i > 0:
                layout.connections.append(DungeonPlanner._make_connection(
                    config, layout.rooms[parents[i]], layout.rooms[i], len(layout.connections)))
        layout.expected_room_count = target
        if not DungeonPlanner._add_loops(config, layout, occupied, rng):
            return None
        # BFS records the actual shortest path, including any added shortcuts.
        adjacency = {}
        for room in layout.rooms:
            adjacency[room.stable_id] = []
        for edge in layout.connections:
            adjacency[edge.from_room_id].append(edge.to_room_id)
            adjacency[edge.to_room_id].append(edge.from_room_id)
        queue = [layout.rooms[0].stable_id]
        previous = {queue[0]: ""}
        cursor = 0
        while cursor < len(queue):
            current = queue[cursor]
            cursor += 1
            for neighbor in adjacency[current]:
                if neighbor not in previous:
                    previous[neighbor] = current
                    queue.append(neighbor)
        ids = []
        last = queue[-1]
        while last:
            ids.insert(0, last)
            last = previous[last]
        if len(ids) < config.critical_path_min:
            return None
        layout.critical_path_ids = list(ids)
        layout.entrance_id = ids[0]
        layout.exit_id = ids[-1]
        # Existing exterior selection addresses the main path first.
        reordered = []
        for id in ids:
            for room in layout.rooms:
                if room.stable_id == id:
                    room.role = RoomPlacementData.Role.MAIN
                    reordered.append(room)
        for room in layout.rooms:
            if room.stable_id not in ids:
                reordered.append(room)
        layout.rooms = reordered
        layout.rooms[0].role = RoomPlacementData.Role.ENTRANCE
        layout.rooms[len(ids) - 1].role = RoomPlacementData.Role.EXIT
        return layout

    @staticmethod
    def _house(config, rng):
        path = []
        for row in range(config.grid_size.y):
            path.append(Vector2i(1, row))
        layout = DungeonPlanner._assemble_path(config, path)
        for hall in layout.rooms:
            hall.purpose = "hallway"
        uses = ["living_room", "kitchen", "bedroom", "bathroom", "study", "storage"]
        for i in range(len(uses) - 1, 0, -1):
            swap = rng.randi_range(0, i)
            value = uses[i]
            uses[i] = uses[swap]
            uses[swap] = value
        for row in range(config.grid_size.y):
            for side in [0, 2]:
                room = DungeonPlanner._make_room(layout, Vector2i(side, row), RoomPlacementData.Role.BRANCH)
                room.purpose = uses[(row * 2 + (0 if side == 0 else 1)) % len(uses)]
                layout.rooms.append(room)
                layout.connections.append(DungeonPlanner._make_connection(config, layout.rooms[row], room, len(layout.connections)))
        layout.expected_room_count = len(layout.rooms)
        return layout


# dungeon/dungeon_planner.gd
class DungeonPlanner:
    DIRECTIONS = [
        Vector2i.RIGHT, Vector2i.LEFT, Vector2i.UP, Vector2i.DOWN
    ]
    MAX_GRID_SIDE = 64

    @staticmethod
    def generate_layout(config):
        result = DungeonBuildResult()
        if config is None:
            result.report.add_error("CONFIG_MISSING", "Assign a DungeonConfig.")
            return result
        if config.floor_count != 1:
            return BuildingPlanner.generate(config)
        result.seed = config.seed
        result.report = DungeonPlanner.validate_config(config)
        if not result.report.is_valid():
            return result
        rng = RandomNumberGenerator()
        rng.seed = config.seed
        for attempt in range(config.max_attempts):
            result.attempts = attempt + 1
            if config.algorithm != DungeonConfig.Algorithm.CRITICAL_PATH:
                alternative = DungeonTopologyAlgorithms.create(config, rng)
                report = DungeonPlanner._finish_layout(config, alternative, rng) if alternative is not None else None
                if report is not None and report.is_valid():
                    result.success = True
                    result.layout = alternative
                    result.report = report
                    return result
                continue
            target = rng.randi_range(config.critical_path_min, config.critical_path_max)
            start = Vector2i(rng.randi_range(0, config.grid_size.x - 1), rng.randi_range(0, config.grid_size.y - 1))
            path = [start]
            visited = {start: True}
            budget = [config.search_budget_per_attempt]
            if not DungeonPlanner._search_path(path, visited, config.grid_size, target, rng, budget):
                result.expansions += config.search_budget_per_attempt - budget[0]
                continue
            result.expansions += config.search_budget_per_attempt - budget[0]
            layout = DungeonPlanner._assemble_path(config, path)
            occupied = {}
            for i in range(len(layout.rooms)):
                occupied[layout.rooms[i].cell] = i
            if not DungeonPlanner._add_branches(config, layout, occupied, rng):
                continue
            if not DungeonPlanner._add_loops(config, layout, occupied, rng):
                continue
            report = DungeonPlanner._finish_layout(config, layout, rng)
            if report is not None and report.is_valid():
                result.success = True
                result.layout = layout
                result.report = report
                return result
        # Never expose invalid or partial layouts via BuildResult.
        result.report.add_error("LAYOUT_UNSATISFIABLE", "Unable to satisfy critical path, branches, loops and clearance in %d attempts, with budget %d per attempt (seed %d)." % (config.max_attempts, config.search_budget_per_attempt, config.seed))
        return result

    @staticmethod
    def _finish_layout(config, layout, rng):
        if not DungeonPlanner._assign_exterior_walls(layout, rng) or not DungeonPlanner._assign_room_shapes(config, layout, rng):
            return None
        DungeonPlanner._assign_room_sizes(config, layout, rng)
        DungeonSpatialEmbedder.embed(config, layout, rng)
        if not DungeonRoomOffsetSolver.assign(config, layout, rng):
            return None
        if not DungeonPlanner._assign_room_modules(config, layout, rng):
            return None
        DungeonPlanner._assign_structural_prefabs(config, layout, rng)
        DungeonSocketOffsetPlacer.resolve(layout)
        if not DungeonFreeYawPlacement.assign(config, layout, rng):
            return None
        return DungeonPlanner.validate_layout(layout)

    @staticmethod
    def validate_config(config):
        report = RoomValidationReport()
        if config is None:
            report.add_error("CONFIG_MISSING", "Assign a DungeonConfig.")
            return report
        if config.algorithm < 0 or config.algorithm > DungeonConfig.Algorithm.HALLWAY_HOUSE:
            report.add_error("ALGORITHM", "Select a supported topology algorithm.")
        if config.algorithm == DungeonConfig.Algorithm.HALLWAY_HOUSE:
            if config.grid_size.x != 3 or config.grid_size.y < 2 or config.grid_size.y > 12:
                report.add_error("HOUSE_GRID", "Hallway houses need three columns and 2–12 rows.")
            if config.critical_path_min > config.grid_size.y or config.loop_count != 0:
                report.add_error("HOUSE_PATH", "House critical minimum must fit the hall; loops must be zero.")
        grid = config.grid_size
        if grid.x < 1 or grid.y < 1 or grid.x > DungeonPlanner.MAX_GRID_SIDE or grid.y > DungeonPlanner.MAX_GRID_SIDE:
            report.add_error("GRID_SIZE", "Grid axes must be between 1 and %d." % DungeonPlanner.MAX_GRID_SIDE)
            return report
        cells = grid.x * grid.y
        if config.critical_path_min < 2 or config.critical_path_max < config.critical_path_min or config.critical_path_max > cells:
            report.add_error("CRITICAL_PATH", "Critical path range must fit the grid and contain at least two rooms.")
        if config.branch_count < 0 or (config.algorithm != DungeonConfig.Algorithm.HALLWAY_HOUSE and config.branch_count + config.critical_path_max > cells):
            report.add_error("BRANCH_CAPACITY", "Requested branches and maximum critical path do not fit the grid.")
        if config.loop_count < 0:
            report.add_error("LOOP_COUNT", "Loop count cannot be negative.")
        if config.max_attempts < 1 or config.max_attempts > 32 or config.search_budget_per_attempt < 1 or config.search_budget_per_attempt > 30000:
            report.add_error("SEARCH_BUDGET", "Search limits must be finite and within safety bounds.")
        if not config.room_size.is_finite() or config.room_size.x <= 0.0 or config.room_size.y <= 0.0 or config.room_size.z <= 0.0:
            report.add_error("ROOM_SIZE", "Room size must be finite and positive.")
            return report
        if not is_finite(config.wall_thickness) or config.wall_thickness <= 0.0 or config.wall_thickness * 2.0 >= min(config.room_size.x, config.room_size.z):
            report.add_error("WALL_THICKNESS", "Invalid wall thickness.")
        if not is_finite(config.door_width) or not is_finite(config.door_height) or config.door_width <= 0.0 or config.door_height <= 0.0:
            report.add_error("DOOR_DIMENSIONS", "Door dimensions must be finite and positive.")
        else:
            if config.door_width > min(config.room_size.x, config.room_size.z) - config.wall_thickness * 4.0:
                report.add_error("DOOR_FIT", "Door width exceeds the shortest available wall.")
            if config.door_height >= config.room_size.y:
                report.add_error("DOOR_FIT", "Door height must fit below the ceiling.")
            if config.player_radius <= 0.0 or config.door_width < config.player_radius * 2.0:
                report.add_error("PLAYER_WIDTH", "Door must clear the player capsule diameter.")
            if config.player_height <= 0.0 or config.door_height < config.player_height:
                report.add_error("PLAYER_HEIGHT", "Door must clear the standing player height.")
        if config.floor_thickness <= 0.0 or config.ceiling_thickness <= 0.0:
            report.add_error("SURFACE_THICKNESS", "Floor and ceiling thickness must be positive.")
        if config.use_variable_grid_spacing:
            if not is_finite(config.min_corridor_gap) or not is_finite(config.max_corridor_gap) or config.min_corridor_gap < 0.0 or config.max_corridor_gap > 30.0 or config.max_corridor_gap < config.min_corridor_gap:
                report.add_error("GRID_GAP", "Corridor gap range must be finite, ordered and inside [0, 30] meters.")
        if config.enable_offgrid_socket_packing:
            if not config.enable_free_yaw_dungeons:
                report.add_error("SOCKET_PACK_YAW_REQUIRED", "Off-grid socket packing requires free-yaw multiroom mode.")
            if not is_finite(config.socket_pack_min_gap) or not is_finite(config.socket_pack_max_gap) or config.socket_pack_min_gap < 7.0 or config.socket_pack_max_gap > 30.0 or config.socket_pack_max_gap < config.socket_pack_min_gap:
                report.add_error("SOCKET_PACK_GAP", "Off-grid socket gaps must be finite, ordered and between 7 and 30 meters.")
        if config.enable_free_yaw_dungeons and not config.enable_offgrid_socket_packing:
            if not config.use_variable_grid_spacing or config.min_corridor_gap < 7.0:
                report.add_error("YAW_SPACE_REQUIRED", "Free-yaw dungeon mode needs variable grid spacing with at least 7 m gap for safe three-leg angled connectors.")
            if not is_finite(config.free_yaw_max_degrees) or config.free_yaw_max_degrees < 0.0 or config.free_yaw_max_degrees > 180.0 or not is_finite(config.free_yaw_shift) or config.free_yaw_shift < 0.0 or config.free_yaw_shift > 3.0 or config.free_yaw_candidates < 4 or config.free_yaw_candidates > 32 or config.free_yaw_search_budget < 100 or config.free_yaw_search_budget > 20000:
                report.add_error("YAW_SOLVER_LIMITS", "Free-yaw angles, local shift and backtracking search must stay in finite bounded ranges.")
        if config.enable_dogleg_corridors:
            if not config.enable_independent_room_offsets:
                report.add_error("DOGLEG_OFFSETS_REQUIRED", "Enable independent room offsets before using dogleg corridors.")
            if not is_finite(config.dogleg_frequency) or config.dogleg_frequency < 0.0 or config.dogleg_frequency > 1.0:
                report.add_error("DOGLEG_FREQUENCY", "Dogleg frequency must be between 0 and 1.")
        if config.enable_independent_room_offsets:
            if not is_finite(config.room_position_jitter) or config.room_position_jitter < 0.0 or config.room_position_jitter > 6.0 or config.placement_attempts < 1 or config.placement_attempts > 64:
                report.add_error("OFFSET_CONFIGURATION", "Independent room placement jitter/attempts must remain in safe bounds.")
        if config.vary_room_sizes:
            if not is_finite(config.min_room_scale) or not is_finite(config.max_room_scale) or config.min_room_scale < 0.5 or config.max_room_scale > 1.0 or config.max_room_scale < config.min_room_scale:
                report.add_error("ROOM_SCALE", "Variable room scales must be between 0.5 and 1.0 and form an ordered range.")
            elif config.door_width + 2.0 * config.wall_thickness > min(config.room_size.x, config.room_size.z) * config.min_room_scale / 3.0 - 0.001 and config.cross_weight + config.l_shape_weight + config.t_shape_weight > 0:
                report.add_error("VARIABLE_DOOR_FIT", "The smallest nonrectangular room must fit the player doorway on its boundary tile.")
            elif config.door_width + 2.0 * config.wall_thickness > min(config.room_size.x, config.room_size.z) * config.min_room_scale - 0.001:
                report.add_error("VARIABLE_DOOR_FIT", "The smallest room must fit the door width.")
        seen_structural_ids = {}
        if not is_finite(config.structural_prefab_chance) or config.structural_prefab_chance < 0.0 or config.structural_prefab_chance > 1.0:
            report.add_error("STRUCTURAL_FREQUENCY", "Structural prefab chance must be between 0 and 1.")
        for profile in config.structural_prefabs:
            if profile is None:
                report.add_error("NULL_STRUCTURAL", "Remove None structural_prefabs entries.")
                continue
            checked = profile.validate()
            for error in checked.errors:
                report.add_error("INVALID_STRUCTURAL", "%s: %s" % (profile.stable_id, error))
            if (profile.stable_id in seen_structural_ids):
                report.add_error("DUPLICATE_STRUCTURAL_ID", "Structural prefab IDs must be unique.")
            seen_structural_ids[profile.stable_id] = True
        seen_module_ids = {}
        for module_profile in config.room_modules:
            if module_profile is None:
                report.add_error("NULL_MODULE", "Remove None entries from room_modules.")
                continue
            validation = module_profile.validate()
            if not validation.is_valid():
                for error in validation.errors:
                    report.add_error("INVALID_MODULE", "%s: %s" % (module_profile.stable_id, error))
            if (module_profile.stable_id in seen_module_ids):
                report.add_error("DUPLICATE_MODULE", "Module IDs must be unique.")
            seen_module_ids[module_profile.stable_id] = True
        if config.require_room_modules and not config.room_modules:
            report.add_error("REQUIRED_MODULES_MISSING", "Require Room Modules needs at least one module profile.")
        if config.rectangle_weight < 0 or config.cross_weight < 0 or config.l_shape_weight < 0 or config.t_shape_weight < 0:
            report.add_error("SHAPE_WEIGHT", "Room shape weights must be nonnegative.")
        if config.rectangle_weight + config.cross_weight + config.l_shape_weight + config.t_shape_weight <= 0:
            report.add_error("SHAPE_POOL_EMPTY", "Enable at least one room silhouette.")
        if config.cross_weight + config.l_shape_weight + config.t_shape_weight > 0:
            if config.door_width > min(config.room_size.x, config.room_size.z) / 3.0 - config.wall_thickness * 2.0:
                report.add_error("SHAPE_DOOR_WIDTH", "With nonrectangular silhouettes, the door must fit the one-third-wide boundary connector.")
        return report

    @staticmethod
    def _search_path(path, occupied, grid, target, rng, budget):
        if len(path) >= target:
            return True
        directions = DungeonPlanner._shuffled_directions(rng)
        for direction in directions:
            if budget[0] <= 0:
                return False
            budget[0] -= 1
            next = path[-1] + direction
            if not DungeonPlanner._inside(next, grid) or (next in occupied):
                continue
            path.append(next)
            occupied[next] = True
            if DungeonPlanner._search_path(path, occupied, grid, target, rng, budget):
                return True
            path.pop()
            occupied.pop(next, None)
        return False

    @staticmethod
    def _assemble_path(config, path):
        layout = LevelLayout()
        layout.seed = config.seed
        layout.grid_size = config.grid_size
        layout.room_size = config.room_size
        layout.wall_thickness = config.wall_thickness
        layout.floor_thickness = config.floor_thickness
        layout.ceiling_thickness = config.ceiling_thickness
        layout.include_ceiling = config.include_ceiling
        layout.player_radius = config.player_radius
        layout.player_height = config.player_height
        layout.wall_material = config.wall_material
        layout.floor_material = config.floor_material
        layout.ceiling_material = config.ceiling_material
        layout.collision_layer = config.collision_layer
        layout.collision_mask = config.collision_mask
        layout.minimum_critical_rooms = config.critical_path_min
        layout.exterior_doors_enabled = config.generate_exterior_doors
        layout.exterior_door_width = config.door_width
        layout.exterior_door_height = config.door_height
        layout.expected_room_count = len(path) + config.branch_count
        layout.expected_loops = config.loop_count
        for i in range(len(path)):
            role = RoomPlacementData.Role.MAIN
            if i == 0:
                role = RoomPlacementData.Role.ENTRANCE
            elif i == len(path) - 1:
                role = RoomPlacementData.Role.EXIT
            room = DungeonPlanner._make_room(layout, path[i], role)
            layout.rooms.append(room)
            layout.critical_path_ids.append(room.stable_id)
        layout.entrance_id = layout.rooms[0].stable_id
        layout.exit_id = layout.rooms[len(path) - 1].stable_id
        for i in range(len(path) - 1):
            layout.connections.append(DungeonPlanner._make_connection(config, layout.rooms[i], layout.rooms[i + 1], len(layout.connections)))
        return layout

    @staticmethod
    def _make_room(layout, cell, role):
        room = RoomPlacementData()
        room.stable_id = "room_%04d" % len(layout.rooms)
        room.cell = cell
        room.world_transform = Transform3D(Basis.IDENTITY, Vector3(float(cell.x) * layout.room_size.x, 0.0, float(cell.y) * layout.room_size.z))
        room.role = role
        return room

    @staticmethod
    def _make_connection(config, from_room, to_room, index):
        edge = RoomConnectionData()
        edge.stable_id = "edge_%04d" % index
        edge.from_room_id = from_room.stable_id
        edge.to_room_id = to_room.stable_id
        direction = to_room.cell - from_room.cell
        edge.from_wall = DungeonPlanner._wall_for_delta(direction)
        edge.to_wall = DungeonPlanner._wall_for_delta(-direction)
        edge.clear_width = config.door_width
        edge.clear_height = config.door_height
        return edge

    @staticmethod
    def _add_branches(config, layout, occupied, rng):
        for _branch in range(config.branch_count):
            options = []
            for index in range(len(layout.rooms)):
                source = layout.rooms[index]
                for direction in DungeonPlanner.DIRECTIONS:
                    cell = source.cell + direction
                    if DungeonPlanner._inside(cell, config.grid_size) and cell not in occupied:
                        options.append({"from": index, "cell": cell})
            if not options:
                return False
            chosen = options[rng.randi_range(0, len(options) - 1)]
            cell = chosen["cell"]
            origin = layout.rooms[chosen["from"]]
            branch_room = DungeonPlanner._make_room(layout, cell, RoomPlacementData.Role.BRANCH)
            occupied[cell] = len(layout.rooms)
            layout.rooms.append(branch_room)
            layout.connections.append(DungeonPlanner._make_connection(config, origin, branch_room, len(layout.connections)))
        return True

    @staticmethod
    def _add_loops(config, layout, occupied, rng):
        existing = {}
        for edge in layout.connections:
            existing[DungeonPlanner._edge_key(edge.from_room_id, edge.to_room_id)] = True
        for _loop in range(config.loop_count):
            candidates = []
            for room in layout.rooms:
                for direction in [Vector2i.RIGHT, Vector2i.DOWN]:
                    cell = room.cell + direction
                    if cell not in occupied:
                        continue
                    other = layout.rooms[occupied[cell]]
                    if not (DungeonPlanner._edge_key(room.stable_id, other.stable_id) in existing):
                        candidates.append({"from": room, "to": other})
            if not candidates:
                return False
            chosen = candidates[rng.randi_range(0, len(candidates) - 1)]
            from_room = chosen["from"]
            to_room = chosen["to"]
            existing[DungeonPlanner._edge_key(from_room.stable_id, to_room.stable_id)] = True
            layout.connections.append(DungeonPlanner._make_connection(config, from_room, to_room, len(layout.connections)))
        return True

    @staticmethod
    def _assign_exterior_walls(layout, rng):
        if not layout.exterior_doors_enabled:
            return True
        occupied = {}
        for room in layout.rooms:
            occupied[room.cell] = True
        for room in [layout.rooms[0], layout.rooms[len(layout.critical_path_ids) - 1]]:
            options = []
            for direction in DungeonPlanner._shuffled_directions(rng):
                if room.cell + direction not in occupied:
                    options.append(DungeonPlanner._wall_for_delta(direction))
            if not options:
                return False
            room.exterior_wall = options[rng.randi_range(0, len(options) - 1)]
            room.exterior_id = "exterior_entrance" if room.role == RoomPlacementData.Role.ENTRANCE else "exterior_exit"
        return True

    @staticmethod
    def _assign_room_shapes(config, layout, rng):
        weights = [
            config.rectangle_weight, config.cross_weight,
            config.l_shape_weight, config.t_shape_weight
        ]
        for room in layout.rooms:
            needed = []
            if room.exterior_wall >= 0:
                needed.append(room.exterior_wall)
            for edge in layout.connections:
                if edge.from_room_id == room.stable_id:
                    needed.append(edge.from_wall)
                elif edge.to_room_id == room.stable_id:
                    needed.append(edge.to_wall)
            candidates = []
            total = 0
            for kind in range(len(weights)):
                if weights[kind] <= 0:
                    continue
                compatible_rotations = []
                for turns in range(4):
                    compatible = True
                    for side in needed:
                        if not RoomFootprint.supports_wall(kind, turns, side):
                            compatible = False
                            break
                    if compatible:
                        compatible_rotations.append(turns)
                if compatible_rotations:
                    candidates.append({"shape": kind, "weight": weights[kind], "rotations": compatible_rotations})
                    total += weights[kind]
            if total == 0:
                return False
            ticket = rng.randi_range(0, total - 1)
            for option in candidates:
                ticket -= int(option["weight"])
                if ticket < 0:
                    room.shape = option["shape"]
                    rotations = option["rotations"]
                    room.shape_rotation = rotations[rng.randi_range(0, len(rotations) - 1)]
                    break
        return True

    @staticmethod
    def _assign_room_sizes(config, layout, rng):
        for room in layout.rooms:
            if not config.vary_room_sizes:
                room.room_size = Vector3.ZERO
                continue
            a = snappedf(rng.randf_range(config.min_room_scale, config.max_room_scale), 0.05)
            b = snappedf(rng.randf_range(config.min_room_scale, config.max_room_scale), 0.05)
            room.room_size = Vector3(config.room_size.x * clampf(a, config.min_room_scale, config.max_room_scale), config.room_size.y, config.room_size.z * clampf(b, config.min_room_scale, config.max_room_scale))

    @staticmethod
    def actual_size(layout, room):
        return layout.room_size if room.room_size == Vector3.ZERO else room.room_size

    @staticmethod
    def _assign_room_modules(config, layout, rng):
        for room in layout.rooms:
            room.module_profile = None
            if not config.room_modules or (not config.require_room_modules and rng.randf() > config.module_chance):
                continue
            required = []
            if room.exterior_wall >= 0:
                required.append(room.exterior_wall)
            for edge in layout.connections:
                if edge.from_room_id == room.stable_id:
                    required.append(edge.from_wall)
                elif edge.to_room_id == room.stable_id:
                    required.append(edge.to_wall)
            candidates = []
            total = 0
            for module_profile in config.room_modules:
                if module_profile.shape != room.shape or not module_profile.supports(required, room.shape_rotation):
                    continue
                candidates.append(module_profile)
                total += module_profile.weight
            if total <= 0:
                if config.require_room_modules:
                    return False
                continue
            ticket = rng.randi_range(0, total - 1)
            for module_profile in candidates:
                ticket -= module_profile.weight
                if ticket < 0:
                    room.module_profile = module_profile
                    break
        return True

    @staticmethod
    def _assign_structural_prefabs(config, layout, rng):
        for room in layout.rooms:
            room.structural_prefab = None
            room.structural_turns = 0
            if not config.structural_prefabs or room.shape != RoomFootprint.Shape.RECTANGLE:
                continue
            if rng.randf() > config.structural_prefab_chance:
                continue
            walls = []
            for opening in DungeonPlanner.make_blueprint(layout, room).openings:
                walls.append(opening.wall)
            candidates = []
            total = 0
            size = DungeonPlanner.actual_size(layout, room)
            for profile in config.structural_prefabs:
                turns = profile.compatible_rotations(walls, size, layout.exterior_door_width, layout.exterior_door_height)
                if not turns:
                    continue
                candidates.append({"profile": profile, "rotations": turns})
                total += profile.weight
            if total <= 0:
                continue
            ticket = rng.randi_range(0, total - 1)
            for option in candidates:
                profile = option["profile"]
                ticket -= profile.weight
                if ticket < 0:
                    rotations = option["rotations"]
                    room.structural_prefab = profile
                    room.structural_turns = rotations[rng.randi_range(0, len(rotations) - 1)]
                    room.module_profile = None
                    break

    @staticmethod
    def validate_layout(layout):
        if isinstance(layout, BuildingLayout):
            return BuildingPlanner.validate(layout)
        report = RoomValidationReport()
        if layout is None:
            report.add_error("LAYOUT_MISSING", "No layout was generated.")
            return report
        if layout.schema_version != LevelLayout.SCHEMA_VERSION:
            report.add_error("SCHEMA", "Unsupported layout schema version.")
        if layout.grid_size.x < 1 or layout.grid_size.y < 1 or not layout.room_size.is_finite() or layout.room_size.x <= 0.0 or layout.room_size.y <= 0.0 or layout.room_size.z <= 0.0:
            report.add_error("GEOMETRY", "Invalid grid/room size.")
            return report
        if not layout.rooms:
            report.add_error("EMPTY_LAYOUT", "No rooms exist.")
            return report
        embedding_report = DungeonSpatialEmbedder.validate(layout)
        for error in embedding_report.errors:
            report.add_error("SPATIAL_EMBEDDING", error)
        independent_report = DungeonRoomOffsetSolver.validate(layout)
        for error in independent_report.errors:
            report.add_error("INDEPENDENT_SPATIAL", error)
        yaw_report = DungeonFreeYawRouter.validate(layout)
        for error in yaw_report.errors:
            report.add_error("FREE_YAW", error)
        lock_report = DungeonRoomEditing.validate_locks(layout)
        for error in lock_report.errors:
            report.add_error("F3_ROOM_LOCK", error)
        override_report = DungeonRoomOverrides.validate_metadata(layout)
        for error in override_report.errors:
            report.add_error("F3_ROOM_OVERRIDE", error)
        if layout.expected_room_count != len(layout.rooms):
            report.add_error("ROOM_COUNT", "Missing or surplus placed rooms.")
        if len(layout.connections) - len(layout.rooms) + 1 != layout.expected_loops:
            report.add_error("LOOP_COUNT", "Cycle count differs from requested loops.")
        by_id = {}
        by_cell = {}
        adjacency = {}
        for room in layout.rooms:
            if room is None:
                report.add_error("NULL_ROOM", "Null room placement.")
                continue
            if not room.stable_id or (room.stable_id in by_id):
                report.add_error("DUPLICATE_ROOM", "Duplicate or empty room ID: %s" % room.stable_id)
            if (room.cell in by_cell) or not DungeonPlanner._inside(room.cell, layout.grid_size):
                report.add_error("SPATIAL_OVERLAP", "Duplicate or out-of-bounds cell: %s" % str(room.cell))
            if not layout.independent_room_offsets_enabled and not layout.free_yaw_enabled and (not room.world_transform.basis.is_equal_approx(Basis.IDENTITY) or not room.world_transform.origin.is_equal_approx(DungeonSpatialEmbedder.expected_origin(layout, room.cell))):
                report.add_error("ROOM_TRANSFORM", "Room transform disagrees with the grid footprint: %s" % room.stable_id)
            if not RoomFootprint.is_valid_shape(int(room.shape)) or room.shape_rotation < 0 or room.shape_rotation > 3:
                report.add_error("ROOM_SHAPE", "Invalid shape or rotation in %s." % room.stable_id)
            if room.structural_prefab is None and room.structural_turns != 0:
                report.add_error("ORPHAN_PREFAB_ROTATION", "Unassigned room cannot keep an authored prefab rotation.")
            if room.structural_prefab is not None:
                if room.shape != RoomFootprint.Shape.RECTANGLE or room.module_profile is not None:
                    report.add_error("STRUCTURAL_SHAPE", "Collision prefab needs a rectangular slot and replaces any visual-only module.")
                required = []
                for opening in DungeonPlanner.make_blueprint(layout, room).openings:
                    required.append(opening.wall)
                    expected_offset = room.structural_prefab.rotated_socket_offset(opening.wall, room.structural_turns)
                    if abs(opening.offset - expected_offset) > 0.005:
                        report.add_error("STRUCTURAL_OFFSET", "Physical socket and graph doorway offset differ on %s." % room.stable_id)
                possible = room.structural_prefab.compatible_rotations(required, DungeonPlanner.actual_size(layout, room), layout.exterior_door_width, layout.exterior_door_height)
                if room.structural_turns not in possible:
                    report.add_error("STRUCTURAL_SOCKETS", "A collision prefab or rotation disagrees with real door sockets: %s" % room.stable_id)
            elif abs(room.exterior_offset) > 0.001:
                report.add_error("UNOWNED_EXTERIOR_OFFSET", "Procedural rooms cannot carry an unpaired authored exterior socket offset.")
            if room.module_profile is not None:
                module_report = room.module_profile.validate()
                if not module_report.is_valid() or room.module_profile.shape != room.shape:
                    report.add_error("MODULE_MISMATCH", "Assigned room module is invalid or incompatible: %s" % room.stable_id)
                else:
                    necessary = []
                    if room.exterior_wall >= 0:
                        necessary.append(room.exterior_wall)
                    for connection in layout.connections:
                        if connection.from_room_id == room.stable_id:
                            necessary.append(connection.from_wall)
                        elif connection.to_room_id == room.stable_id:
                            necessary.append(connection.to_wall)
                    if not room.module_profile.supports(necessary, room.shape_rotation):
                        report.add_error("MODULE_PORTAL", "Room module cannot match required wall sockets: %s" % room.stable_id)
            size = DungeonPlanner.actual_size(layout, room)
            if not size.is_finite() or size.x < layout.room_size.x * 0.5 or size.x > layout.room_size.x + 0.0001 or abs(size.y - layout.room_size.y) > 0.0001 or size.z < layout.room_size.z * 0.5 or size.z > layout.room_size.z + 0.0001:
                report.add_error("ROOM_EXTENT", "Room footprint is invalid or larger than its grid cell: %s" % room.stable_id)
            for other in layout.rooms:
                if other == room or other is None:
                    continue
                other_size = DungeonPlanner.actual_size(layout, other)
                if DungeonOrientedBounds.overlaps(DungeonOrientedBounds.room(room, size), DungeonOrientedBounds.room(other, other_size)):
                    report.add_error("ROOM_OVERLAP", "Room OBB footprints overlap: %s and %s" % (room.stable_id, other.stable_id))
            by_id[room.stable_id] = room
            by_cell[room.cell] = room
            adjacency[room.stable_id] = []
        if layout.entrance_id not in by_id or layout.exit_id not in by_id or layout.entrance_id == layout.exit_id:
            report.add_error("ENDPOINTS", "Entrance and exit must reference different valid rooms.")
            return report
        if by_id[layout.entrance_id].role != RoomPlacementData.Role.ENTRANCE or by_id[layout.exit_id].role != RoomPlacementData.Role.EXIT:
            report.add_error("ENDPOINT_ROLES", "Endpoint roles do not match entrance/exit IDs.")
        if layout.exterior_doors_enabled:
            for endpoint_id in [layout.entrance_id, layout.exit_id]:
                endpoint = by_id[endpoint_id]
                if endpoint.exterior_wall < 0 or endpoint.exterior_wall > 3 or not endpoint.exterior_id:
                    report.add_error("EXTERIOR_MISSING", "Start and exit must each have a physical exterior doorway.")
                    continue
                delta = DungeonPlanner._delta_for_wall(endpoint.exterior_wall)
                if (endpoint.cell + delta in by_cell):
                    report.add_error("EXTERIOR_BLOCKED", "Exterior door of %s faces an occupied room cell." % endpoint.stable_id)
            if layout.exterior_door_width <= 0.0 or layout.exterior_door_height <= 0.0:
                report.add_error("EXTERIOR_CLEARANCE", "Invalid exterior door dimensions.")
        for room in layout.rooms:
            if room.stable_id != layout.entrance_id and room.stable_id != layout.exit_id and room.exterior_wall >= 0:
                report.add_error("UNEXPECTED_EXTERIOR", "Only entrance and exit rooms may expose exterior portals.")
            if not layout.exterior_doors_enabled and room.exterior_wall >= 0:
                report.add_error("EXTERIOR_DISABLED", "Exterior doorway present despite being disabled.")
        seen_edges = {}
        for edge in layout.connections:
            if edge is None:
                report.add_error("NULL_EDGE", "Null connection.")
                continue
            if not edge.stable_id or (edge.stable_id in seen_edges):
                report.add_error("EDGE_ID", "Duplicate or empty edge ID: %s" % edge.stable_id)
            if edge.from_room_id not in by_id or edge.to_room_id not in by_id or edge.from_room_id == edge.to_room_id:
                report.add_error("BAD_EDGE", "Edge %s has a missing/identical endpoint." % edge.stable_id)
                continue
            pair = DungeonPlanner._edge_key(edge.from_room_id, edge.to_room_id)
            if (pair in seen_edges):
                report.add_error("DUPLICATE_EDGE", "Connection appears more than once: %s" % pair)
            seen_edges[edge.stable_id] = True
            seen_edges[pair] = True
            a = by_id[edge.from_room_id]
            b = by_id[edge.to_room_id]
            delta = b.cell - a.cell
            if abs(delta.x) + abs(delta.y) != 1:
                report.add_error("NONADJACENT_EDGE", "Connection %s does not join face-adjacent rooms." % edge.stable_id)
                continue
            if edge.from_wall != DungeonPlanner._wall_for_delta(delta) or edge.to_wall != DungeonPlanner._wall_for_delta(-delta):
                report.add_error("SOCKET_RECIPROCITY", "Connection %s has incorrect wall normals." % edge.stable_id)
            if edge.clear_width <= 0.0 or edge.clear_height <= 0.0 or not is_finite(edge.clear_width) or not is_finite(edge.clear_height):
                report.add_error("CLEARANCE", "Invalid opening metrics: %s" % edge.stable_id)
            if not is_finite(edge.from_offset) or not is_finite(edge.to_offset):
                report.add_error("EDGE_OFFSET_FINITE", "Door socket offsets must be finite: %s" % edge.stable_id)
            elif (a.structural_prefab is None and abs(edge.from_offset) > 0.001) or (b.structural_prefab is None and abs(edge.to_offset) > 0.001):
                report.add_error("EDGE_OFFSET_OWNER", "Door socket offset requires a matching structural prefab: %s" % edge.stable_id)
            adjacency[a.stable_id].append(b.stable_id)
            adjacency[b.stable_id].append(a.stable_id)
        for id in adjacency:
            if len(adjacency[id]) > 4:
                report.add_error("ROOM_DEGREE", "More than four doorways on %s." % id)
        reached = {layout.entrance_id: 0}
        queue = [layout.entrance_id]
        cursor = 0
        while cursor < len(queue):
            current = queue[cursor]
            cursor += 1
            for neighbor in adjacency[current]:
                if neighbor not in reached:
                    reached[neighbor] = reached[current] + 1
                    queue.append(neighbor)
        if len(reached) != len(by_id) or layout.exit_id not in reached:
            report.add_error("DISCONNECTED", "Not every room is reachable from the entrance.")
        elif reached[layout.exit_id] + 1 < layout.minimum_critical_rooms:
            report.add_error("SHORTCUT", "Shortest entrance-to-exit path is shorter than critical_path_min.")
        if len(layout.critical_path_ids) < layout.minimum_critical_rooms or layout.critical_path_ids[0] != layout.entrance_id or layout.critical_path_ids[len(layout.critical_path_ids) - 1] != layout.exit_id:
            report.add_error("CRITICAL_PATH_IDS", "Recorded main path is missing/invalid.")
        else:
            for index in range(len(layout.critical_path_ids) - 1):
                a_id = layout.critical_path_ids[index]
                b_id = layout.critical_path_ids[index + 1]
                if a_id not in adjacency or not (b_id in adjacency[a_id]):
                    report.add_error("CRITICAL_PATH_EDGE", "Recorded main path contains a disconnected segment.")
                    break
        if report.is_valid():
            # Validate the exact authored reciprocal openings used by the real compiler.
            for room in layout.rooms:
                blueprint = DungeonPlanner.make_blueprint(layout, room)
                geometry_report = RoomGeometryBuilder.validate(blueprint)
                for error in geometry_report.errors:
                    report.add_error("ROOM_GEOMETRY", "%s: %s" % (room.stable_id, error))
        return report

    @staticmethod
    def make_blueprint(layout, room):
        blueprint = RoomBlueprint()
        blueprint.stable_id = room.stable_id
        blueprint.room_size = DungeonPlanner.actual_size(layout, room)
        blueprint.shape = room.shape
        blueprint.shape_rotation = room.shape_rotation
        blueprint.wall_thickness = layout.wall_thickness
        blueprint.floor_thickness = layout.floor_thickness
        blueprint.ceiling_thickness = layout.ceiling_thickness
        blueprint.include_ceiling = layout.include_ceiling
        blueprint.agent_radius = layout.player_radius
        blueprint.agent_height = layout.player_height
        blueprint.wall_material = layout.wall_material
        blueprint.floor_material = layout.floor_material
        blueprint.ceiling_material = layout.ceiling_material
        blueprint.collision_layer = layout.collision_layer
        blueprint.collision_mask = layout.collision_mask
        if layout.exterior_doors_enabled and room.exterior_wall >= 0:
            outside = RoomOpening()
            outside.stable_id = room.exterior_id
            outside.kind = RoomOpening.Kind.DOOR
            outside.wall = room.exterior_wall
            outside.width = layout.exterior_door_width
            outside.height = layout.exterior_door_height
            outside.offset = room.exterior_offset
            blueprint.openings.append(outside)
        for edge in layout.connections:
            if edge.from_room_id == room.stable_id or edge.to_room_id == room.stable_id:
                opening = RoomOpening()
                opening.stable_id = edge.stable_id
                opening.kind = RoomOpening.Kind.DOOR
                opening.wall = edge.from_wall if edge.from_room_id == room.stable_id else edge.to_wall
                opening.width = edge.clear_width
                opening.height = edge.clear_height
                opening.offset = edge.from_offset if edge.from_room_id == room.stable_id else edge.to_offset
                blueprint.openings.append(opening)
        return blueprint

    @staticmethod
    def _delta_for_wall(side):
        match side:
            case RoomOpening.Wall.FRONT:
                return Vector2i.UP
            case RoomOpening.Wall.BACK:
                return Vector2i.DOWN
            case RoomOpening.Wall.LEFT:
                return Vector2i.LEFT
        return Vector2i.RIGHT

    @staticmethod
    def _wall_for_delta(delta):
        if delta.x == 1:
            return RoomOpening.Wall.RIGHT
        if delta.x == -1:
            return RoomOpening.Wall.LEFT
        if delta.y == 1:
            return RoomOpening.Wall.BACK
        return RoomOpening.Wall.FRONT

    @staticmethod
    def _edge_key(a, b):
        return "%s|%s" % (a, b) if a < b else "%s|%s" % (b, a)

    @staticmethod
    def _inside(cell, grid):
        return cell.x >= 0 and cell.y >= 0 and cell.x < grid.x and cell.y < grid.y

    @staticmethod
    def _shuffled_directions(rng):
        directions = DungeonPlanner.DIRECTIONS.copy()
        for i in range(len(directions) - 1, 0, -1):
            j = rng.randi_range(0, i)
            original = directions[i]
            directions[i] = directions[j]
            directions[j] = original
        return directions


# building/building_planner.gd
class BuildingPlanner:

    @staticmethod
    def generate(config):
        result = DungeonBuildResult()
        result.seed = config.seed
        if config.floor_count < 2 or config.floor_count > 8 or not is_finite(config.floor_height) or config.floor_height > 12.0 or config.floor_height < config.room_size.y + config.ceiling_thickness + config.floor_thickness:
            result.report.add_error("BUILDING_HEIGHT", "Use 2–8 floors with enough height for room, ceiling and floor slabs.")
            return result
        if not is_finite(config.stair_width) or config.stair_width < max(config.door_width, config.player_radius * 2.0 + 0.2) or config.stair_width > 4.0:
            result.report.add_error("STAIR_WIDTH", "Stair width must clear the doorway/capsule and stay at most 4 m.")
            return result
        if config.enable_free_yaw_dungeons or config.enable_offgrid_socket_packing or config.room_modules or config.structural_prefabs:
            result.report.add_error("BUILDING_SHELL", "Stacked floors currently use cardinal procedural shells; use native export for custom art.")
            return result
        building = BuildingLayout()
        building.seed = config.seed
        building.floor_height = config.floor_height
        building.stair_width = config.stair_width
        for index in range(config.floor_count):
            floor_config = deepcopy(config)
            floor_config.floor_count = 1
            floor_config.generate_exterior_doors = False
            floor_config.seed = config.seed + index * 104729
            generated = DungeonPlanner.generate_layout(floor_config)
            result.attempts += generated.attempts
            if not generated.success:
                result.report = generated.report
                return result
            floor_layout = generated.layout
            if config.algorithm == DungeonConfig.Algorithm.HALLWAY_HOUSE and index > 0:
                for room in floor_layout.rooms:
                    if room.purpose in ["living_room", "kitchen"]:
                        room.purpose = "bedroom"
                    elif room.purpose == "hallway":
                        room.purpose = "landing"
            portal = None
            front = INF
            for room in floor_layout.rooms:
                boundary = room.world_transform.origin.z - DungeonPlanner.actual_size(floor_layout, room).z * 0.5
                if boundary < front:
                    portal = room
                    front = boundary
            # The frontmost rectangular procedural room has no occupied front neighbor.
            if portal.shape != RoomFootprint.Shape.RECTANGLE:
                result.report.add_error("STAIR_PORTAL_SHAPE", "Use rectangular rooms for the frontmost stair access room.")
                return result
            building.floors.append(floor_layout)
            building.access_room_ids.append(portal.stable_id)
            building.floor_origins.append(Vector3(-portal.world_transform.origin.x, index * config.floor_height, -front))
        result.report = BuildingPlanner.validate(building)
        result.success = result.report.is_valid()
        if result.success:
            result.layout = building
        return result

    @staticmethod
    def access_openings(building, index):
        floor_layout = building.floors[index]
        opening = RoomOpening()
        opening.stable_id = "building_stair_access"
        opening.wall = RoomOpening.Wall.FRONT
        opening.width = floor_layout.exterior_door_width
        opening.height = floor_layout.exterior_door_height
        return {building.access_room_ids[index]: [opening]}

    @staticmethod
    def validate(building):
        report = RoomValidationReport()
        if len(building.floors) < 2 or len(building.floors) > 8 or len(building.floor_origins) != len(building.floors) or len(building.access_room_ids) != len(building.floors):
            report.add_error("BUILDING_FLOORS", "Floors, origins and access room IDs must match (2–8 floors).")
            return report
        if not is_finite(building.floor_height) or not is_finite(building.stair_width) or building.floor_height > 12.0 or building.stair_width <= 0.0 or building.stair_width > 4.0:
            report.add_error("BUILDING_METRICS", "Invalid stair dimensions.")
            return report
        for floor_layout in building.floors:
            if floor_layout is None or isinstance(floor_layout, BuildingLayout):
                report.add_error("BUILDING_NESTING", "A building must contain ordinary floor layouts.")
                return report
        for index in range(len(building.floors)):
            floor_layout = building.floors[index]
            checked = DungeonPlanner.validate_layout(floor_layout)
            for error in checked.errors:
                report.add_error("BUILDING_FLOOR", "Floor %d: %s" % (index, error))
            if not checked.is_valid():
                continue
            if floor_layout.collision_layer != building.floors[0].collision_layer or floor_layout.collision_mask != building.floors[0].collision_mask:
                report.add_error("BUILDING_PHYSICS", "All floors must use the same stair collision layers and masks.")
            if floor_layout.free_yaw_enabled or floor_layout.exterior_doors_enabled or building.floor_height < floor_layout.room_size.y + floor_layout.ceiling_thickness + floor_layout.floor_thickness or building.floor_height < floor_layout.player_height + 0.5:
                report.add_error("BUILDING_CLEARANCE", "Floors require cardinal shells, closed exterior and sufficient headroom.")
            if building.stair_width < max(floor_layout.exterior_door_width, floor_layout.player_radius * 2.0 + 0.2):
                report.add_error("BUILDING_WIDTH", "Stairs must clear every floor's player and doorway.")
            if index + 1 < len(building.floors):
                next_floor = building.floors[index + 1]
                if building.floor_height - next_floor.floor_thickness < floor_layout.room_size.y + floor_layout.ceiling_thickness:
                    report.add_error("BUILDING_SLABS", "The next floor slab intersects the ceiling below it.")
            origin = building.floor_origins[index]
            if not origin.is_finite() or abs(origin.y - index * building.floor_height) > 0.001:
                report.add_error("BUILDING_ORIGIN", "Floor origins must match the fixed storey heights.")
            found = False
            for room in floor_layout.rooms:
                size = DungeonPlanner.actual_size(floor_layout, room)
                front = origin + room.world_transform.origin - Vector3(0, 0, size.z * 0.5)
                if front.z < -0.001:
                    report.add_error("STAIR_RESERVATION", "A room enters the reserved stair wing.")
                if room.stable_id != building.access_room_ids[index]:
                    continue
                found = True
                if room.shape != RoomFootprint.Shape.RECTANGLE or room.structural_prefab is not None or room.module_profile is not None or abs(front.x) > 0.001 or abs(front.z) > 0.001:
                    report.add_error("STAIR_ACCESS", "Keep the stair access room's front socket at the reserved landing.")
                blueprint = DungeonPlanner.make_blueprint(floor_layout, room)
                blueprint.openings.append(BuildingPlanner.access_openings(building, index)[room.stable_id][0])
                for error in RoomGeometryBuilder.validate(blueprint).errors:
                    report.add_error("STAIR_DOOR", error)
            for edge in floor_layout.connections:
                for point in edge.route_points:
                    if point.z + origin.z - edge.clear_width * 0.5 - floor_layout.wall_thickness < -0.001:
                        report.add_error("STAIR_CORRIDOR", "A routed corridor enters the reserved stair wing.")
            if not found:
                report.add_error("STAIR_ROOM", "The stair access room was removed.")
        return report


# dungeon/dungeon_room_editing.gd
class DungeonRoomEditing:

    @staticmethod
    def topology_signature(layout, room):
        parts = []
        parts.append("%s:%d:%d:%d:%d" % (room.stable_id, room.cell.x, room.cell.y, room.exterior_wall, int(room.role)))
        for edge in layout.connections:
            if edge.from_room_id == room.stable_id or edge.to_room_id == room.stable_id:
                parts.append("%s:%s:%s:%d:%d:%.4f:%.4f" % (edge.stable_id, edge.from_room_id, edge.to_room_id, edge.from_wall, edge.to_wall, edge.clear_width, edge.clear_height))
        parts.sort()
        return hashlib.md5("|".join(parts).encode("utf-8"), usedforsecurity=False).hexdigest()

    @staticmethod
    def validate_locks(layout):
        report = RoomValidationReport()
        if layout is None:
            return report
        existing = {}
        for room in layout.rooms:
            if room is None:
                continue
            if (room.stable_id in existing):
                continue  # Duplicate room IDs are diagnosed by DungeonPlanner.
            existing[room.stable_id] = True
            if not room.edit_locked:
                continue
            if not room.lock_topology_signature:
                report.add_error("ROOM_LOCK_UNSEALED", "Room %s is locked without a captured topology. Use Lock Room in the Inspector." % room.stable_id)
            elif room.lock_topology_signature != DungeonRoomEditing.topology_signature(layout, room):
                report.add_error("ROOM_LOCK_CONFLICT", "Room %s no longer matches its captured cell, role or doorway graph. Unlock/relock only after resolving the change." % room.stable_id)
        return report

    @staticmethod
    def any_locked(layout):
        if isinstance(layout, BuildingLayout):
            for floor_layout in layout.floors:
                if DungeonRoomEditing.any_locked(floor_layout):
                    return True
        if layout is None:
            return False
        for room in layout.rooms:
            if room is not None and room.edit_locked:
                return True
        return False


# dungeon/dungeon_room_overrides.gd
class DungeonRoomOverrides:
    EPS = 0.001
    MAX_TRANSLATION = 3.0

    @staticmethod
    def validate_metadata(layout):
        report = RoomValidationReport()
        if layout is None:
            return report
        for room in layout.rooms:
            if room is None or not room.authored_override_active:
                continue
            delta = room.world_transform.origin - room.authored_override_origin
            if not room.authored_override_origin.is_finite() or not delta.is_finite() or abs(delta.y) > DungeonRoomOverrides.EPS or max(abs(delta.x), abs(delta.z)) > DungeonRoomOverrides.MAX_TRANSLATION + DungeonRoomOverrides.EPS:
                report.add_error("ROOM_OVERRIDE_BOUNDS", "Authored room %s has an invalid or excessive displacement from its saved anchor." % room.stable_id)
        return report


# dungeon/dungeon_yaw_docking_solver.gd
class DungeonYawDockingSolver:
    EPS = 0.002

    @staticmethod
    def dock(anchor_pose, anchor_socket, candidate_socket, gap):
        world_socket = anchor_pose * anchor_socket
        outward = world_socket.basis * Vector3.FORWARD
        facing = Transform3D(Basis(Vector3.UP, PI), Vector3.ZERO)
        desired = Transform3D(world_socket.basis, world_socket.origin + outward * gap) * facing
        return desired * candidate_socket.affine_inverse()

    @staticmethod
    def solve(anchor_pose, anchor_size, anchor_socket, candidate_size, candidate_socket, obstacles, min_gap, max_gap, attempts, rng, width=1.6):
        if rng is None or attempts < 1 or attempts > 64 or not is_finite(min_gap) or not is_finite(max_gap) or min_gap < 0.5 or max_gap < min_gap or max_gap > 30.0:
            return {"success": False, "reason": "INVALID_LIMITS"}
        if not DungeonYawDockingSolver._rigid_yaw(anchor_pose) or not DungeonYawDockingSolver._rigid_yaw(anchor_socket) or not DungeonYawDockingSolver._rigid_yaw(candidate_socket) or not anchor_size.is_finite() or not candidate_size.is_finite() or min(anchor_size.x, anchor_size.z) <= width or min(candidate_size.x, candidate_size.z) <= width:
            return {"success": False, "reason": "INVALID_GEOMETRY"}
        anchor_bounds = DungeonOrientedBounds.rectangle(anchor_pose.origin, Vector2(anchor_size.x, anchor_size.z), anchor_pose.basis)
        start = anchor_pose * anchor_socket
        for attempt in range(attempts):
            gap = snappedf(rng.randf_range(min_gap, max_gap), 0.25)
            gap = clampf(gap, min_gap, max_gap)
            pose = DungeonYawDockingSolver.dock(anchor_pose, anchor_socket, candidate_socket, gap)
            if not DungeonYawDockingSolver._rigid_yaw(pose):
                continue
            finish = pose * candidate_socket
            if start.origin.distance_to(finish.origin) < gap - DungeonYawDockingSolver.EPS or (start.basis * Vector3.FORWARD).dot(finish.basis * Vector3.FORWARD) > -0.999:
                continue
            bounds = DungeonOrientedBounds.rectangle(pose.origin, Vector2(candidate_size.x, candidate_size.z), pose.basis)
            if DungeonOrientedBounds.overlaps(anchor_bounds, bounds):
                continue
            center = (start.origin + finish.origin) * 0.5
            bridge_basis = start.basis
            corridor = DungeonOrientedBounds.corridor(center, Vector2(width + 0.4, gap), bridge_basis)
            blocked = False
            for other in obstacles:
                if DungeonOrientedBounds.overlaps(bounds, other) or DungeonOrientedBounds.overlaps(corridor, other):
                    blocked = True
                    break
            if not blocked:
                return {"success": True, "transform": pose, "gap": gap, "start": start, "finish": finish, "corridor": corridor, "attempts": attempt + 1}
        return {"success": False, "reason": "NO_CLEAR_CANDIDATE", "attempts": attempts}

    @staticmethod
    def _rigid_yaw(pose):
        if not pose.origin.is_finite() or not pose.basis.is_finite():
            return False
        b = pose.basis
        return abs(b.x.y) < DungeonYawDockingSolver.EPS and abs(b.z.y) < DungeonYawDockingSolver.EPS and abs(b.y.x) < DungeonYawDockingSolver.EPS and abs(b.y.z) < DungeonYawDockingSolver.EPS and abs(b.y.y - 1.0) < DungeonYawDockingSolver.EPS and abs(b.x.length() - 1.0) < DungeonYawDockingSolver.EPS and abs(b.y.length() - 1.0) < DungeonYawDockingSolver.EPS and abs(b.z.length() - 1.0) < DungeonYawDockingSolver.EPS and abs(b.x.dot(b.z)) < DungeonYawDockingSolver.EPS and b.determinant() > 0.99


# dungeon/dungeon_room_module.gd
class DungeonRoomModule:
    SIDES = [
        RoomOpening.Wall.FRONT, RoomOpening.Wall.RIGHT,
        RoomOpening.Wall.BACK, RoomOpening.Wall.LEFT
    ]
    MARKERS = [
        "SocketFront", "SocketRight", "SocketBack", "SocketLeft"
    ]
    def __init__(self):
        self.stable_id = "room_module"
        self.weight = 10
        self.shape = RoomFootprint.Shape.RECTANGLE
        self.visual_scene = None

    def validate(self):
        report = RoomValidationReport()
        if not self.stable_id or self.weight <= 0 or not RoomFootprint.is_valid_shape(int(self.shape)):
            report.add_error("MODULE_SETTINGS", "Module must have a nonempty ID, positive weight and a valid shape.")
        if self.visual_scene is None:
            report.add_error("MODULE_MISSING_SCENE", "Assign a PackedScene to this module.")
            return report
        available = self._inspect_sockets(report)
        if not available:
            report.add_error("MODULE_SOCKETS_MISSING", "Add at least one normalized SocketFront/Right/Back/Left Marker3D.")
        return report

    def supports(self, walls, turns):
        if self.visual_scene is None or not RoomFootprint.is_valid_shape(int(self.shape)):
            return False
        report = RoomValidationReport()
        available = self._inspect_sockets(report)
        if not report.is_valid():
            return False
        for wall in walls:
            found = False
            for original_side in available:
                if DungeonRoomModule.rotated_wall(original_side, turns) == wall:
                    found = True
                    break
            if not found:
                return False
        return True

    def _inspect_sockets(self, report):
        sides = []
        state = self.visual_scene.get_state()
        if state is None or state.get_node_count() == 0:
            report.add_error("MODULE_EMPTY", "The visual scene has no nodes.")
            return sides
        root_type = state.get_node_type(0)
        if root_type != "Node3D" and not ClassDB.is_parent_class(root_type, "Node3D"):
            report.add_error("MODULE_ROOT", "Module root must be Node3D or a 3D-derived node.")
            return sides
        for index in range(state.get_node_count()):
            node_type = state.get_node_type(index)
            node_name = state.get_node_name(index)
            if index > 0 and (node_type == "CollisionShape3D" or ClassDB.is_parent_class(node_type, "CollisionObject3D")):
                report.add_error("MODULE_COLLISION", "Visual-only module cannot include colliders: %s" % node_name)
            for prop_index in range(state.get_node_property_count(index)):
                if state.get_node_property_name(index, prop_index) == "script" and state.get_node_property_value(index, prop_index) is not None:
                    report.add_error("MODULE_SCRIPT", "Module visual nodes must be script-free: %s" % node_name)
            if index == 0 or node_type != "Marker3D":
                continue
            # Only direct children represent normalized doorway sockets.
            direct_path = str(state.get_node_path(index))
            socket_index = _find_item(DungeonRoomModule.MARKERS, str(node_name))
            if socket_index < 0 or (direct_path != str(node_name) and direct_path != "./" + str(node_name)):
                continue
            position = Vector3.ZERO
            for prop_index in range(state.get_node_property_count(index)):
                property_name = state.get_node_property_name(index, prop_index)
                if property_name == "transform":
                    position = (state.get_node_property_value(index, prop_index)).origin
                elif property_name == "position":
                    position = state.get_node_property_value(index, prop_index)
            if position.distance_to(DungeonRoomModule._socket_point(DungeonRoomModule.SIDES[socket_index])) > 0.001:
                report.add_error("MODULE_SOCKET_POSITION", "%s must be placed at its normalized wall midpoint." % node_name)
            else:
                sides.append(DungeonRoomModule.SIDES[socket_index])
        return sides

    @staticmethod
    def rotated_wall(original, turns):
        index = _find_item(DungeonRoomModule.SIDES, original)
        return DungeonRoomModule.SIDES[posmod(index + turns, len(DungeonRoomModule.SIDES))] if index >= 0 else -1

    @staticmethod
    def _socket_point(side):
        match side:
            case RoomOpening.Wall.FRONT:
                return Vector3(0.0, 0.0, -0.5)
            case RoomOpening.Wall.BACK:
                return Vector3(0.0, 0.0, 0.5)
            case RoomOpening.Wall.LEFT:
                return Vector3(-0.5, 0.0, 0.0)
        return Vector3(0.5, 0.0, 0.0)


# dungeon/dungeon_structural_prefab.gd
class DungeonStructuralPrefab:
    WALL_SIDES = [
        RoomOpening.Wall.FRONT, RoomOpening.Wall.RIGHT,
        RoomOpening.Wall.BACK, RoomOpening.Wall.LEFT
    ]
    SOCKET_NAMES = [
        "SocketFront", "SocketRight", "SocketBack", "SocketLeft"
    ]
    EPS = 0.005
    def __init__(self):
        self.stable_id = "structural_room"
        self.weight = 10
        self.authored_size = Vector3(8.0, 3.5, 8.0)
        self.doorway_width = 1.6
        self.doorway_height = 2.3
        self.packed_room = None

    def validate(self):
        report = RoomValidationReport()
        if not self.stable_id or self.weight < 1 or self.weight > 100:
            report.add_error("PREFAB_PROFILE", "Structural prefab ID and positive bounded weight are required.")
        if not self.authored_size.is_finite() or self.authored_size.x <= 1.0 or self.authored_size.y <= 1.0 or self.authored_size.z <= 1.0:
            report.add_error("PREFAB_SIZE", "Structural prefab requires positive, finite authored dimensions.")
            return report
        if not is_finite(self.doorway_width) or not is_finite(self.doorway_height) or self.doorway_width <= 0.0 or self.doorway_height <= 0.0 or self.doorway_height >= self.authored_size.y or self.doorway_width >= min(self.authored_size.x, self.authored_size.z):
            report.add_error("PREFAB_DOOR", "Invalid authored doorway clearance.")
            return report
        if self.packed_room is None:
            report.add_error("PREFAB_MISSING", "Assign a structural PackedScene.")
            return report
        self._inspect(report)
        return report

    def compatible_rotations(self, required_walls, actual_size, width, height):
        rotations = []
        if self.packed_room is None or abs(width - self.doorway_width) > DungeonStructuralPrefab.EPS or abs(height - self.doorway_height) > DungeonStructuralPrefab.EPS:
            return rotations
        report = self.validate()
        if not report.is_valid():
            return rotations
        sockets = self._read_sockets(self.packed_room.get_state(), None)
        if len(sockets) != len(required_walls):
            return rotations
        for turns in range(4):
            rotated_size = Vector3(self.authored_size.z, self.authored_size.y, self.authored_size.x) if turns % 2 == 1 else self.authored_size
            if rotated_size.distance_to(actual_size) > DungeonStructuralPrefab.EPS:
                continue
            valid = True
            for authored_side in sockets.keys():
                destination = DungeonRoomModule.rotated_wall(int(authored_side), turns)
                if destination not in required_walls:
                    valid = False
                    break
            if valid:
                rotations.append(turns)
        return rotations

    def rotated_socket_offset(self, world_wall, turns):
        if self.packed_room is None:
            return 0.0
        authored_index = posmod(_find_item(DungeonStructuralPrefab.WALL_SIDES, world_wall) - turns, 4)
        source_wall = DungeonStructuralPrefab.WALL_SIDES[authored_index]
        sockets = self._read_sockets(self.packed_room.get_state(), None)
        if source_wall not in sockets:
            return 0.0
        transform = sockets[source_wall]
        rotated = Basis(Vector3.UP, -float(turns) * PI * 0.5) * transform.origin
        return rotated.x if world_wall == RoomOpening.Wall.FRONT or world_wall == RoomOpening.Wall.BACK else rotated.z

    def _inspect(self, report):
        state = self.packed_room.get_state()
        if state is None or state.get_node_count() < 4:
            report.add_error("PREFAB_EMPTY", "Expected a Node3D root, sockets, visual meshes and static collision.")
            return
        root_type = state.get_node_type(0)
        if root_type != "Node3D":
            report.add_error("PREFAB_ROOT", "Structural prefab root must be a Node3D.")
        sockets = self._read_sockets(state, report)
        if not sockets:
            report.add_error("PREFAB_SOCKETS", "Add at least one valid, direct child Marker3D socket.")
        physics_bodies = {}
        solid_boxes = []
        has_mesh = False
        has_box = False
        for i in range(state.get_node_count()):
            kind = state.get_node_type(i)
            node_path = str(state.get_node_path(i))
            if kind == "MeshInstance3D":
                has_mesh = True
            if kind == "StaticBody3D":
                if "/" in node_path.removeprefix("./"):
                    report.add_error("PREFAB_BODY_PARENT", "StaticBody3D must be a direct child of the prefab root.")
                for j in range(state.get_node_property_count(i)):
                    if state.get_node_property_name(i, j) == "transform":
                        body_pose = state.get_node_property_value(i, j)
                        if not body_pose.is_equal_approx(Transform3D()):
                            report.add_error("PREFAB_BODY_TRANSFORM", "StaticBody3D children must have identity transforms; place BoxShape3D children instead.")
                physics_bodies[str(state.get_node_name(i))] = True
            elif kind == "CollisionShape3D":
                parent_path = posixpath.dirname(node_path).removeprefix("./")
                if parent_path not in physics_bodies:
                    report.add_error("PREFAB_COLLISION_PARENT", "CollisionShape3D must be under a direct StaticBody3D.")
                box = None
                transform = Transform3D()
                for j in range(state.get_node_property_count(i)):
                    prop = state.get_node_property_name(i, j)
                    if prop == "shape":
                        box = state.get_node_property_value(i, j)
                    elif prop == "transform":
                        transform = state.get_node_property_value(i, j)
                if box is None or not DungeonYawDockingSolver._rigid_yaw(transform):
                    report.add_error("PREFAB_PRIMITIVE", "Static room colliders must be rigid, horizontal-yaw BoxShape3D instances (no scaling, pitch or roll).")
                    continue
                has_box = True
                solid_boxes.append({"center": transform.origin, "half": box.size * 0.5,
                    "footprint": DungeonOrientedBounds.rectangle(transform.origin, Vector2(box.size.x, box.size.z), transform.basis)})
                if box.size.x <= 0.0 or box.size.y <= 0.0 or box.size.z <= 0.0:
                    report.add_error("PREFAB_BOX_SIZE", "All collision boxes must have positive dimensions.")
                self._check_box_clearance(box, transform, sockets, report)
            elif kind != "Node3D" and kind != "Marker3D" and kind != "MeshInstance3D" and kind != "StaticBody3D":
                report.add_error("PREFAB_NODE_TYPE", "Unsupported structural prefab node type: %s." % kind)
            for j in range(state.get_node_property_count(i)):
                if state.get_node_property_name(i, j) == "script" and state.get_node_property_value(i, j) is not None:
                    report.add_error("PREFAB_SCRIPT", "Structural prefab scenes must be script-free.")
        if not has_mesh or not has_box:
            report.add_error("PREFAB_GEOMETRY", "Room must provide visual mesh and real BoxShape3D physics.")
        for side in DungeonStructuralPrefab.WALL_SIDES:
            if (side in sockets):
                continue
            face = self._expected_position(side)
            # Unpaired central exits must be physically sealed. Check several
            # standing heights, so a missing lintel/partial wall cannot turn into
            # a second accidental door with no logical graph connection.
            for height in [0.4, self.doorway_height * 0.5, self.doorway_height - 0.1]:
                probe = Vector3(face.x, height, face.z)
                blocked = False
                for bounds in solid_boxes:
                    center = bounds["center"]
                    half = bounds["half"]
                    if abs(probe.y - center.y) <= half.y + DungeonStructuralPrefab.EPS and DungeonOrientedBounds.contains_point(bounds["footprint"], probe):
                        blocked = True
                        break
                if not blocked:
                    report.add_error("PREFAB_UNPAIRED_EXIT", "The center of a wall without a socket must be sealed by collision: side %d." % side)
                    break

    def _read_sockets(self, state, report):
        sockets = {}
        for i in range(1, state.get_node_count()):
            name = str(state.get_node_name(i))
            if not name.startswith("Socket"):
                continue
            index = _find_item(DungeonStructuralPrefab.SOCKET_NAMES, name)
            if state.get_node_type(i) != "Marker3D" or index < 0 or not str(state.get_node_path(i)) in ["./" + name, name]:
                if report is not None:
                    report.add_error("PREFAB_SOCKET_NODE", "Sockets must be direct Marker3D nodes with recognized cardinal names.")
                continue
            transform = Transform3D()
            for j in range(state.get_node_property_count(i)):
                if state.get_node_property_name(i, j) == "transform":
                    transform = state.get_node_property_value(i, j)
            side = DungeonStructuralPrefab.WALL_SIDES[index]
            expected = self._expected_position(side)
            outward = DungeonStructuralPrefab._normal(side)
            lateral = transform.origin.x if side == RoomOpening.Wall.FRONT or side == RoomOpening.Wall.BACK else transform.origin.z
            wall_width = self.authored_size.x if side == RoomOpening.Wall.FRONT or side == RoomOpening.Wall.BACK else self.authored_size.z
            # Door opening must remain inside the face after a conservative 0.2 m
            # wall-end margin. Vertical position stays anchored to the floor.
            limit = wall_width * 0.5 - self.doorway_width * 0.5 - 0.2
            off_axis = transform.origin.z - expected.z if side == RoomOpening.Wall.FRONT or side == RoomOpening.Wall.BACK else transform.origin.x - expected.x
            if abs(off_axis) > DungeonStructuralPrefab.EPS or abs(transform.origin.y) > DungeonStructuralPrefab.EPS or not is_finite(lateral) or abs(lateral) > limit + DungeonStructuralPrefab.EPS or (transform.basis * Vector3.FORWARD).distance_to(outward) > DungeonStructuralPrefab.EPS:
                if report is not None:
                    report.add_error("PREFAB_SOCKET_POSE", "%s must face outwards, remain on its wall face and leave room for a full-width door." % name)
                continue
            if (side in sockets) and report is not None:
                report.add_error("PREFAB_SOCKET_DUPLICATE", "Duplicate socket side %s." % name)
            sockets[side] = transform
        return sockets

    def _expected_position(self, wall):
        match wall:
            case RoomOpening.Wall.FRONT:
                return Vector3(0.0, 0.0, -self.authored_size.z * 0.5)
            case RoomOpening.Wall.BACK:
                return Vector3(0.0, 0.0, self.authored_size.z * 0.5)
            case RoomOpening.Wall.LEFT:
                return Vector3(-self.authored_size.x * 0.5, 0.0, 0.0)
        return Vector3(self.authored_size.x * 0.5, 0.0, 0.0)

    @staticmethod
    def _normal(wall):
        match wall:
            case RoomOpening.Wall.FRONT:
                return Vector3.FORWARD
            case RoomOpening.Wall.BACK:
                return Vector3.BACK
            case RoomOpening.Wall.LEFT:
                return Vector3.LEFT
        return Vector3.RIGHT

    def _check_box_clearance(self, box, pose, sockets, report):
        center = pose.origin
        half = box.size * 0.5
        if not center.is_finite() or not box.size.is_finite():
            report.add_error("PREFAB_COLLIDER_BOUNDS", "Collision collider must have finite dimensions.")
            return
        footprint = DungeonOrientedBounds.rectangle(center, Vector2(box.size.x, box.size.z), pose.basis)
        corner_x = pose.basis.x * half.x
        corner_z = pose.basis.z * half.z
        for sign_x in [-1, 1]:
            for sign_z in [-1, 1]:
                corner = center + float(sign_x) * corner_x + float(sign_z) * corner_z
                if abs(corner.x) > self.authored_size.x * 0.5 + DungeonStructuralPrefab.EPS or abs(corner.z) > self.authored_size.z * 0.5 + DungeonStructuralPrefab.EPS:
                    report.add_error("PREFAB_COLLIDER_BOUNDS", "The oriented static box must remain inside the authored rectangular room footprint.")
                    return
        # Conservative capsule clearance along two orthogonal interior legs.
        # A yaw-rotated physics obstacle is evaluated by SAT (not its AABB).
        radius = self.doorway_width * 0.5 - DungeonStructuralPrefab.EPS
        bottom = 0.0
        top = self.doorway_height - DungeonStructuralPrefab.EPS
        if center.y + half.y <= bottom + DungeonStructuralPrefab.EPS or center.y - half.y >= top - DungeonStructuralPrefab.EPS:
            return
        for side in sockets.keys():
            start = Vector3.ZERO
            target = sockets[side]
            finish = target.origin
            elbow = Vector3(finish.x, 0.0, 0.0) if int(side) == RoomOpening.Wall.FRONT or int(side) == RoomOpening.Wall.BACK else Vector3(0.0, 0.0, finish.z)
            for segment in [[start, elbow], [elbow, finish]]:
                p0 = segment[0]
                p1 = segment[1]
                length = p0.distance_to(p1)
                tunnel = None
                if length < DungeonStructuralPrefab.EPS:
                    tunnel = DungeonOrientedBounds.rectangle(p0, Vector2(radius * 2.0, radius * 2.0))
                else:
                    direction = p1 - p0
                    yaw = atan2(-direction.x, -direction.z)
                    tunnel = DungeonOrientedBounds.rectangle((p0 + p1) * 0.5, Vector2(radius * 2.0, length), Basis(Vector3.UP, yaw))
                if DungeonOrientedBounds.overlaps(tunnel, footprint):
                    report.add_error("PREFAB_WALKWAY_BLOCKED", "A rotated authored static box blocks an interior route to a socket.")
                    return
