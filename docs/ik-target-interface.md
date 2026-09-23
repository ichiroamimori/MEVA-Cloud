# IK Target Interface Specification

## Purpose

This document fixes the compatibility boundary between target-generation modules and the IK runtime in MEVA Cloud.

The immediate implementation target is Main IK Foot support-point position control.  The same interface is intended to be extended to Hand and other body-point position targets later, without creating a separate IK solver for each feature.

## Architecture

Primary and Main remain separate processing stages because their **target-generation preprocessing is different**.  Main may require Primary results, GCP processing, Pelvis-Foot fitting, scale conversion, and Robot FK before its final targets are known.

The IK calculation itself MUST use the common solver path.

For Main, the solver-facing boundary is:

```text
Main preprocessing / target generators
        |
        v
main_target.npz  +  existing Retargeting Config from the UI
        |
        v
Main IK preparation
        |
        v
Common Mink IK solver
```

`main_target.npz` MUST contain all per-frame numeric values required to build the Main IK tasks, including `initial_qpos`.  Main IK preparation MUST NOT reopen Primary motion merely to reconstruct solver targets or initial qpos.

Robot MJCF, Manifest, Offset assets, and other fixed Robot metadata are resolved through the existing Config/Robot registry.  They are not duplicated as per-frame target data.

## Canonical position-target representation

A position target means: **move one point fixed in a Robot body frame to a specified World XYZ coordinate**.

Each target point is identified by the tuple:

```text
(body, point)
```

The canonical NPZ fields are:

| Field | Shape | Meaning |
|---|---:|---|
| `position_target_body` | `(P,)` | MuJoCo Body/Link name for each target point |
| `position_target_point` | `(P,)` | semantic point name within that Body |
| `position_target_local_position` | `(P, 3)` | point position in Body-local coordinates |
| `position_target_xyz` | `(N, P, 3)` | per-frame World XYZ target |

`N` is frame count and `P` is position-target count.

`(body, point)` pairs MUST be unique within one target artifact.

The NPZ snapshots `position_target_local_position` deliberately.  At IK preparation time, targets derived from fixed Robot metadata MUST be checked against the active Manifest/model so a changed Robot definition cannot silently reinterpret an old target artifact.

## `point=origin`

`origin` is a reserved point name.

- `point=origin` MUST mean the origin of the specified Body/Link.
- `point=origin` MUST have `local_position = [0, 0, 0]`.
- An empty `point` value MUST NOT be used as an alias for Body origin.

Example:

```text
body=left_hand, point=origin
```

means the World XYZ position of the `left_hand` Body origin.

Other names such as `CA_ypos`, `FF_yneg`, or future Hand point names represent Body-local points defined by Robot metadata or a target generator.

## World coordinates and local coordinates

`position_target_xyz` is always World XYZ in metres.

`position_target_local_position` is always Body-local XYZ in metres.

At runtime the current World position is calculated as:

```text
body_world_position + body_world_rotation * local_position
```

The same generic body-point position task MUST be usable for:

- a Body/Link origin (`point=origin`), and
- a non-origin point fixed to that Body (Foot support point, future Hand point, etc.).

A separate solver implementation MUST NOT be introduced merely because the point is a Foot point, Hand point, or Body origin.

## XYZ weights

The target NPZ stores target coordinates, not user IK weights.

The existing Retargeting Config written by the current UI remains authoritative for IK weights.

For a position task, X, Y, and Z weights are independent.  A zero weight disables that axis in the objective.

For the current Foot implementation, the existing UI field is used unchanged:

```text
main.ground_contact_height_correction.sole_position_weights
```

Each Foot has four rows and each row has independent `x`, `y`, and `z` values.

The default configuration with X=0, Y=0 and Z>0 MUST preserve the previous Z-only Main behavior.  Enabling X and/or Y activates those axes without changing the NPZ format.

Per-frame weights are **not** part of this interface version.  If they are introduced later, their semantics must be specified here before implementation.

## Current Main Foot target generation

The current Phase-1 consumer of the generic position-target interface is the eight Foot support points: four left and four right.

The authoritative fixed point definitions are the Robot Manifest entries under:

```text
retargeting.foot_contacts.left/right
```

For each side, the Manifest provides:

- `body`
- four named `support_points`
- each support point's Body-local `local_position`

G1 and K1 therefore use the same IK task implementation even though their Body names and local coordinates differ.

The current `main_target.npz` writes the Foot points in this order:

1. left Foot support points, in Manifest order
2. right Foot support points, in Manifest order

Main IK MUST validate this order and the Body-local positions against the active Robot definition before solving.

### Foot target XYZ generation

For each frame, Main target generation starts from the Primary FK World XYZ of the four support points for each Foot.

The existing GCP/scale logic determines the target Z translation.  The same Z delta is applied to all four points of one Foot, preserving the four-point shape.

X and Y initially remain the Primary FK World X/Y values.  Therefore activating the existing X/Y UI weights constrains the Foot support point X/Y coordinates to those generated targets.

## Compatibility fields in Main target schema v2

Main target schema `2.0` introduces the canonical body-point XYZ fields and `initial_qpos`.

The following older Foot fields are retained temporarily as compatibility aliases for existing diagnostics/Viewer code:

```text
left_geom_target_z
right_geom_target_z
left_geom_names
right_geom_names
```

Their Z values MUST agree with the corresponding Z slice of the canonical `position_target_xyz` data.

New solver code MUST use the canonical position-target fields rather than create another Foot-specific position task.

These compatibility fields may be removed only in a separately versioned compatibility change after all consumers have migrated.

## CSV policy

CSV is optional human-readable/debug output.  Production processing MUST NOT require writing a CSV and reading it back before IK.

Production flow is:

```text
target generator -> in-memory arrays -> target assembler -> NPZ -> IK
```

A generator may additionally export CSV for inspection.

Different generator modules may use their own debug CSV schema when that makes the data easier to understand.  When exporting the **canonical generic position-target stream**, the agreed long-form format is:

```csv
frame,body,point,x,y,z
0,left_ankle_roll_link,CA_ypos,0.102,0.081,0.000
0,left_ankle_roll_link,CA_yneg,0.102,0.031,0.002
1,left_ankle_roll_link,CA_ypos,0.103,0.081,0.000
```

One target point occupies one row per frame.

The canonical position-target CSV MUST use explicit `origin`; an empty `point` field MUST NOT mean origin.

## Future target generators

Foot, Hand, and other coordinate generators SHOULD remain independent modules.  They may generate different intermediate/debug data, but they should hand position targets to the NPZ assembler using the common body-point representation.

Conceptually:

```text
Foot target generator ----\
Hand target generator -----+--> target assembler --> target.npz
Other generator -----------/
```

The current Phase-1 Main consumer accepts the eight manifest-defined Foot support points.  Adding Hand targets requires extending the Config-to-weight resolution for additional `(body, point)` targets; it MUST NOT be implemented by inventing a Hand-specific IK solver.

## Compatibility rules

The following are interface rules, not implementation suggestions:

- Common position targets MUST use `body + point + local_position + world XYZ` semantics.
- `point=origin` MUST mean Body origin and MUST use local `[0, 0, 0]`.
- Empty `point` MUST NOT mean Body origin.
- Fixed Robot point definitions MUST come from Manifest/model metadata, not hard-coded G1/K1 coordinates in Common IK.
- Production IK MUST consume NPZ directly; debug CSV MUST NOT become a required runtime hop.
- The existing UI Config remains authoritative for IK weights.
- X/Y/Z position weights MUST remain independently selectable.
- Main preprocessing MAY depend on Primary/GCP/fitting; Main IK preparation MUST consume the completed target artifact instead of recomputing those targets.
- Existing target/config field meanings MUST NOT be renamed or reinterpreted without updating this document and defining compatibility behavior first.
- G1 and K1 regression checks are required when this contract or its consumers change.
