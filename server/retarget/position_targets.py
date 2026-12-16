"""Generic world-position targets for Robot body-local points.

The runtime contract is intentionally Robot-agnostic:

* ``body`` names a compiled MuJoCo body.
* ``point`` is a semantic label. ``origin`` always means the body origin.
* ``local_position`` snapshots the point in body-local coordinates.
* ``xyz`` is the per-frame target in world coordinates.

CSV is a human-readable/debug representation only.  Production IK consumes the
NPZ arrays directly.
"""
from __future__ import annotations

from dataclasses import dataclass
import csv
from pathlib import Path
from typing import Any, Iterable

import mujoco
import mink
import numpy as np


ORIGIN_POINT_NAME = "origin"
POSITION_TARGET_FIELDS = (
    "position_target_body",
    "position_target_point",
    "position_target_local_position",
    "position_target_xyz",
)


@dataclass(frozen=True)
class PositionTargetDefinition:
    body_name: str
    point_name: str
    local_position: np.ndarray

    @property
    def key(self) -> tuple[str, str]:
        return (self.body_name, self.point_name)

    @property
    def diagnostic_name(self) -> str:
        return f"{self.body_name}:{self.point_name}"


@dataclass(frozen=True)
class PositionTargetTable:
    definitions: tuple[PositionTargetDefinition, ...]
    xyz: np.ndarray

    @property
    def frame_count(self) -> int:
        return int(self.xyz.shape[0])

    @property
    def target_count(self) -> int:
        return int(self.xyz.shape[1])

    def index_by_key(self) -> dict[tuple[str, str], int]:
        return {definition.key: index for index, definition in enumerate(self.definitions)}


def _string_array(values: Iterable[str]) -> np.ndarray:
    return np.asarray([str(value) for value in values], dtype=np.str_)


def position_target_arrays(
    definitions: Iterable[PositionTargetDefinition],
    xyz: np.ndarray,
) -> dict[str, np.ndarray]:
    """Return canonical NPZ arrays for a sequence of body-local points."""
    definitions = tuple(definitions)
    xyz = np.asarray(xyz, dtype=np.float64)
    if xyz.ndim != 3 or xyz.shape[1:] != (len(definitions), 3):
        raise ValueError(
            "Position target XYZ must have shape (frames, target_count, 3)"
        )
    if not np.all(np.isfinite(xyz)):
        raise ValueError("Position target XYZ contains NaN/Inf")
    keys = [definition.key for definition in definitions]
    if len(keys) != len(set(keys)):
        raise ValueError("Position target body/point pairs must be unique")
    local = np.asarray(
        [definition.local_position for definition in definitions], dtype=np.float64
    )
    if local.shape != (len(definitions), 3) or not np.all(np.isfinite(local)):
        raise ValueError("Position target local positions must be finite XYZ")
    for definition, value in zip(definitions, local):
        if not definition.body_name:
            raise ValueError("Position target body must not be empty")
        if not definition.point_name:
            raise ValueError("Position target point must not be empty")
        if definition.point_name == ORIGIN_POINT_NAME and not np.allclose(
            value, 0.0, atol=1e-12
        ):
            raise ValueError("point=origin must use local_position [0, 0, 0]")
    return {
        "position_target_body": _string_array(
            definition.body_name for definition in definitions
        ),
        "position_target_point": _string_array(
            definition.point_name for definition in definitions
        ),
        "position_target_local_position": local,
        "position_target_xyz": xyz,
    }


def load_position_target_table(
    target: dict[str, Any], *, expected_frames: int | None = None
) -> PositionTargetTable:
    missing = [field for field in POSITION_TARGET_FIELDS if field not in target]
    if missing:
        raise ValueError(
            "Target NPZ is missing canonical position target fields: "
            + ", ".join(missing)
        )
    bodies = np.asarray(target["position_target_body"])
    points = np.asarray(target["position_target_point"])
    local = np.asarray(target["position_target_local_position"], dtype=np.float64)
    xyz = np.asarray(target["position_target_xyz"], dtype=np.float64)
    if bodies.ndim != 1 or points.shape != bodies.shape:
        raise ValueError("Position target body/point arrays must be one-dimensional")
    count = int(len(bodies))
    if local.shape != (count, 3):
        raise ValueError(
            f"Invalid position_target_local_position: expected {(count, 3)}"
        )
    if xyz.ndim != 3 or xyz.shape[1:] != (count, 3):
        raise ValueError(
            "Invalid position_target_xyz: expected (frames, target_count, 3)"
        )
    if expected_frames is not None and xyz.shape[0] != int(expected_frames):
        raise ValueError("Position target frame count does not match target timeline")
    definitions = tuple(
        PositionTargetDefinition(
            body_name=str(body),
            point_name=str(point),
            local_position=np.asarray(position, dtype=np.float64).copy(),
        )
        for body, point, position in zip(bodies, points, local)
    )
    # Reuse the canonical validator so load/save enforce identical semantics.
    position_target_arrays(definitions, xyz)
    return PositionTargetTable(definitions=definitions, xyz=xyz.copy())


def _body_id(model: mujoco.MjModel, body_name: str) -> int:
    body_id = int(mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, body_name))
    if body_id < 0:
        raise ValueError(f"Position target body not found: {body_name}")
    return body_id


def body_point_world_position(
    data: mujoco.MjData, body_id: int, local_position: np.ndarray
) -> np.ndarray:
    rotation = np.asarray(data.xmat[int(body_id)], dtype=np.float64).reshape(3, 3)
    return (
        np.asarray(data.xpos[int(body_id)], dtype=np.float64)
        + rotation @ np.asarray(local_position, dtype=np.float64)
    )


def body_point_jacobian(
    model: mujoco.MjModel,
    data: mujoco.MjData,
    body_id: int,
    local_position: np.ndarray,
) -> np.ndarray:
    jacobian = np.zeros((3, model.nv), dtype=np.float64)
    rotational = np.zeros((3, model.nv), dtype=np.float64)
    point = body_point_world_position(data, body_id, local_position)
    mujoco.mj_jac(model, data, jacobian, rotational, point, int(body_id))
    return jacobian


class BodyPointPositionTask(mink.Task):
    """World-XYZ Mink task for one point fixed in a Robot body frame."""

    error_kind = "distance"

    k = 3

    def __init__(
        self,
        model: mujoco.MjModel,
        *,
        body_name: str,
        point_name: str,
        local_position: np.ndarray,
        cost: np.ndarray | list[float] | tuple[float, float, float],
        gain: float = 1.0,
        lm_damping: float = 0.0,
    ):
        cost_array = np.asarray(cost, dtype=float)
        if (
            cost_array.shape != (3,)
            or not np.all(np.isfinite(cost_array))
            or np.any(cost_array < 0.0)
        ):
            raise ValueError(
                "Body-point position task cost must be three non-negative values"
            )
        local = np.asarray(local_position, dtype=np.float64)
        if local.shape != (3,) or not np.all(np.isfinite(local)):
            raise ValueError("Body-point local position must be finite XYZ")
        body_name = str(body_name)
        point_name = str(point_name)
        if not body_name or not point_name:
            raise ValueError("Body-point body and point names must not be empty")
        if point_name == ORIGIN_POINT_NAME and not np.allclose(local, 0.0, atol=1e-12):
            raise ValueError("point=origin must use local_position [0, 0, 0]")
        super().__init__(cost=cost_array, gain=gain, lm_damping=lm_damping)
        self.model = model
        self.body_name = body_name
        self.point_name = point_name
        self.body_id = _body_id(model, body_name)
        self.local_position = local.copy()
        self.target_xyz: np.ndarray | None = None

    @property
    def key(self) -> tuple[str, str]:
        return (self.body_name, self.point_name)

    def set_target(self, target_xyz: np.ndarray) -> None:
        target = np.asarray(target_xyz, dtype=float)
        if target.shape != (3,) or not np.all(np.isfinite(target)):
            raise ValueError("Body-point position target must be a finite XYZ vector")
        self.target_xyz = target.copy()

    def world_position(self, configuration) -> np.ndarray:
        return body_point_world_position(
            configuration.data, self.body_id, self.local_position
        )

    def compute_error(self, configuration) -> np.ndarray:
        if self.target_xyz is None:
            raise RuntimeError("Body-point position target is not set")
        return self.world_position(configuration) - self.target_xyz

    def compute_jacobian(self, configuration) -> np.ndarray:
        return body_point_jacobian(
            self.model, configuration.data, self.body_id, self.local_position
        )


def write_position_target_csv(
    path: Path,
    *,
    frame: np.ndarray,
    table: PositionTargetTable,
) -> Path:
    """Write the agreed debug format: frame,body,point,x,y,z.

    One target point occupies one row per frame.  ``origin`` is explicit and an
    empty ``point`` field is never used as a synonym.
    """
    frame = np.asarray(frame)
    if frame.shape != (table.frame_count,):
        raise ValueError("Position target CSV frame array length mismatch")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("frame", "body", "point", "x", "y", "z"))
        for frame_index, frame_value in enumerate(frame):
            for target_index, definition in enumerate(table.definitions):
                xyz = table.xyz[frame_index, target_index]
                writer.writerow((
                    int(frame_value),
                    definition.body_name,
                    definition.point_name,
                    float(xyz[0]),
                    float(xyz[1]),
                    float(xyz[2]),
                ))
    return path
