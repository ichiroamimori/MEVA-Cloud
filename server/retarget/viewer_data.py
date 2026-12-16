# -*- coding: utf-8 -*-
from __future__ import annotations

import csv
import hashlib
import io
import json
import struct
from pathlib import Path
from typing import Any

import mujoco
import numpy as np

try:
    from .foot_support import load_foot_support_definition, support_point_world_positions, support_point_metadata
    from .meva_schema import MEVA_GCP_COLUMN_INDICES
    from .motion_io import load_motion
except ImportError:
    from foot_support import load_foot_support_definition, support_point_world_positions, support_point_metadata
    from meva_schema import MEVA_GCP_COLUMN_INDICES
    from motion_io import load_motion
from server.capsule_identity import is_valid_capsule_id

LEGACY_MAGIC = b"MEVAVW01"
MAGIC = b"MEVAVW02"
FORMAT_VERSION = 7

MEVA_SEGMENTS = [
    "Pelvis", "LumbarSpine", "Thoracic2", "Head",
    "LeftScapula", "LeftUpperArm", "LeftForearm", "LeftHand",
    "RightScapula", "RightUpperArm", "RightForearm", "RightHand",
    "LeftUpperLeg", "LeftLowerLeg", "LeftFoot",
    "RightUpperLeg", "RightLowerLeg", "RightFoot",
]

# Anatomical joint centers already solved by MEVA and stored in the CSV as
# <Joint>_g_x/y/z.  These are intentionally kept separate from segment
# origins (<Segment>_g_x/y/z): the two are not generally coincident.
MEVA_JOINTS = [
    "Neck",
    "LeftSCJoint", "LeftShoulder", "LeftElbow", "LeftWrist",
    "RightSCJoint", "RightShoulder", "RightElbow", "RightWrist",
    "LumbosacralJoint", "ThoracolumbarJoint",
    "LeftHip", "LeftKnee", "LeftAnkle",
    "RightHip", "RightKnee", "RightAnkle",
]


def _read_header(path: Path) -> dict[str, Any] | None:
    try:
        with path.open("rb") as f:
            magic = f.read(8)
            if magic == MAGIC:
                struct.unpack("<I", f.read(4))[0]  # fixed-header format version
            elif magic != LEGACY_MAGIC:
                return None
            header_len = struct.unpack("<I", f.read(4))[0]
            return json.loads(f.read(header_len).decode("utf-8"))
    except Exception:
        return None


def _is_current(path: Path, kind: str) -> bool:
    if not path.exists():
        return False
    h = _read_header(path)
    minimum_version = FORMAT_VERSION
    if not (
        h
        and int(h.get("format_version", 0)) >= minimum_version
        and h.get("kind") == kind
    ):
        return False
    if kind == "meva":
        block_names = {b.get("name") for b in h.get("blocks", [])}
        if (
            "joint_pos" not in block_names
            or "gcp" not in block_names
            or not h.get("joint_names")
            or not is_valid_capsule_id(str(h.get("capsule_id") or ""))
        ):
            return False
    return True


def _viewer_bin_layout(path: Path) -> tuple[dict[str, Any], int, int]:
    file_size = path.stat().st_size
    with path.open("rb") as stream:
        magic = stream.read(8)
        if magic == MAGIC:
            fixed = stream.read(8)
            if len(fixed) != 8:
                raise ValueError("Viewer binary is truncated")
            fixed_version, header_length = struct.unpack("<II", fixed)
            payload_start = 16 + header_length
        elif magic == LEGACY_MAGIC:
            raw_length = stream.read(4)
            if len(raw_length) != 4:
                raise ValueError("Viewer binary is truncated")
            fixed_version = None
            header_length = struct.unpack("<I", raw_length)[0]
            payload_start = 12 + header_length
        else:
            raise ValueError("Unsupported viewer binary magic")
        if payload_start > file_size or header_length > 16 * 1024 * 1024:
            raise ValueError("Viewer binary header is invalid")
        raw_header = stream.read(header_length)
    if len(raw_header) != header_length:
        raise ValueError("Viewer binary is truncated")
    header = json.loads(raw_header.decode("utf-8"))
    if not isinstance(header, dict):
        raise ValueError("Viewer binary header must be an object")
    if fixed_version is not None and int(header.get("format_version", -1)) != fixed_version:
        raise ValueError("Viewer binary format version mismatch")
    return header, payload_start, file_size


def read_viewer_bin_blocks(
    path: Path,
    *,
    names: set[str] | None = None,
    frame_start: int | None = None,
    frame_stop: int | None = None,
) -> tuple[dict[str, Any], dict[str, np.ndarray]]:
    """Read selected blocks and an optional contiguous first-axis frame slice."""
    header, payload_start, file_size = _viewer_bin_layout(path)
    dtype_by_name = {
        "float32": np.dtype("<f4"),
        "int32": np.dtype("<i4"),
        "uint8": np.dtype("u1"),
    }
    arrays: dict[str, np.ndarray] = {}
    descriptors: dict[str, tuple[np.dtype, tuple[int, ...], int, int]] = {}
    for block in header.get("blocks", []):
        if not isinstance(block, dict):
            raise ValueError("Viewer binary block descriptor is invalid")
        name = str(block.get("name") or "")
        dtype = dtype_by_name.get(str(block.get("dtype") or ""))
        shape = tuple(int(value) for value in block.get("shape", []))
        offset = int(block.get("offset", -1))
        nbytes = int(block.get("nbytes", -1))
        if (
            not name or name in descriptors or dtype is None or offset < 0 or nbytes < 0
            or any(value < 0 for value in shape)
        ):
            raise ValueError("Viewer binary block descriptor is invalid")
        expected = int(np.prod(shape, dtype=np.int64)) * dtype.itemsize
        start = payload_start + offset
        stop = start + nbytes
        if expected != nbytes or start < payload_start or stop > file_size:
            raise ValueError(f"Viewer binary block is invalid: {name}")
        descriptors[name] = (dtype, shape, start, nbytes)
    requested = set(descriptors) if names is None else set(names)
    missing = sorted(requested.difference(descriptors))
    if missing:
        raise KeyError(f"Viewer binary blocks are missing: {missing}")
    with path.open("rb") as stream:
        for name in requested:
            dtype, shape, start, nbytes = descriptors[name]
            output_shape = shape
            read_start = start
            read_nbytes = nbytes
            if frame_start is not None or frame_stop is not None:
                if not shape:
                    raise ValueError(f"Viewer binary block has no frame axis: {name}")
                first = 0 if frame_start is None else int(frame_start)
                last = shape[0] if frame_stop is None else int(frame_stop)
                if first < 0 or last < first or last > shape[0]:
                    raise ValueError(f"Viewer binary frame slice is invalid: {name}")
                row_nbytes = int(np.prod(shape[1:], dtype=np.int64)) * dtype.itemsize
                read_start += first * row_nbytes
                read_nbytes = (last - first) * row_nbytes
                output_shape = (last - first, *shape[1:])
            stream.seek(read_start)
            raw = stream.read(read_nbytes)
            if len(raw) != read_nbytes:
                raise ValueError(f"Viewer binary block is truncated: {name}")
            arrays[name] = np.frombuffer(raw, dtype=dtype).reshape(output_shape).copy()
    return header, arrays


def read_viewer_bin(path: Path) -> tuple[dict[str, Any], dict[str, np.ndarray]]:
    """Read all legacy/current viewer blocks with strict bounds."""
    return read_viewer_bin_blocks(path)


def _serialize_bin(metadata: dict[str, Any], arrays: dict[str, np.ndarray]) -> bytes:
    """Serialize the viewer container to bytes without creating a file."""
    blocks = []
    offset = 0
    payloads = []
    for name, arr0 in arrays.items():
        arr = np.ascontiguousarray(arr0)
        if arr.dtype == np.uint8:
            arr = arr.astype("u1", copy=False)
            dtype = "uint8"
        elif arr.dtype.kind in "iu":
            arr = arr.astype("<i4", copy=False)
            dtype = "int32"
        else:
            arr = arr.astype("<f4", copy=False)
            dtype = "float32"
        raw = arr.tobytes(order="C")
        descriptor = {
            "name": name,
            "dtype": dtype,
            "shape": list(arr.shape),
            "offset": offset,
            "nbytes": len(raw),
        }
        descriptor.update(dict(metadata.get("array_metadata", {}).get(name, {})))
        blocks.append(descriptor)
        payloads.append(raw)
        offset += len(raw)

    header = {
        **metadata,
        "format": "MEVA Viewer Binary",
        "format_version": FORMAT_VERSION,
        "schema_version": str(metadata.get("schema_version", "1.0")),
        "endianness": "little",
        "array_offset_basis": "payload_start",
        "blocks": blocks,
    }
    header_raw = json.dumps(
        header, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")

    out = io.BytesIO()
    out.write(MAGIC)
    out.write(struct.pack("<I", FORMAT_VERSION))
    out.write(struct.pack("<I", len(header_raw)))
    out.write(header_raw)
    for raw in payloads:
        out.write(raw)
    return out.getvalue()


def _write_bin(path: Path, metadata: dict[str, Any], arrays: dict[str, np.ndarray]) -> None:
    """Write a cached viewer container. Used only for the capsule-level MEVA cache."""
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = _serialize_bin(metadata, arrays)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(raw)
    tmp.replace(path)


def write_viewer_bin(
    path: Path, metadata: dict[str, Any], arrays: dict[str, np.ndarray]
) -> Path:
    """Persist one self-describing viewer binary atomically."""
    _write_bin(path, metadata, arrays)
    return path


def _hinge_info(model: mujoco.MjModel):
    out = []
    for j in range(model.njnt):
        if model.jnt_type[j] != mujoco.mjtJoint.mjJNT_HINGE:
            continue
        name = mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_JOINT, j)
        out.append((name or f"joint_{j}", int(model.jnt_qposadr[j])))
    return out


def _body_names(model: mujoco.MjModel) -> list[str]:
    names = []
    for i in range(1, model.nbody):  # skip world
        name = mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_BODY, i)
        names.append(name or f"body_{i}")
    return names


def build_retarget_viewer_bytes(
    repo_root: Path,
    capsule_id: str,
    robot_variant: str,
    run_id: str,
    user_id: str = "local_user",
    stage: str = "primary",
    main_id: str = "legacy",
    post_id: str = "new",
) -> bytes:
    """Build legacy/Main viewer bytes from canonical NPZ or legacy PKL."""
    stage = str(stage).strip().lower()
    if stage not in {"primary", "main", "post"}:
        raise ValueError(f"Unsupported retarget viewer stage: {stage}")

    run_dir = (
        repo_root / "workspace" / "users" / user_id / "capsules"
        / capsule_id / "retarget" / robot_variant / run_id
    )
    file_id = run_id
    if stage in {"main", "post"} and main_id != "legacy":
        preferred = run_dir / main_id
        legacy = run_dir / "main" / main_id
        run_dir = preferred if preferred.exists() or not legacy.exists() else legacy
        file_id = main_id
    if stage == "post":
        import re
        if (
            not re.fullmatch(r"\d{10}-\d{2}", main_id)
            or not main_id.startswith(f"{run_id}-")
            or not re.fullmatch(r"\d{10}-\d{2}-P\d{2}", post_id)
            or not post_id.startswith(f"{main_id}-P")
        ):
            raise ValueError("Invalid Post viewer result identity")
        run_dir = run_dir / post_id
        file_id = post_id
    motion_stem = file_id if stage == "post" else f"{file_id}_{stage}"
    motion_path = run_dir / f"{motion_stem}.npz"
    if not motion_path.exists():
        legacy_candidates = [run_dir / f"{motion_stem}.pkl"]
        if stage == "primary":
            legacy_candidates.append(run_dir / "primary.pkl")
        legacy = next((path for path in legacy_candidates if path.exists()), None)
        if legacy is not None:
            motion_path = legacy
    if not motion_path.exists():
        raise FileNotFoundError(
            f"Retarget motion not found for stage '{stage}': {motion_path}"
        )

    config_path = (
        run_dir / f"{post_id}_config.json" if stage == "post" else
        run_dir / f"{main_id}_main_config.json"
        if stage == "main" and main_id != "legacy"
        else run_dir / f"{run_id}_primary_config.json"
    )
    if not config_path.exists():
        if stage == "post":
            raise FileNotFoundError(f"Post config not found: {config_path}")
        legacy_candidates = (
            (run_dir / "main.json", run_dir / f"{main_id}_main.json")
            if stage == "main" and main_id != "legacy"
            else (run_dir / f"{run_id}_config.json", run_dir / "config.json")
        )
        config_path = next((path for path in legacy_candidates if path.exists()), config_path)
        if not config_path.exists():
            raise FileNotFoundError(
                f"Run config not found: {config_path}"
            )

    with config_path.open("r", encoding="utf-8") as f:
        cfg = json.load(f)
    pkl = load_motion(motion_path)

    root_pos = np.asarray(pkl["root_pos"], dtype=np.float32)
    root_rot = np.asarray(pkl["root_rot"], dtype=np.float32)
    dof_pos = np.asarray(pkl["dof_pos"], dtype=np.float32)
    n = int(root_pos.shape[0])

    source_frames = pkl.get("source_frame_indices")
    if source_frames is None:
        fr = cfg.get("frame_range", {})
        start = int(fr.get("start", 0))
        step = int(fr.get("step", 1))
        source_frames = start + np.arange(n, dtype=np.int32) * step
    source_frames = np.asarray(source_frames, dtype=np.int32)
    local_frames = np.arange(n, dtype=np.int32)
    source_frame_float = np.asarray(
        pkl.get("source_frame_float", source_frames), dtype=np.float64
    )
    if source_frame_float.shape != (n,):
        source_frame_float = source_frames.astype(np.float64)
    fps = float(pkl.get("fps", cfg["source"]["sampling_rate_hz"]))
    time_s = np.asarray(
        pkl.get("time_s", np.arange(n, dtype=np.float64) / fps),
        dtype=np.float64,
    )
    if time_s.shape != (n,):
        time_s = np.arange(n, dtype=np.float64) / fps

    xml_path = (repo_root / cfg["robot"]["mjcf"]).resolve()
    model = mujoco.MjModel.from_xml_path(str(xml_path))
    data = mujoco.MjData(model)

    bodies = _body_names(model)
    body_ids = np.arange(1, model.nbody, dtype=np.int32)
    link_pos = np.empty((n, len(body_ids), 3), dtype=np.float32)
    link_quat = np.empty((n, len(body_ids), 4), dtype=np.float32)

    support_definition = load_foot_support_definition(model, cfg)
    geom_names: list[str] = []
    for side in ("left", "right"):
        geom_names.extend(support_definition.sides[side].display_names)
        geom_names.append(f"{side}_sole_min")
    geom_pos = np.empty((n, len(geom_names), 3), dtype=np.float32)

    hinges = _hinge_info(model)
    if len(hinges) != dof_pos.shape[1]:
        raise ValueError(
            f"Motion dof count {dof_pos.shape[1]} does not match "
            f"MJCF hinge count {len(hinges)}"
        )

    # Find the single free joint.
    free_joints = [
        j for j in range(model.njnt)
        if model.jnt_type[j] == mujoco.mjtJoint.mjJNT_FREE
    ]
    if len(free_joints) != 1:
        raise ValueError(f"Expected one free joint, got {len(free_joints)}")
    free_qadr = int(model.jnt_qposadr[free_joints[0]])

    root_order = (
        pkl.get("metadata", {}).get("root_rot_order")
        or cfg.get("output", {}).get("root_rot_order", "xyzw")
    )

    for i in range(n):
        data.qpos[:] = model.qpos0
        data.qpos[free_qadr:free_qadr + 3] = root_pos[i]
        r = root_rot[i]
        if root_order == "xyzw":
            wxyz = np.array([r[3], r[0], r[1], r[2]], dtype=float)
        else:
            wxyz = np.asarray(r, dtype=float)
        wxyz /= max(np.linalg.norm(wxyz), 1e-12)
        data.qpos[free_qadr + 3:free_qadr + 7] = wxyz

        for k, (_, qadr) in enumerate(hinges):
            data.qpos[qadr] = dof_pos[i, k]

        mujoco.mj_forward(model, data)
        link_pos[i] = data.xpos[body_ids]
        link_quat[i] = data.xquat[body_ids]
        geom_index = 0
        for side in ("left", "right"):
            positions = np.asarray(
                support_point_world_positions(data, support_definition.sides[side]),
                dtype=np.float32,
            )
            geom_pos[i, geom_index:geom_index + 4] = positions
            geom_pos[i, geom_index + 4] = positions[int(np.argmin(positions[:, 2]))]
            geom_index += 5

    # Viewer orientation comparison needs the same MEVA->robot frame
    # conversion used by Primary.  Persist the run's offset snapshot in
    # metadata so browser-side Roll/Pitch/Yaw compares like with like.
    mapping_offsets = {}
    try:
        from .check_offsets import load_approved_offsets
        loaded_offsets, _, _ = load_approved_offsets(config_path)
        mapping_offsets = {
            name: np.asarray(value, dtype=float).tolist()
            for name, value in loaded_offsets.items()
        }
    except Exception:
        mapping_offsets = {}

    world_alignment = (
        cfg.get("world_alignment", {})
        .get("offset_quaternion_wxyz", [1.0, 0.0, 0.0, 0.0])
    )

    from .motion_viewer import robot_skeleton_metadata

    return _serialize_bin(
        {
            **robot_skeleton_metadata(cfg, bodies, stage=stage, xml_path=xml_path),
            "kind": "retarget",
            "stage": stage,
            "capsule_id": capsule_id,
            "retargeted_data_id": run_id,
            "robot_variant": robot_variant,
            "fps": fps,
            # New trajectories are indexed by their local Primary/Main frame.
            # The authoritative link back to MEVA remains in the arrays below.
            "source_frame_start": 0,
            "source_frame_stop": n,
            "source_frame_step": 1,
            "frame_count": n,
            "root_rot_order": root_order,
            "joint_names": [name for name, _ in hinges],
            "link_names": bodies,
            "geom_names": geom_names,
            "foot_support_points": support_point_metadata(support_definition),
            "foot_support_point_names": [
                name for side in ("left", "right")
                for name in support_definition.sides[side].display_names
            ],
            "geom_position_note": (
                "Four sole contact GEOM centers per Foot plus the full XYZ of "
                "the GEOM having minimum world Z in each frame."
            ),
            "mappings": cfg.get("mappings", []),
            "mapping_offsets_wxyz_by_link": mapping_offsets,
            "world_alignment_wxyz": world_alignment,
            "body_parent_index_note": "Indices refer to link_names; -1 means world.",
            "mjcf": cfg["robot"]["mjcf"],
            "rendering": {
                "preferred": "mujoco_wasm",
                "plot_pose_available": True,
            },
        },
        {
            "source_frame": local_frames,
            "source_frame_nearest": source_frames,
            "source_frame_float": source_frame_float,
            "time_s": time_s,
            "root_pos": root_pos,
            "root_rot": root_rot,
            "dof_pos": dof_pos,
            "link_pos": link_pos,
            "link_quat": link_quat,
            "geom_pos": geom_pos,
            "foot_support_point_pos": geom_pos[:, [0, 1, 2, 3, 5, 6, 7, 8], :],
            "body_parent_index": np.asarray([
                int(model.body_parentid[bid] - 1) if int(model.body_parentid[bid]) > 0 else -1
                for bid in body_ids
            ], dtype=np.int32),
        },
    )


def _read_csv_header_and_rows(
    csv_path: Path,
    header_row_1based: int,
):
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    hi = header_row_1based - 1
    if hi < 0 or hi >= len(rows):
        raise ValueError(f"Bad header_row_1based={header_row_1based}")
    header = [x.strip() for x in rows[hi]]
    data_rows = rows[hi + 1:]
    return header, data_rows


def generate_meva_viewer_bin(
    repo_root: Path,
    capsule_id: str,
    config: dict[str, Any],
    user_id: str = "local_user",
) -> Path:
    if not is_valid_capsule_id(capsule_id) or user_id != "local_user":
        raise ValueError("Invalid Capsule identity")
    from server.retarget_config_store import workspace_root
    capsule = workspace_root() / "users" / user_id / "capsules" / capsule_id
    metadata_path = capsule / "metadata.json"
    source = dict(config["source"])
    if source.get('capsule_grid'):
        from server.capsule_data import effective_meva
        effective_cap, authoritative = effective_meva(capsule)
        if not authoritative.get('capsule_grid'):raise ValueError('Capsule synchronization is unavailable')
        csv_path = (effective_cap/authoritative['file']).resolve()
        source.update(authoritative)
    elif metadata_path.is_file():
        from server.capsule_data import owner
        source_cap = owner(capsule)
        authoritative = json.loads(metadata_path.read_text(encoding="utf-8")).get("meva_source") or {}
        if authoritative.get("file"):
            csv_path = (source_cap / authoritative["file"].replace("\\", "/")).resolve()
            csv_path.relative_to(source_cap)
            source.update(authoritative)
        else:
            csv_path = (repo_root / source.get("original_file", source["file"])).resolve()
    else:
        csv_path = (repo_root / source.get("original_file", source["file"])).resolve()
    config = {**config, "source": source}
    out_path = capsule / "retarget" / f"{csv_path.stem}.bin"
    fingerprint = {
        "csv_sha256": hashlib.sha256(csv_path.read_bytes()).hexdigest(),
        "sampling_rate_hz": float(source.get("sampling_rate_hz", 100)),
        "header_row_1based": int(source.get("header_row_1based", 1)),
    }
    if _is_current(out_path, "meva"):
        cached = _read_header(out_path) or {}
        if cached.get("capsule_id") == capsule_id and cached.get("source_fingerprint") == fingerprint:
            return out_path
    header, rows = _read_csv_header_and_rows(
        csv_path,
        int(config["source"].get("header_row_1based", 1)),
    )
    col = {name: i for i, name in enumerate(header)}

    # MEVA segment origin positions use <Segment>_g_x/y/z.
    # Joint/landmark coordinates use <Name>_x/y/z, so do not use that suffix
    # for segment discovery.
    discovered = []
    for name in header:
        if name.endswith("_g_x"):
            base = name[:-4]
            if (
                f"{base}_g_y" in col and f"{base}_g_z" in col
                and f"{base}_q_gs_w" in col
                and f"{base}_q_gs_x" in col
                and f"{base}_q_gs_y" in col
                and f"{base}_q_gs_z" in col
            ):
                discovered.append(base)
    segments = [s for s in MEVA_SEGMENTS if s in discovered]
    segments += [s for s in discovered if s not in segments]
    if not segments:
        raise ValueError(
            "No MEVA segment position/quaternion columns were discovered."
        )

    joints = [
        j for j in MEVA_JOINTS
        if all(f"{j}_g_{axis}" in col for axis in "xyz")
    ]

    n = len(rows)
    pos = np.empty((n, len(segments), 3), dtype=np.float32)
    quat = np.empty((n, len(segments), 4), dtype=np.float32)
    joint_pos = np.empty((n, len(joints), 3), dtype=np.float32)
    gcp = np.empty((n, len(MEVA_GCP_COLUMN_INDICES)), dtype=np.float32)
    max_gcp_index = max(MEVA_GCP_COLUMN_INDICES.values())
    for fi, row in enumerate(rows):
        if len(row) <= max_gcp_index:
            raise ValueError(f"MEVA frame {fi} is shorter than required schema")
        for si, seg in enumerate(segments):
            pos[fi, si] = [
                float(row[col[f"{seg}_g_x"]]),
                float(row[col[f"{seg}_g_y"]]),
                float(row[col[f"{seg}_g_z"]]),
            ]
            quat[fi, si] = [
                float(row[col[f"{seg}_q_gs_w"]]),
                float(row[col[f"{seg}_q_gs_x"]]),
                float(row[col[f"{seg}_q_gs_y"]]),
                float(row[col[f"{seg}_q_gs_z"]]),
            ]
        for ji, joint in enumerate(joints):
            joint_pos[fi, ji] = [
                float(row[col[f"{joint}_g_x"]]),
                float(row[col[f"{joint}_g_y"]]),
                float(row[col[f"{joint}_g_z"]]),
            ]
        for gi, column_index in enumerate(MEVA_GCP_COLUMN_INDICES.values()):
            gcp[fi, gi] = float(row[column_index])

    _write_bin(
        out_path,
        {
            "kind": "meva",
            "capsule_id": capsule_id,
            "source_fingerprint": fingerprint,
            "fps": float(config["source"].get("sampling_rate_hz", 100)),
            "source_frame_start": 0,
            "source_frame_stop": n,
            "source_frame_step": 1,
            "frame_count": n,
            "segment_names": segments,
            "joint_names": joints,
            "quaternion_order": "wxyz",
            "gcp_names": list(MEVA_GCP_COLUMN_INDICES),
            "rendering": {
                "type": "joint_skeleton_plus_segment_pose",
                "plot_pose_available": True,
            },
        },
        {
            "source_frame": np.arange(n, dtype=np.int32),
            "segment_pos": pos,
            "segment_quat": quat,
            "joint_pos": joint_pos,
            "gcp": gcp,
        },
    )
    return out_path
