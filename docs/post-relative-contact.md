# Post Relative Contact Specification

## Purpose

Post is a third IK stage executed after a completed Main result.

```text
Primary -> Main -> Post -> Translate
```

Post uses the same Common IK preparation/solver path as Main. The difference is target generation: Post starts from the completed Main motion, adds position targets generated from `post.json`, and writes an independent Post Config/result snapshot.

The first target generator is `relative_contact` / `clap`.

## UI contract

The Post page MUST remain visually and functionally close to the Main page. It exposes the same IK Config controls plus Post-specific position-target weight controls.

The summary selectors are:

```text
Capsule | Source | Target Robot | Primary Data ID | Main Result ID | Post Result ID
```

`Post Result ID` MUST contain `New` when a new Post result is to be generated. Existing results are named from the selected Main ID:

```text
<main_id>-P01
<main_id>-P02
...
```

For the current test implementation there is no Post JSON selector. The target-generator specification is the fixed file:

```text
<Main result directory>/post.json
```

A future UI may add a JSON selector/button, but the target-generation semantics in this document MUST remain unchanged unless this specification is versioned.

## Directory and artifact contract

Given Main Result ID:

```text
2609230001-01
```

its directory contains the test input:

```text
2609230001-01/
  2609230001-01_main.npz
  2609230001-01_main_target.npz
  2609230001-01_main_config.json
  post.json
```

Post results are stored below:

```text
2609230001-01/
  post_config.json                 # saved default Post Config, optional
  2609230001-01-P01/
    2609230001-01-P01_config.json
    2609230001-01-P01_spec.json
    2609230001-01-P01_target.npz
    2609230001-01-P01.npz
    2609230001-01-P01.pkl
    2609230001-01-P01_targets.csv  # only when debug_csv=true
```

Post IDs are direct children of the Main result directory. The old `post/`
container is not searched or migrated; existing files there remain untouched.

`post.json` is generator input. It MUST NOT contain IK weights. IK weights belong to the Post Config snapshot.

## JSON schema v1.1

```json
{
  "schema_version": "1.1",
  "generator": "clap",
  "frame_space": "source",
  "start_frame": 100,
  "end_frame": 800,
  "first_ratio": 0.5,
  "first": {
    "type": "link",
    "name": "left_wrist_yaw_link",
    "local_xyz_m": [0.10, 0.0, 0.0]
  },
  "second": {
    "type": "link",
    "name": "right_wrist_yaw_link",
    "local_xyz_m": [0.08, 0.01, 0.0]
  },
  "events": [
    {"frame": 200},
    {"frame": 500},
    {"frame": 600}
  ],
  "debug_csv": true
}
```

`generator` accepts `clap` and `relative_contact`; both use the same v1.1 algorithm.

`first_ratio` is the default ratio for every event. An individual event MAY override it:

```json
{"frame": 500, "first_ratio": 0.8}
```

## Frame numbering

`frame_space=source` is the standard for GPT-generated specifications.

- `source`: `start_frame`, `end_frame`, and each event `frame` refer to the original MEVA/source frame timeline. Post resolves each value to the nearest sampled Main output frame.
- `output`: values directly refer to sampled Main output frame indices.

Events MUST resolve strictly inside start/end. Two events MUST NOT resolve to the same sampled output frame.

The correction MUST be exactly zero at start and end, and outside that interval.

## Contact points and local coordinate systems

`first` and `second` each define one contact point independently. Each point is transformed from its own existing Robot local coordinate system to World coordinates using the completed Main motion.

### Link point

```json
{
  "type": "link",
  "name": "left_wrist_yaw_link",
  "local_xyz_m": [0.10, 0.0, 0.0]
}
```

`local_xyz_m` is expressed in that Link/Body's own local XYZ coordinate system.

- `[0,0,0]` means the Link origin.
- A nonzero value means an arbitrary point rigidly fixed to that Link.
- Common IK receives the equivalent parent-Body local point.

### GEOM point

```json
{
  "type": "geom",
  "name": "some_named_geom",
  "local_xyz_m": [0.0, 0.0, 0.01]
}
```

`local_xyz_m` is expressed in that GEOM's own local XYZ coordinate system.

- `[0,0,0]` means the GEOM origin.
- A nonzero value is transformed by the GEOM's local pose into its parent Body coordinate system before it is passed to Common IK.

The first and second points do not share a local coordinate system. They are converted independently to World XYZ before the contact position is calculated.

Post MUST NOT invent another clap-specific coordinate frame.

## Contact World position and `first_ratio`

At an event, let:

```text
P1 = uncorrected Main World XYZ of the first contact point
P2 = uncorrected Main World XYZ of the second contact point
r  = first_ratio
```

The contact World position is:

```text
C = r * P1 + (1 - r) * P2
```

`first_ratio` MUST be in `0..1`.

Its meaning is:

```text
first_ratio = 0.0  -> C = P2; second point stays at its original Main position
first_ratio = 0.5  -> C = (P1 + P2) / 2; both points move equally
first_ratio = 1.0  -> C = P1; first point stays at its original Main position
```

Intermediate values proportionally distribute the correction. For example, `first_ratio=0.8` means the contact point is 80% toward the original first point, so the first point moves 20% of the original gap and the second point moves 80%.

The event corrections are:

```text
first_event_correction  = C - P1
second_event_correction = C - P2
```

At every event, the two generated target points therefore coincide at `C`.

## Correction trajectory

Only event frames define the exact corrected contact coordinates.

Post builds one piecewise-linear correction trajectory through:

```text
(start, zero)
(event 1, event correction 1)
(event 2, event correction 2)
...
(end, zero)
```

It MUST interpolate correction vectors, not absolute target coordinates.

For every output frame:

```text
Post target XYZ = Main original XYZ + interpolated correction XYZ
```

X/Y/Z MUST use the same interpolation fraction. This preserves the original Main wind-up/separation trajectory while progressively distributing the event correction.

For an interval from a zero-correction start frame to one contact event, a frame halfway in time receives 50% of the event XYZ correction. Between two events, the correction vector is proportionally interpolated between the two event corrections.

## Post Config and XYZ weight

`post.json` defines target geometry only. IK weights are stored in the Post Config.

Current Post-specific Config field:

```json
"post": {
  "position_weight_xyz": [100.0, 100.0, 100.0]
}
```

The default is `100` on each axis. At execution, this semantic weight is resolved into the generated `(body, point)` rows consumed by Common IK. The point-specific runtime rows are not the canonical saved setting.

Main Foot target weights remain controlled by:

```text
main.ground_contact_height_correction.sole_position_weights
```

## Common IK

### Special coordinate calculations

See [Special Coordinate Processing](special-coordinate-processing.md) for naming,
input/output conventions, and the distinction between the Post stage and
postprocessing. Main applies Global Contact Anchoring after IK when enabled;
Post currently does not. Ground Contact target generation alone does not
guarantee World XY anchoring of the final Post motion. Applying Main's anchoring
again in Post is under design review because it can change the already placed
Main trajectory and the absolute hand targets; no Post anchoring is enabled.

Ground Contact and relative contact (clapping) are **special coordinate
calculations**: preprocessing generates World XYZ targets; Config defines
their weights; Common IK consumes the canonical position table without
knowing how a target was calculated. An initial pose is not a position target.

Post uses each completed Main pose as `initial_qpos` and as the source trajectory.
Ground Contact selects the CA/FF sensor channel at the lowest sole point in that
pose, then applies the Post Config's `main.gcp_smoothing_ms`, `gcp_min_offset`,
`gcp_max_offset`, and `gcp_power_number`. This uses the same coordinate calculation
as Main. A common Z translation is applied to all four points of each foot;
X/Y are unchanged. `main.ground_contact_height_correction.sole_position_weights`
independently controls IK influence (default X/Y = 0, Z = 1 on all eight points).
This is a soft position objective, not a hard equality constraint.

The former Post behavior of using uncorrected Main FK sole positions as targets
is retired. New Main artifacts preserve both CA/FF channels for subsequent
processors. For existing Main artifacts, Post reads the matching Primary target
without rewriting it and validates its timeline. Missing raw channels cause an
explicit error; corrected Main GCP is not silently substituted.

Primary's root-height correction and Main's scale conversion are not repeated
in Post. Ground Contact's GCP calculation does not apply the legacy height
threshold fields or global XY anchoring; these are not part of the shared
position-target calculation. No IK weight is added to `post.json`.

Post input accepts legacy Main target schema `1.2` as well as current schema
`2.0`. Legacy input is validated before generation, including its sampling and
Robot Foot/Pelvis metadata. Post reconstructs `initial_qpos` and canonical
position targets from the completed Main motion and writes schema `2.0`;
the source Main files are never migrated or overwritten. Common IK still
requires the complete current target representation.

Post snapshots the completed Main motion into a Main-compatible target artifact:

- `initial_qpos` = completed Main qpos;
- Mapping orientation targets = completed Main FK orientations;
- Pelvis position/orientation = completed Main values;
- Pelvis-Foot directions = completed Main values;
- Foot support target XYZ = Ground Contact special coordinate calculation applied
  to completed Main Foot positions using the Post Config;
- Post contact points are appended to canonical `position_target_*` arrays.

The generator is responsible only for target creation. Common IK does not know that the targets represent a clap or contact event.
