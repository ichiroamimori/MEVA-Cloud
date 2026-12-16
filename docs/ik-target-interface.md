# IK Target Interface Specification

## Purpose

This document fixes the compatibility boundary between target-generation modules and the IK runtime in MEVA Cloud.

The interface is used by Main IK Foot support-point position control and by Post body-point corrections such as clap targets.  Hand and other position targets MUST use the same Common IK body-point task rather than creating a feature-specific solver.

## Architecture

Terminology and the boundaries of special coordinate preprocessing and
postprocessing are defined in
[Special Coordinate Processing](special-coordinate-processing.md).
The `Post` stage is not synonymous with postprocessing. This document defines
the input boundary of Common IK; it does not describe the whole final-output pipeline.

Primary and Main remain separate processing stages because their **target-generation preprocessing is different**.  Main may require Primary results, GCP processing, Pelvis-Foot fitting, scale conversion, and Robot FK before its final targets are known.

The IK calculation itself MUST use the common solver path.

For Main and Post, the solver-facing boundary is:

```text
stage preprocessing / target generators
        |
        v
target.npz  +  Retargeting Config snapshot
        |
        v
Common IK preparation
        |
        v
Common Mink IK solver
```

Ground Contact and relative contact (clapping) are categorized as **special
coordinate calculations**. They generate World XYZ position targets before IK;
Config supplies the corresponding weights independently. Common IK has no
Ground Contact or clap-specific target-generation logic. In Post, Main motion
provides the initial pose and source trajectory, not an implicit position
constraint. Post Ground Contact uses the same calculation as Main, with raw
CA/FF channels and Post GCP settings. See `docs/post-relative-contact.md`.

Each solver-facing target NPZ MUST contain all per-frame numeric values required to build its IK tasks, including `initial_qpos`.  Main IK preparation MUST NOT reopen Primary motion merely to reconstruct solver targets or initial qpos.  Post builds a new target snapshot from the completed Main result before invoking the same Common IK preparation.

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

The Main consumer uses the eight manifest-defined Foot support points.  Post may append Link origins or named GEOM origins as additional `(body, point)` targets through generic Config weight rows.  Hand/contact behavior MUST NOT be implemented by inventing a Hand- or Clap-specific IK solver.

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

## Generic Config weights and Post

Common IK may consume position targets beyond the eight Foot support points.  The existing Main Foot UI weights remain authoritative for those eight manifest-defined Foot keys.

Common IK internally accepts point-resolved Config rows such as:

```json
"position_target_weights": [
  {"body":"left_wrist_yaw_link", "point":"origin", "x":1.0, "y":1.0, "z":1.0}
]
```

These rows are a solver-facing runtime representation.  A target generator may expose a more semantic stage Config and resolve it to body/point rows only when the concrete target points are known.

The current Post relative-contact UI owns:

```json
"post": {
  "position_weight_xyz": [100.0, 100.0, 100.0]
}
```

The default is `100` on each axis. At Post execution this is resolved for the `first`/`second` contact points selected by `post.json`. `post.json` MUST NOT carry IK weights.

Every canonical `(body, point)` in a target NPZ MUST resolve to exactly one XYZ weight source.  A target with no weight definition is an error rather than an implicit zero-weight target.

Post relative-contact generation is specified separately in `docs/post-relative-contact.md`.  It appends ordinary canonical body-point targets and MUST use the same `BodyPointPositionTask` as Foot targets.  Clap-specific behavior belongs in the Post target generator, not in Common IK.


### Synchronized Capsule source boundary (2026-10-31)

New Primary runs in a synchronized Capsule use its trimmed/resampled MEVA CSV
(via BIN) as the authoritative source. `source_frame_float` therefore indexes
that Config's source grid, not necessarily the original 100Hz recording.
Config `source.capsule_grid=true` distinguishes this case. Main/Post inherit
the Primary snapshot and continue through the same target/Common IK boundary.
Historical runs keep their saved source frame meaning; Sync Viewer maps new
grid-based frames to original MEVA coordinates for comparison with those runs.
This changes the API input adapter, not target schema or solver execution.

### Primary initial heading (2026-11-01)

Implemented in `primary_prepare.py`: before the first Primary IK frame, rotate
the floating root about World Z so that its yaw matches the first mapped root
orientation target (including approved offsets and World alignment). Preserve
the configured initial root position, roll/pitch, and all joint angles.
Subsequent frames retain the solver's previous-frame warm start. This is initial
pose preparation, not a new IK constraint or postprocessing; Main/Post and the
convergence criterion are unchanged. Existing results are not rewritten.


### Error reference normalization (implemented 2026-11-04)

The Primary/Main/Post UI labels the row **Equivalent Error Values**, with
**Distance (mm)** and **Angle (deg)** controls aligned to the right.

Config `error_reference.distance_mm` / `angle_deg` are finite positive reference
errors. Defaults, including missing fields in historical Configs: 10 mm / 1 deg.
Each stage edits/saves its own values above Ground Contact Setting. Distance
residuals and Jacobian rows are multiplied by 1000/distance_mm; rotation residuals
by (180/pi)/angle_deg. Axis/relative-direction chord errors use the agreed
small-angle degree equivalent, not nonlinear arcsin conversion. Full FrameTask
translation/rotation rows are scaled separately. Posture, analytic-joint targets,
joint-limit avoidance, temporal regularization and acceleration boundary-angle
tasks use angular scaling; free-joint translation rows use distance scaling.
Collision penalties remain metre-valued, including nonlinear penetration terms,
and use distance scaling. Dynamic costs and gains are preserved. Common IK wraps
all soft tasks before QP assembly, including tasks activated during iterations.
Hard XML/velocity constraints, target generation, diagnostics units, and gain
settings are unchanged. Primary/Main target provenance is unchanged.

Existing Config files/results are not rewritten. Newly calculated results use
normalization even for old Configs; previous numerical weights can produce new
tradeoffs. Primary checkpoint revision changes to reject old partial solutions.
This release does not change weight-squared semantics or the scalar LM settings.
