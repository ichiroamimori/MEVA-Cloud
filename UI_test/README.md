# Sync Viewer UI study

Open sync-viewer.html directly in a browser. Self-contained, no network, no real data or API calls.
Layouts: 2 (initial), 3, 4. Panel sources: NEON/gaze, MEVA, retarget G1/K1, external video, empty.
G1/K1 use the same schematic placeholder; no actual robot model is loaded.
Playback, seeking and single-step controls operate a synthetic 20-second timeline.
FPS choices demonstrate configurable grid spacing, not actual transcoding or resampling.
Performance of real media / MuJoCo has not been measured by this mock.

Agreed: both G1 and K1 supported; default 30 fps, configurable; empty Capsule ID uses creation date + sequence.
Proposed: initial 2-panel layout, optional 3 and 4; shared timeline drives all selected panels.
Pending: actual renderer choice, synchronization range, video frame mapping and final layout approval.
No production application code or runtime data changed by this mock.

Viewport revision: desktop uses available viewport height; panels shrink to keep the common controls visible. Notes are collapsed. Narrow screens and very short windows may scroll to preserve usable controls. No real-data performance claims.

Transport revision: one-line play/pause, seek slider and frame/time readout based on the existing Result Viewer. Dedicated step buttons removed. Left/right keys step only while paused (including slider/play focus); editing fields retain their native keys. Header retained; no modal conversion.

Capsule context reduced to one 32px row: name, ID, layout buttons and fps. Mock status moved to the application header; media uses freed vertical space.

Panel revision: removed per-panel footer/time rows; shared time remains in transport. Two/three panels keep top source controls; four-up places source and robot selectors in a left-side strip inside each panel, preserving image height.

Current layout decision (supersedes earlier options): only 2-panel and 4-panel layouts. Removed bottom operation guide and explanatory notes. Keyboard playback/paused arrow stepping remain available.

Retarget selector: source -> robot.name from asset manifest -> result ID grouped by Primary/Main/Post. Result catalog is a read-only build-time snapshot of saved NPZ files, not a live API. Default Capsule 2610230001 has no results; use ?capsule=2607010001 to inspect the Awa selection list. Model/trajectory playback remains schematic. Empty view has no text.

Rate decision: one generated common sampling rate per Capsule. Viewer displays metadata rate read-only; no resampling controls. This file:// mock uses an explicitly synthetic inline metadata value (30 fps), not the original MEVA 100 Hz. Actual Capsule is synchronization_pending. Production metadata path/schema remains to be connected; existing files are metadata.json and capsule/capsule.json, not meta.json.


## Capsule data list study (2026-10-31)

Open capsule-data.html directly. Self-contained design sample; no API or runtime data writes.
One expandable row per registered source, with type, recording name, NOTE and synchronization status.
Pending/ready selector changes synthetic Capsule settings and source statuses only.
Source names resemble take5; file inventory is illustrative, not a verified live inventory.
Actions, synchronization execution and navigation are intentionally not implemented.
This is a proposal for review, not an implemented application specification.

Capsule list review revision: Capsule ID moved to upper right, Capsule description and per-source subtitles removed; flat rows replace expandable inventories. Data-name column narrowed, NOTE widened, status compacted. Pending/ready selector is mock-only. Synchronization relationships and future UMI/hand sources remain under discussion; no production behavior changed.


## Top navigation proposal (2026-10-31)

Open capsule-top-nav.html directly. Separate variant preserves capsule-data.html.
Right-aligned, matching SVG outline icons: Capsule / Synchronizing / Retargeting / Sync Viewer / Export, then circular ZM account control. Hover and keyboard-focus tooltips name destinations. Active item has blue background and lower indicator.
Pending/ready mock selector demonstrates unavailable destinations; Export gating is provisional. Selection changes header context/indicator only; the body remains the Capsule sample. Account popup is a position placeholder. No production navigation, jobs, user settings or data writes. Inline SVG is a proposed icon set, not final branded artwork.
HTML parsed and five navigation controls verified. Browser visual QA is not completed; earlier file-protocol browser access was blocked by policy.


## Source stream inventory study (2026-10-31)

Open capsule-source-streams.html directly. Separate self-contained UI-only proposal;
no API calls or production application changes. Uses the accepted top-nav styling.
Three recording group headers retain source name/NOTE once per recording; six
stream rows show type/rate/count/duration/start-clock/status, including retained
Head IMU and an unparsed Eye Camera placeholder. Upper summary describes the
existing synchronized output; the table describes native input data.

Example values: MEVA header records 2026-10-23 11:34:37 with timezone unspecified,
100Hz/2612 samples. NEON counts, start UTC and average rates are read-only
observations of native .time arrays; shown in UTC+09:00 for human readability.
For sensor/scene rows, duration is last minus first sample timestamp. Nominal
vs observed rate and CFR/VFR labelling remain open; average is explicit.
External MTS starts at embedded MDPM camera time 2026-10-23 11:37:35+09:00,
796 decoded frames, 29.97fps and 26.56s media duration. These start clocks are
not presented as synchronized UTC results. Eye Camera metadata is intentionally
unknown; this row is a design placeholder, not a measured inventory result.
Navigation/duplicate controls do not navigate or mutate data. This proposal is
not an implementation specification. File-protocol browser access was previously
blocked by tool policy; the file is intended to be opened locally by the user.

Source-stream review: removed the secondary clock/type note beneath each START TIME cell at user request. Clock provenance remains a data-model consideration, not a second display line. Average observed rate can be computed deterministically in Python as (N-1)/(last timestamp-first timestamp); nominal rate and CFR/VFR classification are separate questions.


## Capsule / Sync / Source data flow proposal (2026-10-31)

Open capsule-data-flow.html directly. UI-only, self-contained, no network/API or
runtime data writes. Earlier mock files remain unchanged. Three native details
sections (Capsule Data, Sync Data, Source Data) use triangle-only disclosure.
All are initially open for review; close any section to reduce page height.

Supersedes the earlier Sync Data proposal: this section means the full MEVA
recording mapped to NEON UTC, still 100Hz before trimming/output resampling.
It does NOT list the temporary 100Hz NEON IMU used by the IMU estimator.
Source IMU remains 125Hz by preset. The future pipeline should interpolate from
native timestamps directly to the requested final grid; no new algorithm or
production pipeline change is implemented by this mock.

Capsule Data initially contains Motion/Egocentric Vision/Gaze/Exocentric Vision,
each 30Hz/627frames. SELECT DATA demonstrates final stream selection; Head IMU
is available but initially excluded from the final Capsule, while retained in
Source Data and marked as the clock reference. Eye Camera is an unparsed optional
placeholder. Selection, output-rate and UTC range changes affect displayed
mock values only; GENERATE CAPSULE does not generate files or claim AI inference.

Reference asterisk is #d92d20, identical to Retargeting config-dirty indication.
Offsets are start-time differences AFTER correspondence to Head IMU's UTC axis,
not subtraction of independent raw device clocks or pairwise estimator lags.
The shared chosen interval uses UTC date/time inputs. Its exclusive end example
gives 20.900s /627frames at30Hz. Offsets/UTC inputs rounded to milliseconds are
display examples (native integer-ns precision remains future implementation).

MEVA100, NEON IMU125, Gaze200, Ego30Hz are preset display rates even with gaps;
actual native counts remain unchanged. VIDEO shows29.97Hz as a file-derived
example. COUNT units all read frames. Source VIDEO name is 00041 without .MTS.
NOTE is a left-side row label; its value spans the remaining five columns,
vertically centered, font12px matching rate cells, clamped to two lines.
No per-stream START TIME dates or secondary clock remarks are shown. The one
reference definition below the tables explains the offset sign/origin.
