# Retired Post target generation

`post_target_before_ground_contact.py.txt` is the pre-change implementation,
preserved for review only. It is not importable as a Python module and is not
part of the runtime. Its retired behavior used the completed Main sole FK
coordinates directly as Post position targets without Ground Contact processing.

The active `server/retarget/post_target.py` now uses the shared special coordinate
calculation in `server/retarget/special_coordinate_targets.py`. Relative contact
calculation, Main input compatibility, and Common IK remain active; they have
not been removed as legacy.

Old results for Capsule 2609090003 / Primary 2609090002 / Main 2609090002-01
are preserved under that Main directory's `_deletion_candidates` directory.
No Main or Primary artifact is moved. The archived results can be recovered
manually; do not overwrite newly generated results when restoring them.
