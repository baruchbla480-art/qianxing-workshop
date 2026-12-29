"""Atrium 所用的 Godot 4 数值语义。米制、Y 向上，最后在输出层做一次换轴。
参照 Atrium 的 DungeonConfig 与 RoomPlacementData。PCG32 为本地可复现的排布随机数。
"""
from __future__ import annotations

import math
from struct import Struct

_FLOAT = Struct('<f')


def _f(number):
    return _FLOAT.unpack(_FLOAT.pack(number))[0]


class RandomNumberGenerator:
    """Godot RandomPCG 的局部状态、带界整数拒绝抽样和浮点指数抽样。"""
    _MASK = (1 << 64) - 1
    _INC = (1442695040888963407 << 1) | 1

    @property
    def seed(self):
        return self._seed

    @seed.setter
    def seed(self, value):
        self._seed = value
        self._state = 0
        self._next()
        self._state = (self._state + value) & self._MASK
        self._next()

    def _next(self):
        old = self._state
        self._state = (old * 6364136223846793005 + self._INC) & self._MASK
        x = (((old >> 18) ^ old) >> 27) & 0xffffffff
        r = old >> 59
        return ((x >> r) | (x << ((-r) & 31))) & 0xffffffff

    def randi_range(self, a, b):
        if a == b:
            return a
        low, n = min(a, b), abs(b - a) + 1
        threshold = (1 << 32) % n
        while True:
            raw = self._next()
            if raw >= threshold:
                return low + raw % n

    def randf(self):
        proto = self._next()
        if not proto:
            return 0.0
        return math.ldexp(_f(self._next() | 0x80000001), proto.bit_length() - 64)

    def randf_range(self, a, b):
        return _f(_f(self.randf() * _f(b - a)) + a)


class Vector2:
    __slots__ = ('x', 'y')

    def __init__(self, x=0, y=0):
        self.x, self.y = x, y

    def __iter__(self):
        yield self.x
        yield self.y

    def __getitem__(self, index):
        return tuple(self)[index]

    def __len__(self):
        return 2

    def __repr__(self):
        return str(tuple(self))

    def __eq__(self, other):
        return isinstance(other, Vector2) and tuple(self) == tuple(other)

    def __add__(self, b):
        return type(self)(*(x + y for x, y in zip(self, b)))

    def __sub__(self, b):
        return type(self)(*(x - y for x, y in zip(self, b)))

    def __neg__(self):
        return type(self)(*(-x for x in self))

    def __mul__(self, n):
        if isinstance(n, Vector2):
            return type(self)(*(x * y for x, y in zip(self, n)))
        return type(self)(*(x * n for x in self))

    __rmul__ = __mul__

    def __truediv__(self, n):
        return type(self)(*(x / n for x in self))

    def is_equal_approx(self, other):
        return all(math.isclose(x, y, abs_tol=1e-5, rel_tol=1e-5) for x,y in zip(self, other))

    def is_finite(self):
        return all(map(math.isfinite, self))

    def length(self):
        return math.hypot(*self)

    def normalized(self):
        n = self.length()
        return self / n if n else type(self)()

    def distance_to(self, other):
        return math.dist(self, other)

    def dot(self, other):
        return sum(x * y for x, y in zip(self, other))


class Vector2i(Vector2):
    __slots__ = ()

    def __hash__(self):
        return hash((self.x, self.y))


class Vector3(Vector2):
    __slots__ = ('z',)

    def __init__(self, x=0.0, y=0.0, z=0.0):
        self.x, self.y, self.z = x, y, z

    def __iter__(self):
        yield self.x
        yield self.y
        yield self.z

    def __len__(self):
        return 3


Vector2.ZERO = Vector2()
Vector2i.ZERO = Vector2i()
Vector2i.LEFT, Vector2i.RIGHT = Vector2i(-1, 0), Vector2i(1, 0)
Vector2i.UP, Vector2i.DOWN = Vector2i(0, -1), Vector2i(0, 1)
Vector3.ZERO = Vector3()
Vector3.UP, Vector3.DOWN = Vector3(0, 1, 0), Vector3(0, -1, 0)
Vector3.RIGHT, Vector3.LEFT = Vector3(1, 0, 0), Vector3(-1, 0, 0)
Vector3.FORWARD, Vector3.BACK = Vector3(0, 0, -1), Vector3(0, 0, 1)


class Basis:
    """水平旋转与三列基向量。保留原始轴，用于检查倾斜、镜像和缩放。"""
    __slots__ = ('x', 'y', 'z')

    def __init__(self, axis=Vector3.UP, angle=0.0, z=None):
        if z is not None:
            self.x, self.y, self.z = axis, angle, z
        else:
            if axis != Vector3.UP:
                raise ValueError('Atrium 的房间只绕竖轴旋转')
            c, s = math.cos(angle), math.sin(angle)
            self.x, self.y, self.z = Vector3(c,0,-s), Vector3.UP, Vector3(s,0,c)

    def __mul__(self, b):
        if isinstance(b, Basis):
            return Basis(self * b.x, self * b.y, self * b.z)
        return self.x*b.x + self.y*b.y + self.z*b.z

    def is_finite(self):
        return self.x.is_finite() and self.y.is_finite() and self.z.is_finite()

    def determinant(self):
        a,b,c = self.x,self.y,self.z
        return a.x*(b.y*c.z-b.z*c.y)-a.y*(b.x*c.z-b.z*c.x)+a.z*(b.x*c.y-b.y*c.x)

    def is_equal_approx(self, b):
        return self.x.is_equal_approx(b.x) and self.y.is_equal_approx(b.y) and self.z.is_equal_approx(b.z)

    def get_euler(self):
        return Vector3(0.0,math.atan2(self.z.x,self.z.z),0.0)


Basis.IDENTITY = Basis()


class Transform3D:
    __slots__ = ('basis','origin')

    def __init__(self, basis=Basis.IDENTITY, origin=Vector3.ZERO):
        self.basis, self.origin = basis, Vector3(*origin)

    def __mul__(self, other):
        if isinstance(other, Transform3D):
            return Transform3D(self.basis * other.basis, self * other.origin)
        return self.basis * other + self.origin

    def is_equal_approx(self, b):
        return self.basis.is_equal_approx(b.basis) and self.origin.is_equal_approx(b.origin)

    def affine_inverse(self):
        # Docking accepts only rigid yaw poses, checked before taking this inverse.
        inverse = Basis(Vector3.UP, -self.basis.get_euler().y)
        return Transform3D(inverse, inverse * -self.origin)


Transform3D.IDENTITY = Transform3D()
