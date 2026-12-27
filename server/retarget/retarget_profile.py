"""Read-only legacy MEVA profile adapter (separation stage 1).

No production caller is switched to this adapter yet. It resolves references,
not approval: Offset content/fingerprint and compiled Body validation remain
the responsibility of the existing runtime and Offset loader.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from server.robot_registry import (
    RobotRegistryError,
    RobotVariant,
    _finite_vector3,
    _validate_retarget_assets,
    variant_retargeting_metadata,
)
from server.retarget.meva_canonical_geometry import CANONICAL_GEOMETRY_VERSION


class RetargetProfileError(ValueError):
    pass


@dataclass(frozen=True)
class ContactChannel:
    side: str
    point_name: str
    channel: str


@dataclass(frozen=True)
class OffsetAssetReference:
    policy: str
    path: Path | None
    sha256: str | None
    hash_algorithm: str | None


@dataclass(frozen=True)
class ResolvedRetargetProfile:
    profile_id: str
    source_geometry_version: str
    variant_id: str
    origin: str
    pelvis_body: str
    pelvis_local_position: tuple[float, float, float]
    contact_channels: tuple[ContactChannel, ...]
    offset_asset: OffsetAssetReference
    # Preserve the original JSON for existing fingerprint semantics. This is a
    # detached snapshot, not a reconstructed robot_semantics representation.
    legacy_retargeting: dict[str, Any]


def resolve_retarget_profile(
    record: RobotVariant, *, profile_id: str,
) -> ResolvedRetargetProfile:
    """Resolve the existing Manifest without editing files or computing offsets.

    Callers must explicitly select MEVA. No arbitrary source is inferred as
    MEVA. Stage 1 intentionally does not auto-discover profile.json or accept
    the proposed new Manifest schema; those need a separate migration contract.
    Missing Offset policy remains ``missing``, never identity/approved.
    """
    if profile_id != "meva":
        raise RetargetProfileError(f"Unsupported retarget profile: {profile_id!r}")
    if "robot_semantics" in record.variant or "retarget_profiles" in record.variant:
        raise RetargetProfileError("New profile declarations are not supported in stage 1")
    try:
        metadata = variant_retargeting_metadata(record)
        assets = _validate_retarget_assets(
            record.variant.get("retarget_assets"),
            robot_directory=record.robot_directory, identity=record.variant_id,
        )
        landmarks = metadata.get("landmarks")
        if landmarks is None:
            pelvis = {"body": record.variant.get("root_body"), "local_position": [0, 0, 0]}
        else:
            pelvis = landmarks.get("pelvis_reference") if isinstance(landmarks, dict) else None
        if not isinstance(pelvis, dict) or not isinstance(pelvis.get("body"), str) or not pelvis["body"]:
            raise RetargetProfileError("A pelvis reference Body or legacy root Body is required")
        position = _finite_vector3(
            pelvis.get("local_position", [0, 0, 0]), "pelvis_reference.local_position",
        )
        channels = []
        feet = metadata.get("foot_contacts")
        if feet is not None:
            if not isinstance(feet, dict):
                raise RetargetProfileError("foot_contacts must be an object")
            for side in ("left", "right"):
                foot = feet.get(side)
                points = foot.get("support_points") if isinstance(foot, dict) else None
                if not isinstance(points, list) or len(points) != 4:
                    raise RetargetProfileError(f"{side} foot requires four support points")
                names = set()
                for point in points:
                    name = point.get("name") if isinstance(point, dict) else None
                    if not isinstance(name, str) or not name.startswith(("CA", "FF")) or name in names:
                        raise RetargetProfileError(f"Invalid legacy {side} CA/FF support point: {name!r}")
                    names.add(name)
                    # Match ground_contact_targets: startswith('CA'), not a
                    # stricter underscore convention; preserve original order.
                    channel = "ca" if name.startswith("CA") else "ff"
                    channels.append(ContactChannel(side, name, f"{side}_{channel}"))
        spec = assets.get("meva_offsets") or {}
        policy = spec.get("policy", "missing")
        asset = OffsetAssetReference(
            policy=policy,
            path=record.approved_meva_offset_path if policy == "approved" else None,
            sha256=spec.get("sha256") if policy == "approved" else None,
            hash_algorithm=spec.get("hash_algorithm") if policy == "approved" else None,
        )
    except RobotRegistryError as exc:
        raise RetargetProfileError(str(exc)) from exc
    return ResolvedRetargetProfile(
        profile_id="meva", source_geometry_version=CANONICAL_GEOMETRY_VERSION,
        variant_id=record.variant_id, origin="legacy_manifest",
        pelvis_body=pelvis["body"], pelvis_local_position=tuple(position),
        contact_channels=tuple(channels), offset_asset=asset,
        legacy_retargeting=deepcopy(metadata),
    )
