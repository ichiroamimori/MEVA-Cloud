# Service model foundation

## Local startup

To run both copies together, `start_meva_cloud.bat` selects ports by folder name.
`MEVA_Cloud_Dev` uses HTTP 8001, worker setting 8011 and its own `.venv`.
Other folders use HTTP 8000 and worker setting 8010 with their own `.venv`.
Each copy keeps its own workspace. The launcher uses local Python for IK.

This document records the compatibility boundary introduced before authentication,
billing, and role-based authorization are implemented.

## Development context

- User: `Xenoma_Admin_01` (`Zenosuke Miyamoto`, role `system_admin`)
- Workspace: `meva_development` (`MEVA Cloud Development`, plan `null`)
- Existing runtime data remains at `workspace/users/local_user`. `local_user` is a
  storage compatibility alias and is not the logical login ID.

Roles are `admin`, `user`, `worker`, `supervisor`, and `system_admin`. Plans are
`free`, `trial`, `standard`, and `enterprise`. They are data attributes only in
this phase; they do not authorize or limit any operation.

## Retargeting Config and Job

A reusable Retargeting Config records how to retarget. Its metadata is:

- `config_id`, `display_name`, `scope`, `owner_id`, `target_robot`
- `version`, `created_by`, `source_config_id`
- `created_at`, `updated_at`, `status`

Canonical scopes are `xenoma_standard`, `personal`, and `workspace`. Existing
`xenoma` and `user` values remain accepted as read aliases. Existing Config JSON
without metadata is normalized in memory and remains readable.

Capsule identity and the selected inclusive frame range belong to the Run snapshot
under `retarget_job`; they are removed when a reusable Config is saved. Publishing
a Personal Config creates a new Workspace `config_id` and records the Personal ID
in `source_config_id`. Archiving a Workspace Config sets `status` to `archived`;
the file remains available through APIs that explicitly include archived records.

Personal Configs use the same non-destructive Archive behavior and disappear from
the normal active selector. Replacing a Xenoma Standard is limited to Supervisor
and System Admin roles. Replacement creates a new `config_id`, links it to the old
generation through `source_config_id`, and retains the old generation as archived.
`standard_key` identifies the stable Robot/Stage Standard slot across generations.
Existing Run snapshots continue to retain the settings used at execution time.

## Capsule and MEVA BIN

Capsule IDs remain ten decimal digits. IDs beginning with `000000` are reserved
for Public Capsules; all other valid IDs are Private.

The current MEVA container is `MEVAVW02`, format version 7. It includes:

- `capsule_id` in the JSON header
- source frame, segment position/quaternion, joint position, and GCP blocks

Capsule BVH data is not part of the container or the Compute contract. Mapping
offsets use the versioned canonical MEVA geometry and Robot manifest metadata.

Readers still accept `MEVAVW01` and older `MEVAVW02` files for display and
inspection. Primary Compute requires the current format, so an older cached
MEVA BIN is regenerated from the authoritative Capsule source before a new Run.
Local and Remote Primary both consume this same BIN. Remote packaging rejects a
raw CSV source, and the Worker reads the authoritative Capsule ID from the BIN.


## Development Capsule layout migration (2026-10-28)

Implemented for 2607010001 and 2610230001 only: sources/meva_<CSV stem>/
retains original files; NEON native files and extracted gaze/IMU CSV share
sources/neon_<recording name>/. Multiple video_<identifier> directories are
allowed; identifiers must be unique within the Capsule, not inferred globally
from video filenames. At migration time no source.json was added; the 2026-10-29 decision below supersedes that choice. No extraction.json or alignment.json is added.

capsule/ contains distribution files and capsule.json. At migration time, the MEVA CSV was a
byte-identical copy of the original, NOT a UTC-converted or resampled stream.
At migration time, 2610230001 was synchronization_pending. The implementation
and generated outputs described below supersede this historical status. The 100 Hz intermediate and Excel/window diagnostics remain
in the NEON project; the original project is not modified.

MEVA input BIN is retarget/<CSV stem>.bin, generated from metadata.meva_source.
Reuse checks CSV SHA256, source frequency, header row, Capsule ID and BIN schema.
Existing Run numerical results are retained; JSON paths are relocated. Per-robot
working configs are primary_config.json and main_config.json. Per-Run snapshots
remain in their existing layout. Primary preprocessing -> Common IK and Main
preprocessing -> Common IK -> optional global anchoring are unchanged.

Personal presets now live in users/<storage user>/retarget_configs/meva/<maker>/<variant>.
Existing preset IDs are retained. Retired user offset caches are removed;
approved Robot offsets remain unchanged. Workspace and Xenoma preset paths are
unchanged. User default preset selection, Firebase accounts, generic NEON upload,
UTC synchronization, resampling, and final distribution naming remain planned.
Legacy uploads still use the old upload layout; this migration does not claim a
general new-format importer. local_user remains the storage alias.

Robot setup offset caches now use workspace/runtime/retarget_offsets so setup does not recreate retired user offsets. Approved Robot assets are unchanged. Verification: 36 regression tests passed; original hashes and existing Run arrays/files preserved; G1/K1 context and MEVA Viewer HTTP endpoints passed for both Capsules. Full IK recomputation and synchronized NEON playback are not part of this migration.


## NEON conversion and source notes (2026-10-29)

Implemented: each Capsule has ONE `sources/source.json`, shared by all its
source directories. No per-device/per-source-directory source.json is created.
Schema version 1 uses a `sources` object keyed by source directory name, each
value containing `type` (MEVA, NEON, VIDEO) and editable UTF-8 `note`.
Initial notes for the two development Capsules are MEVAです / NEONです / VIDEOです.
Edit only the note value to change a note; preserve directory keys and types.
Capsule NOTE is separate. Existing metadata and original files are preserved.

`server/neon/converter.py` exposes `export_neon(recording_dir, output_dir)`
and a CLI: `.venv/Scripts/python.exe -m server.neon.converter INPUT -o OUTPUT`.
It reuses the tested wrapper from the NEON project, with no HTTP dependency.
Dependency: official PyPI `pupil-labs-neon-recording==2.1.6`, upstream
https://github.com/pupil-labs/pl-neon-recording . No vendored upstream source.
It exports gaze.csv (UTC integer ns, x/y pixels) and imu.csv (UTC integer ns,
gyro deg/s, acceleration g) without synchronization or resampling.
Existing CSVs are refused, including when output is the native input directory.
Both CSVs are staged before publication; callers must expose success only after
the function returns. Publication is not a two-file atomic transaction.
The recording is closed in finally; upstream resource warnings remain a known
limitation to investigate before long-running production conversion workers.

The upload and synchronization implementation below supersedes the planned
status of these features recorded earlier.


## Synchronized demo implementation (2026-10-29)

Scope: development environment only, port 8001. Stable MEVA Cloud and the NEON
project are unchanged. This is server-mode processing on a development PC;
it is not the future local-mode product.

### Implemented flow and boundaries

- ADD CAPSULE creates name/note and an empty sources/source.json. IDs use JST
  creation date YYMMDD plus four-digit sequence through the existing allocator.
- Add Data accepts files or a folder, with Source and its own note. Capsule
  name/note are read-only there. A single sources/source.json maps source-folder
  names to type/note. MEVA uses the CSV stem, NEON uses recording_id, VIDEO uses
  a unique identifier, so equal video filenames in separate uploads do not clash.
- Source transfers stage under runtime/source_uploads/<job>. File sizes and
  SHA256 are recorded; publication refuses existing source folders. Original
  binary, eye/scene videos and supplied extracted CSVs remain preserved.
- server/neon/converter.py generates gaze.csv and imu.csv after raw upload when
  both are absent. Supplying only one is rejected. Upload and conversion have
  separate entry points; conversion also accepts local paths without HTTP.
- server/multimodal/synchronization.py estimates lag from 100 Hz gyro magnitudes,
  reusing NEON window_imu_offsets.py's Pearson/window/subsample-peak method.
  Positive lag L maps MEVA frame i to NEON first-IMU UTC + (i-L)/100 seconds.
  241 is a measured result, never a constant applied to all recordings.
- resampling.py owns integer-nanosecond grids, gap-aware CubicSpline and SLERP.
  readers.py owns CSV formats; pipeline.py joins these steps using path inputs.
  video.py owns configured FFmpeg/FFprobe and PyAV decoding. jobs.py owns staging,
  progress and publication; API modules own HTTP. No solver refactoring is made.

### Time and display contract

The default range is the intersection of MEVA, NEON scene .time, gaze and IMU.
Before preparation the user can set range start/end and sampling rate (default
30 Hz). UTC is integer nanoseconds in CSV and decimal strings in JSON. Browser
playback uses relative seconds and frame index, never epoch float arithmetic.
Gaze x/y is in original scene pixels; IMU gyro is deg/s and acceleration is g.
MEVA and robot points retain the existing World XYZ/metre convention.

Missing short sensor intervals are interpolated; gaps greater than 50 ms are
invalid, never bridged or extrapolated. Invalid gaze is hidden; CSV validity
columns preserve the distinction. MEVA quaternion components use SLERP.
At each common timestamp, scene video chooses the nearest .time frame, allowing
repeat/drop. Output CFR MP4 has N/fps duration; last sample is (N-1)/fps. The
sub-frame end padding is not a speed change. Frame mappings record original
video frame/UTC/error and fractional MEVA frame for audit and robot display.

Outputs have unique sync_<job> prefixes directly in capsule/. capsule.json owns
timeline.sampling_rate_hz and asset mappings; the viewer reads that fixed rate.
Existing root metadata.json remains the Capsule record; no duplicate meta.json
is introduced. Original source BIN and existing Runs still use original MEVA
frames; synchronization maps those frames at display time. This compatibility
bridge deliberately does not replace metadata.meva_source with the new UTC CSV.

The new /sync-viewer/ has 2/4 panels, common play/pause/seek, paused left/right
single-frame steps, and a hollow white gaze circle. Retarget selection is robot
formal name then available Primary/Main/Post viewer result ID in this Capsule.
Rendering uses existing MEVA skeleton connectivity and robot FK positions, with
drag-to-rotate. It is a lightweight skeleton display, not a MuJoCo mesh renderer.
No per-panel timestamp footer or bottom operation guide is shown.

### External video and deferred work

MTS/M2TS and other accepted videos are converted to browser MP4 with audio and
source timing. External-camera synchronization is intentionally NOT implemented.
External video has individual controls and is labelled unsynchronized; common
timeline controls must not imply synchronization of that panel.

One MEVA recording and one NEON recording per Capsule are supported by this
demo; multiple external video sources are supported. Source cloning/references,
different-rate Capsule duplication, user account integration, configurable raw
retention, resumable transfers, distributed job workers, local mode and C++ are
future work. Different-rate regeneration in an existing synchronized Capsule is
rejected. Added sources mark outputs stale; same-rate regeneration is allowed,
retaining prior outputs. Failed upload/processing staging is retained for recovery.

### Verification

2610230001: estimated lag 241 samples at 100 Hz, median window correlation
0.978844. Default overlap 22.02604 s produces 661 frames at 30 Hz. Scene .time
and decoded MP4 relative PTS differ by at most 0.114 ms; mapping drives encoding
regardless. External MTS conversion retains audio and duration within 0.15 s.
Browser verification covers actual video/gaze/MEVA, pause/seek and one-frame step,
2/4 layouts and Add Data read-only Capsule fields. Numerical/path/upload tests
and existing Capsule/service/retarget API tests pass (23 tests).


## Agreed extension: automatic external synchronization and shared header (2026-10-30)

Supersedes the previous deferred external-camera status and job-prefixed naming.
Implemented: MediaPipe Full VIDEO mode, torso plus visible arm
motion correlated with corresponding MEVA gyro. No fixed -2.83 offset, no clock
drift. Insufficient/ambiguous body/arm agreement must fail visibly, not publish
an arbitrary offset. Pose/model/cache/diagnostics live under preprocessing/.
All sources retain their own full range as sync_all_ outputs there; capsule/
contains only selected common-range gaze, ego, MEVA and exo files plus capsule.json.
NEON ID is its source folder name without neon_, spaces normalized to underscores.
MEVA ID is CSV stem. exo numbering starts at zero and persists per source path.
Default overlap includes synchronized external videos. One rate per Capsule.
Original MEVA copies and retired job-named outputs are retained in migration
backup, never deleted. Repeated deterministic names require backups before replacement.
Internal display/frame maps/logs are not distribution data. capsule.json records
UTC grids, constant offsets, confidence and internal asset locations. Future
clones can refer to preprocessing by Capsule-relative owner metadata; clone UI
and shared-data deletion policy remain future work.

Four primary pages share a 58px header, blue My Capsules icon/color, Retargeting
brand/divider/context and username dropdown. Context baseline aligns with brand.
Existing Compute menu entries/behavior remain; menu content redesign is deferred.
Retarget stage execution stays Primary preprocessing -> Common IK; no IK,
Main/Post, solver targets, offsets or numerical retarget outputs are modified.


### Extension verification and operational details

Implemented and regenerated development take5: constant external offset -2.83s
(t_meva=t_external+offset), 627 common frames at 30fps / 20.9s. NEON IMU lag
remains independently estimated at 241/100s. Full individual ranges are kept
under preprocessing, not trimmed to the common intersection. A full video has
its own UTC origin in preprocessing.files; all filenames use source IDs.

Capsule distribution now contains only capsule.json, sync_<NEONID>_ego.mp4,
sync_<NEONID>_gaze.csv, sync_<MEVAID>.csv and sync_<video stem>_exoN.mp4.
The unmodified source CSV copies for both demonstration Capsules were removed
from distribution by moving them to .migration-backups/20261030-auto-sync.
metadata.meva_source now points to the byte-identical CSV in sources. Existing
Run IDs and retarget results remain available. Awa has no NEON and is still
MEVA-ready; no UTC alignment is invented for that Capsule.

External inference uses the managed local Full model (MEVA_POSE_MODEL_PATH can
override), with automatic official download only if absent. Source data is not
uploaded to MediaPipe. PTS are read during full-frame VIDEO inference; no clock
drift correction is applied. Torso and arm coverage/correlation thresholds plus
at least one temporally consistent arm guard automatic acceptance. Static,
invisible or ambiguous recordings fail explicitly and retain old published data.
50% torso/50% supported-arm group scoring is exploratory; agreement gating and
2D projection differences do not imply a general accuracy guarantee. Scores,
window estimates, visibility and original-frame maps stay in diagnostics.

Repeated processing retains prior metadata/files in runtime/multimodal/<job>.
Publication rolls back on failure. All synchronized videos share pause/play,
seek and paused arrow-step; secondary video drift beyond 1.5 frames is corrected.
Display/read rates come from capsule.json. The source folders and source.json
are not renamed by this extension. Per-user menu entries are deliberately unchanged.

Verification: 29 regression tests passed across external sync, publication
rollback, processing, Capsule library, service and retarget API contracts.
Actual output videos both contain 627 frames at 30fps; all distribution/internal
asset HTTP endpoints passed. Both Capsule/robot contexts and result catalogs
passed for G1 and K1. Browser verification covers new header, username dropdown,
4 panels, G1/K1 selection, common playback and single-frame seek. Measured header
height is 58px; paused NEON/external clocks differed by under one frame.
Header typography/layout is shared through app-header.css and behavior through
app-header.js; existing Retargeting menu handlers continue to own that page.


## User-menu localization (2026-10-31)

Scope is the existing username dropdown only. Compute labels, predefined role
labels and a language selector are translated; page bodies, header context names,
user/workspace names, data, account settings and backend behavior are unchanged.
The discussed new account/organization/plan/environment/help pages are not part
of this incremental change. Existing Compute radio DOM and Retargeting handlers
remain authoritative. This is not yet full header HTML componentization.

assets/languages/locales.json is an extensible language registry; add a code/native
name/dictionary file for a third language without adding language branches to
the renderer. en.json is the fallback; ja.json supplies Japanese. Dictionary
keys are stable identifiers. A missing key falls back to English. The menu has
its own lang attribute; document language is not changed while other content
remains untranslated. Only same-origin dictionary resources are loaded.

Initial choice: saved mevaCloud.language, browser languages (exact/primary code),
then English. The menu selector stores successful selections in localStorage
for all four pages. Account persistence is deferred until account settings exist.
Language-load errors retain the previous selection. If dictionaries cannot load
at startup the original menu remains usable. Explicitly unfamiliar/custom role
labels and proper names are left intact. Existing asynchronous service-context
role updates are translated by the menu-local observer, without changing API data.


## Capsule workspace navigation and output contract (2026-10-31)

### Implemented

One synchronous `app-components.js` owns the actual header markup and breadcrumb
renderer on My Capsules, Capsule, Synchronizing, Retargeting and Sync Viewer.
Retargeting retains its existing compute/menu handlers; menu-only en/ja i18n
retains the same DOM IDs and storage. The circular avatar derives initials from
the displayed name. A shared temporary PNG supplies the blue brand mark.
Right-side SVG navigation has hover/focus names, current-page indication and
disabled reasons. Capsule is the hub; there is no automatic Sync -> Retarget
transition. See Capsule Quick Retarget and Export below for the delivery flow.
Retargeting VIDEO EXPORT remains independent.

My Capsules removes duplicate headings, places New Folder beside Add Capsule,
and uses plain menu rows. Capsule top shows source-level notes from the single
sources/source.json registry and a compact timeline summary. Capsule ID is upper
right. The production page has no mock-state selector. Retargeting moves its
Capsule summary up, standardizes button/control presentation, renames its launcher
MuJoCo VIEWER and hides provenance text while preserving Publish/Archive actions.

Existing automatic synchronization controls moved from Viewer to Synchronizing.
No new IMU/MP/manual method selector or estimator was implemented. Upload still
registers/transforms sources only. Generated timelines are fixed; change rate or
range by duplicating. Existing jobs cannot overwrite a synchronized distribution
unless sources have explicitly changed. Failed unpublished jobs may be retried.

For synchronized Capsules, detailed-screen Primary runs consume the already-resampled,
trimmed MEVA distribution CSV through the existing BIN boundary. Server context
sets source fps and full frame range from capsule/capsule.json; request fps must
agree. The detailed-screen UI rate/range fields are read-only. Capsule quick
retarget accepts its own calculation FPS as documented below. Primary preprocessing ->
Common IK -> saving and Main/Post execution remain as documented; no solver,
contact, target weights or postprocessing calculations changed. Saved historical
runs and their original MEVA frame spaces remain readable without migration.
Sync Viewer converts new common-grid result frame indices back to original MEVA
coordinates for its existing renderer. Old results are not rewritten or
automatically declared compatible with a newly created timeline.

Reference-only duplication creates a new date+sequence Capsule ID and metadata;
it copies title/note proposals and source declarations, but no media, timeline,
retarget results or job state. source_reference resolves to the ultimate owner;
preprocessing_reference identifies reusable full outputs. Same-rate full outputs
are referenced; different-rate full outputs are generated for the new owner.
Converted external video and pose caches are shared through the source owner.
Shared processing resources are serialized. Reference paths are numeric Capsule
IDs confined to the same user's Capsule directory and cycles are rejected.

Deletion of a referenced owner is rejected. Deleting a clone removes only that
clone. Source uploads to either a clone or an owner with dependents are rejected,
including transfers started before duplication. This conservative freeze avoids
silently changing inputs underneath multiple fixed timelines. A future detach or
source-version mechanism can relax it explicitly; no OS links/junctions are used.
No workspace migration or existing media/result regeneration is required by this
UI release. Backups of edited source files are in
.migration-backups/20261031-capsule-navigation/.

### Preserved compatibility and pending work

Existing MEVA-only Awa recordings can still use legacy Retargeting without an
invented UTC alignment. MEVA-only synchronized output generation is not yet
implemented: a duplicate preserves references in pending state and the dialog
explains this before creation. New multidata recordings require synchronization
before starting Primary. Existing legacy results continue to inherit their own
saved source/rate contract in Main/Post.

Method-specific settings, UMI/hand synchronization, reference-selection UI and
Export/Isaac Sim output are deferred. Header navigation is implemented; this is
not the previously discussed two-row tab or left sidebar design. Other page
text remains in its existing language. Shared-data versioning/detachment and
cross-account source sharing are not implemented.

### Verification

Seven temporary-data tests cover inventory, fixed rate, synchronized CSV -> BIN,
reference-only cloning, clone-of-clone flattening, invalid references, source
upload/delete protection and MEVA-only compatibility. Existing processing,
external-sync, publication rollback, library, service-design and Retarget API
contracts are also checked. Browser checks cover five-page navigation, avatar
menu en/ja, list menus, read-only 30fps/627-frame context, G1/K1 catalogs,
4-panel playback and frame-300 seek. No real synchronization or IK job is started
as part of verification; full new IK execution remains an operational check.


### Control layout correction (2026-10-31)

Presentation-only correction: Capsule duplicate button/dialog use DUPLICATE CAPSULE;
Retargeting top launch buttons share a 146px by 44px box. Operation rows use
fixed non-shrinking field widths, matching 40px control heights and bottom
alignment. Config/reset/save and frame/rate/run groups share one row when space
permits; smaller screens wrap whole groups without squeezing/overlapping inputs.
Reset labels are uppercase; FPS is placed beside rate inputs in Primary/Main/Post
top and bottom rows. MEVA Segments instructional text is removed. No processing,
time-grid, solver, config values or saved user data changed.


Control alignment follow-up: all three top launchers now explicitly share the
same stage-action class, border-box dimensions and VIEW DATA typography (14px,
900 weight). RESET/SAVE CONFIG use the same font size/weight. Sampling labels
center on the input alone, excluding the FPS unit; FPS aligns with its bottom.
This remains a presentation-only change.


Action spacing follow-up: top launchers retain equal 146x44px dimensions with
10px gaps. Robot-viewer status is rendered below the action row so an empty
status element cannot double the gap. RESET and SAVE CONFIG widths increase
from 118px to 129.8px (+10%) across top/bottom stage controls. The stylesheet URL
is versioned so an ordinary page reload fetches the current presentation.

### Shared motion rendering (implemented 2026-11-01)

Retarget Result Viewer and Sync Viewer use `app/assets/js/motion-viewer/` for
the same Canvas skeleton/parts/projection implementation. Page adapters are
`app/retarget/retarget-viewer.js` and `app/sync-viewer/sync-viewer.js`; Result
Viewer controls/graphs remain in their existing HTML scope. Playback and source
frame mapping remain page responsibilities. MuJoCo Viewer and MEVA-AI are unchanged.

MEVA uses anatomical joint connections, no segment-origin dots, a smaller head
(radius 0.0675 m, 1.5 times the previous size) sharing the K1 sphere/face-marker shape, and a foot plate triangle
whose apex is the actual Ankle joint. Its base spans the plate center (75 mm
longitudinal / 60 mm transverse half-span); the longer projected base is shown
with a 1.5 px outline. The circular silhouette keeps a constant radius at a fixed view scale. A dark
spherical-cap face marker projects across the sphere and is occluded at the back;
its camera basis is derived from the active orthographic projection. A reusable
texture capped at 192 pixels per side limits work during playback.
MEVA head center = Neck joint position + Head world quaternion * [0, radius, 0];
the segment origin is used only as a fallback if the Neck joint is unavailable.
The old Neck-to-Head-origin edge is not part of the anatomical skeleton.
K1 retains its saved body/local-center/radius definitions.
UI_test/head-rotation.html calls this same shared head renderer.
G1 support polygons also connect to the ankle body origin using the same triangle
renderer; legacy G1 BINs use the matching sole/ankle fallback. No vertical normal
cue or MEVA segment-origin dots are drawn. Head placement
and axes are MEVA definitions, independent of K1 size/axes. Robot parts continue
to use saved BIN manifest snapshots, including K1 heads and foot support points.

Sync reads existing synchronized MEVA CSV position/quaternion columns; no dataset
regeneration is required. Motion API retains legacy fields and adds render data
from saved BIN (positions, quaternions, parent indices and foot support metadata).
Position interpolation and quaternion SLERP use the existing source-frame mapping;
out-of-range results stay blank. No IK targets, results or source data are changed.

### Shared button feedback (2026-11-01)

My Capsules, Capsule, Synchronizing, Retargeting and Sync Viewer load
`app/assets/css/buttons.css` for pointer, hover and keyboard-focus feedback.
Page styles retain button colors, sizes and layout; disabled controls do not
receive hover feedback. RESET-specific styles are removed. This is presentation
only and does not change reset/save/run handlers. MuJoCo Viewer remains unchanged.

Shared hover feedback uses a stronger outer shadow. Filled `.primary` /
`.retarget-now` buttons mix their brand background with 14% white on hover,
retaining white text instead of dimming the entire button.

### Shared localized help (2026-11-01, implemented)

`app/assets/languages/{ja,en}.json` own menu/role labels, common terms and
Retargeting help, using stable nested keys (`label` / `help`). `locales.json`
registers languages; the existing localStorage preference, English fallback,
per-language cache and language-changed event are retained. Missing nested keys
fall back to English. Other page text is not automatically translated.

`help.css` / `help.js` render all question marks as shared buttons and a single
opaque, wrapping, viewport-constrained popup in the browser top layer (fixed
body-level fallback). Hover/focus previews; click or Enter/Space pins; Escape or
outside click closes. Help stays available in inherited Main/Post snapshots.
Main/Post Ground Contact explanatory paragraphs move to localized help. Post
XY anchoring help explicitly states the existing implementation limitation;
Main anchoring describes one support point, not all four. IK convergence help
describes the hinge-angle stop test, not guaranteed target accuracy. No target
generation, solver, Config or saved results are changed.

Main Ground Contact row help: Foot-to-ground offset and GCP use the shared
localized popup. Config values and the preprocessing/solver behavior are preserved.


### Source stream inventory (implemented 2026-11-01)

Capsule Source Data follows UI_test/capsule-source-streams.html as a stream-level
table, with later agreed presentation: one collapsible section, source/name row,
left NOTE label and merged two-line value cell, SAMPLING RATE in Hz and COUNT in
frames. VIDEO names omit extensions. Existing header, breadcrumb, summary and
reference-only duplication remain unchanged. Only this Source Data format is
implemented in this release; Capsule Data/Sync Data sections and output selection
remain planned rather than pretending existing preprocessing is unresampled.

GET /api/sources/capsules/{id}/streams uses server/source_streams.py, independently
of HTTP and synchronization. MEVA 100 Hz, NEON Head IMU 125 Hz, Gaze 200 Hz and
Egocentric Vision 30 Hz are device presets, not observed averages. Counts and
duration come from streaming CSV reads, video metadata or matching .time files.
VIDEO rate comes from the media. START TIME is the source recording value, UTC
for NEON .time/CSV; unknown fields remain blank (em dash), without filesystem
date substitution or fabricated alignment. A video with no frame-count metadata
shows an unknown count; listing does not decode entire movies or run FFmpeg.
Stat-keyed bounded memory caches avoid repeated CSV scans; no user files or
processing outputs are written by this endpoint. Original inventory API fields
remain compatible, including filenames with extensions outside this new view.

The 2026-11-01 release left method selection as a design task. The production
pairwise screen is now implemented as described under Pairwise Synchronizing
screen below; legacy automatic processing remains for old API callers.


UI_test/synchronizing-methods.html is a pairwise method-selection UI study,
not connected to processing or storage. The first left device (MEVA or NEON)
defines the global time reference. Subsequent left devices must already be
connected to that timeline; upstream edits invalidate downstream mock results.
Each row chooses two devices and IMU Method / MP Method / LED Method / Manual.
IMU offers Acc and Gyro, defaulting to Gyro only. MP offers upper arm, forearm,
upper leg, lower leg and Spine, selecting at most three categories. Laterality,
MP defaults, and signal fusion remain undecided; the mock initially selects none.
LED is unimplemented. Manual opens only a modal placeholder, with no manual
alignment design or result application. Automatic Sync Now simulates completion
for UI review only; no API calls or output files are made. UMI/YUBI is absent;
a second external camera is explicitly sample data. Shared app-components.js,
app-header.css, capsule-workspace.css and buttons.css supply common components.
Actual preprocessing data resolution, algorithms and production UI are unchanged.
Output resampling/trimming UI remains outside this method-selection study.
Source-stream and existing Capsule tests pass (11 tests); real take5 inventory
returns 3 recordings / 6 streams. Existing MTS lacks frame-count/start-time
metadata via the lightweight reader, so these are displayed as unknown.


### Pairwise Synchronizing screen (implemented 2026-11-04)

The production Synchronizing screen now uses actual registered recordings,
not the UI_test sample devices. One pair links two devices. The first reference
is MEVA or NEON; each subsequent reference must already belong to the timeline.
Targets cannot be added twice. MP requires synchronized MEVA as the left reference
and one external camera as the right target. UMI/YUBI algorithms are not implemented.

| Layer | Implemented behavior |
|---|---|
| Shared context | capsule-context.js/css owns breadcrumb, Capsule summary, title, ID and action alignment across Capsule, Synchronizing, Retargeting and Sync Viewer. Existing header/buttons remain shared. |
| IMU Method | NEON window correlation is reused at 100 Hz. Gyro is initially selected; Acc may be selected alone or together. Acc/Gyro estimates must agree within 0.05 s if both selected. No clock drift correction. |
| MP Method | Nine explicit left/right segments plus Spine, at most three checked. Selected signals only; no hidden compulsory torso/arm selection. A selected invisible/static/ambiguous segment fails rather than silently substituting the other side. |
| MP comparison | Existing image-plane angular-speed versus MEVA gyro-magnitude comparison is retained. Spine uses hip/shoulder midpoint direction versus mean Thoracic2/LumbarSpine/Pelvis gyro magnitudes. This is not quaternion addition or reconstructed body-relative 3D posture fitting. |
| MP quality | Visibility >=0.5, usable coverage >=30%, correlation >=0.4, first/second half and inter-segment offsets within 0.3 s. Correlation is not proof of frame accuracy. |
| Manual / LED | Manual opens a placeholder dialog without applying alignment. LED is labelled unimplemented. Neither can produce a completed result or unblock output generation. |
| Persistence | Successful pair state is saved at preprocessing/synchronization/state.json. Each pair's aligned full-range MEVA CSV remains at native 100 Hz under an isolated synchronization directory. Original source files and existing Capsule output are unchanged by pair estimation. |
| Dependency | Changes to an earlier pair invalidate later results in the UI; server verifies the complete ordered prefix before execution. Source file size/mtime signatures invalidate stale state. Source-sharing resources use the existing job lock. |
| MP input | Uses the aligned preprocessing MEVA from the preceding pair, never substitutes the original unsynchronized source. Video conversion and pose detections are reused when input/model signatures match. |
| Global reference | NEON root uses UTC. MEVA root uses nanoseconds elapsed from MEVA start; it must not be labelled UTC. Legacy *_utc_ns manifest field names remain for compatibility, with explicit time_reference metadata. |
| Capsule output | Check overlap only after all pairs complete. Rate and trim generate a fixed Capsule grid using the completed pair results, without rerunning hidden auto-sync. Current output adapter requires one MEVA/NEON IMU pair; camera-only/manual/LED output is not implemented. Existing fixed output requires duplication for a new rate/range. |

The older inspect/prepare API remains available for existing callers; the new
screen explicitly requests pair_plan=true. It does not automatically modify or
migrate old Capsule outputs. UI is English by default; a saved user language
choice is retained. Sync Viewer layout names (Dual View / Quad View), display
choices, Gaze controls and playback labels are in languages/en.json and ja.json.
Menus continue to use the same language registry; no fixed two-language switch
is introduced. User-authored titles and notes are never translated.

Verification: pair reference reversal, upstream dependency/invalidations, selected
MP signal identity and signed-offset recovery, existing processing/publication,
Capsule data and stream inventory tests. Real Take5 read-only analysis reproduced
IMU lag 241 and selected Spine/RightUpperArm/RightForearm MP offset about -2.82 s.
The UI_test page remains a design-only mock; production no longer simulates success.

### Error reference normalization (implemented 2026-11-04)

Primary/Main/Post expose Error Reference Values above Ground Contact Setting.
Defaults are 10 mm / 1 deg, including historical Configs missing these fields.
Calculation and compatibility details: [IK Target Interface](ik-target-interface.md#error-reference-normalization-implemented-2026-11-04).

Pairwise screen verification additionally exercised Take5 through the actual UI:
IMU Gyro -> synchronized MEVA -> selected Spine/RightUpperArm/RightForearm MP.
Both pair results persist across reload. Common overlap was about 20.890 s.
A temporary 0.2-second inclusive grid generated 7 samples at 30 Hz, including
NEON/external FFmpeg MP4s and MEVA/Gaze CSVs, without publishing over saved output.
Manual dialog, maximum-three checkbox selection, English/Japanese Viewer switching,
and desktop/narrow shared-context layouts were checked in the browser.

Shared-context layout refinement (2026-11-04): all four pages use the original
Retargeting 16px top inset and the same 21px breadcrumb line. Synchronizing uses
the Capsule name/ID title row, like Capsule and Sync Viewer; its page name stays
in the header. Time Reference is a compact single row with device to the right
and the shared localized help popup. Japanese Dual View is labelled 2分割.
The component marks its host main with capsule-context-page so the shared inset
selector outranks each page-specific .shell rule; sharing a lower-specificity
selector alone did not enforce the common spacing.

### Capsule Quick Retarget and Export (2026-11-18)

- The first new Retarget run fixes `target_robot` in Capsule metadata. Before
  that, the Capsule lists completed Main and eligible Post results for enabled
  robot variants. If completed results identify a single robot variant, the
  Capsule and Export use it without rewriting the saved metadata or rerunning
  Retarget. Once recorded in metadata, that robot takes precedence.
  Both Retarget screens lock the selection and the API rejects a different
  variant. The Retargeting screen directs the user to duplicate the Capsule
  when attempting to change a fixed robot.
  Reference-only duplication leaves the new Capsule's robot unassigned. The Capsule and
  Retargeting screens share the registered variant catalog and option renderer.
- On synchronized Capsules, RETARGET NOW covers the complete synchronized
  interval and accepts a positive integer calculation FPS, initially the rounded
  Capsule FPS. Primary resamples the synchronized source at the requested rate.
  The final synchronized sample is held until the end of its frame slot. Motion
  preserves the floating-point source-frame mapping. A MEVA-only Capsule can
  also run Quick or detailed Retargeting while unsynchronized. Quick uses the
  full raw MEVA recording and initially suggests its recording FPS. The source
  frame mapping is relative to the raw recording. Sync Viewer still requires
  a published synchronized timeline.
- The orchestrator uses the existing Xenoma Primary/Main standards and job paths.
  Main inherits Primary's mapping and retains its existing preprocessing, solver
  and postprocessing. Cancel targets the active stage. A missing configuration is
  reported before queuing. G1 standards are in this tree. K1 requires its own
  published Primary and Main standards. Detailed Retargeting supports custom
  configurations and legacy MEVA-only sources.
- Export shows the fixed robot and selects a completed Main or a Post with
  completed parent Main. The ZIP uses `ID_NAME.zip`; the result ID remains in
  package metadata. Output members use `ID_NAME_DataType.ext`. The Capsule title
  is preserved within filename limits, with invalid characters replaced and an
  empty sanitized title omitted. Motion uses `RobotMotion.pkl` as its suffix.
  The `Metadata.json` suffix identifies the manifest, which records robot variant,
  result identity, time reference and per-file paths, FPS, start time and count.
  External View uses its one-based camera number in the label and filename,
  for example `ExternalView1.mp4`. Media labels are defined in the English and
  Japanese dictionaries. Optional streams are listed and packaged only when
  present. Synchronized manifests can reference `wrist_view_right`,
  `wrist_view_left` (MP4), `wrist_position_right`, `wrist_position_left` and
  `tactile` (CSV) in `files` with the same Capsule timeline.
  Motion retains
  its calculation FPS. Media retain the Capsule FPS. A PKL-only legacy Capsule
  includes metadata with a result-relative clock. The browser uses the save
  picker where available and its normal download otherwise. Importer-specific
  PKL conversion is outside this package format.
