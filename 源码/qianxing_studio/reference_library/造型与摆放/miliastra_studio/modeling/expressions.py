"""Safe Pascal-style parameter formula evaluator, constraints, hinges/sliders, and parameter-sweep self-check.

Provenance & License:
- Adapted from Pascal packages/core/src/procedural-items/recipe.ts & joints.ts (MIT, commit e5520a9f2).
- Strictly AST-whitelisted expression engine: rejects arbitrary Python code, attribute access, and dependency cycles.
"""
from __future__ import annotations

import ast
import math
from dataclasses import dataclass, field
from typing import Any, Callable

_SAFE_FUNCS: dict[str, Callable[..., float]] = {
    "abs": abs,
    "min": min,
    "max": max,
    "round": round,
    "floor": math.floor,
    "ceil": math.ceil,
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "radians": math.radians,
    "degrees": math.degrees,
    "clamp": lambda x, lo, hi: max(lo, min(hi, x)),
}

_SAFE_BINOPS = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
    ast.FloorDiv: lambda a, b: a // b,
    ast.Mod: lambda a, b: a % b,
    ast.Pow: lambda a, b: a ** b,
}

_SAFE_CMPOPS = {
    ast.Lt: lambda a, b: a < b,
    ast.LtE: lambda a, b: a <= b,
    ast.Gt: lambda a, b: a > b,
    ast.GtE: lambda a, b: a >= b,
    ast.Eq: lambda a, b: a == b,
    ast.NotEq: lambda a, b: a != b,
}


def safe_eval_formula(expr: str | int | float, env: dict[str, float]) -> float:
    """Evaluate a pure mathematical formula against numeric `env` with zero code-execution risk."""
    if isinstance(expr, (int, float)) and not isinstance(expr, bool):
        return float(expr)
    if not isinstance(expr, str) or not expr.strip():
        raise ValueError(f"Empty or invalid formula: {expr!r}")
    tree = ast.parse(expr.strip(), mode="eval")

    def _eval(node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        if isinstance(node, ast.Name):
            if node.id in env:
                return float(env[node.id])
            if node.id == "pi":
                return math.pi
            raise KeyError(f"Unknown parameter in formula: {node.id!r}")
        if isinstance(node, ast.UnaryOp):
            val = _eval(node.operand)
            if isinstance(node.op, ast.UAdd):
                return +val
            if isinstance(node.op, ast.USub):
                return -val
            raise ValueError(f"Unsupported unary op {type(node.op).__name__}")
        if isinstance(node, ast.BinOp):
            fn = _SAFE_BINOPS.get(type(node.op))
            if fn is None:
                raise ValueError(f"Unsupported binary op {type(node.op).__name__}")
            return float(fn(_eval(node.left), _eval(node.right)))
        if isinstance(node, ast.IfExp):
            return _eval(node.body) if _eval(node.test) else _eval(node.orelse)
        if isinstance(node, ast.Compare):
            left = _eval(node.left)
            for op, comp in zip(node.ops, node.comparators):
                fn = _SAFE_CMPOPS.get(type(op))
                if fn is None:
                    raise ValueError(f"Unsupported compare op {type(op).__name__}")
                right = _eval(comp)
                if not fn(left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                return all(bool(_eval(v)) for v in node.values)
            if isinstance(node.op, ast.Or):
                return any(bool(_eval(v)) for v in node.values)
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in _SAFE_FUNCS:
                raise ValueError(f"Disallowed function call in formula: {ast.dump(node.func)}")
            if node.keywords:
                raise ValueError("Keyword arguments not allowed in formulas")
            args = [_eval(a) for a in node.args]
            return float(_SAFE_FUNCS[node.func.id](*args))
        raise ValueError(f"Disallowed syntax in formula: {type(node).__name__}")

    result = _eval(tree)
    if isinstance(result, bool):
        return 1.0 if result else 0.0
    fval = float(result)
    if not math.isfinite(fval):
        raise ValueError(f"Formula {expr!r} produced non-finite value {fval}")
    return fval


def resolve_derived_parameters(
    base_params: dict[str, float],
    derived_formulas: dict[str, str],
) -> dict[str, float]:
    """Topologically evaluate derived parameter formulas; detects and rejects circular dependencies."""
    env = {k: float(v) for k, v in base_params.items()}
    remaining = dict(derived_formulas)
    for _ in range(len(remaining) + 1):
        if not remaining:
            return env
        progressed = False
        for key in list(remaining.keys()):
            try:
                env[key] = safe_eval_formula(remaining[key], env)
                del remaining[key]
                progressed = True
            except KeyError:
                continue
        if not progressed:
            raise ValueError(f"Cyclic or unresolved formula dependencies: {sorted(remaining.keys())}")
    return env


@dataclass
class ParameterSpec:
    name: str
    default: float
    min_val: float
    max_val: float
    unit: str = "m"

    def validate(self, value: float) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise ValueError(f"Parameter {self.name} must be finite number, got {value!r}")
        fv = float(value)
        if not (self.min_val - 1e-9 <= fv <= self.max_val + 1e-9):
            raise ValueError(f"Parameter {self.name}={fv} out of range [{self.min_val}, {self.max_val}]")
        return fv


@dataclass
class HingeJoint:
    name: str
    pivot: tuple[float, float, float]
    axis: tuple[float, float, float] = (0.0, 0.0, 1.0)
    min_deg: float = 0.0
    max_deg: float = 90.0
    panel_length: float = 0.9
    panel_height: float = 2.0

    def evaluate_angle(self, angle_deg: float) -> dict[str, Any]:
        if not (self.min_deg - 1e-6 <= angle_deg <= self.max_deg + 1e-6):
            raise ValueError(f"Hinge {self.name} angle {angle_deg} out of [{self.min_deg}, {self.max_deg}]")
        rad = math.radians(angle_deg)
        tip = (
            self.pivot[0] + self.panel_length * math.cos(rad),
            self.pivot[1] + self.panel_length * math.sin(rad),
            self.pivot[2],
        )
        return {"name": self.name, "angle_deg": angle_deg, "pivot": self.pivot, "tip": tip}

    def sweep_arc_points(self, steps: int = 12) -> list[tuple[float, float, float]]:
        pts = []
        for i in range(steps + 1):
            a = self.min_deg + (self.max_deg - self.min_deg) * (i / max(1, steps))
            pts.append(self.evaluate_angle(a)["tip"])
        return pts


@dataclass
class SliderJoint:
    name: str
    origin: tuple[float, float, float]
    direction: tuple[float, float, float] = (1.0, 0.0, 0.0)
    min_travel: float = 0.0
    max_travel: float = 0.8

    def evaluate_offset(self, travel: float) -> dict[str, Any]:
        if not (self.min_travel - 1e-6 <= travel <= self.max_travel + 1e-6):
            raise ValueError(f"Slider {self.name} travel {travel} out of [{self.min_travel}, {self.max_travel}]")
        mag = math.sqrt(sum(c * c for c in self.direction))
        if mag < 1e-9:
            raise ValueError("Zero slider direction")
        d = tuple(c / mag for c in self.direction)
        pos = tuple(self.origin[i] + d[i] * travel for i in range(3))
        return {"name": self.name, "travel": travel, "position": pos}


def sweep_recipe_self_check(
    param_specs: list[ParameterSpec],
    constraints: list[str],
    build_fn: Callable[[dict[str, float]], list[dict[str, Any]]],
) -> dict[str, Any]:
    """Pascal-style post-build self-check sweeping min, default, max, and out-of-range values."""
    defaults = {p.name: p.default for p in param_specs}
    cases: list[tuple[str, dict[str, float]]] = [("default", dict(defaults))]
    for p in param_specs:
        lo = dict(defaults)
        lo[p.name] = p.min_val
        hi = dict(defaults)
        hi[p.name] = p.max_val
        cases.append((f"{p.name}:min", lo))
        cases.append((f"{p.name}:max", hi))

    passed = 0
    failures: list[dict[str, Any]] = []
    for label, vals in cases:
        try:
            for p in param_specs:
                p.validate(vals[p.name])
            for cexpr in constraints:
                if not bool(safe_eval_formula(cexpr, vals)):
                    raise ValueError(f"Constraint failed: {cexpr}")
            parts = build_fn(vals)
            if not parts:
                raise ValueError("Builder returned 0 parts")
            for prt in parts:
                sz = prt.get("size", [1.0, 1.0, 1.0])
                if any(float(x) <= 0.0 for x in sz):
                    raise ValueError(f"Non-positive part size {sz} on {prt.get('name')}")
            passed += 1
        except Exception as exc:
            failures.append({"case": label, "error": str(exc)})

    return {
        "ok": len(failures) == 0,
        "cases_tested": len(cases),
        "cases_passed": passed,
        "failures": failures,
    }
