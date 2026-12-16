# Post Processing Architecture and Relative Contact Specification

更新日: 2026-10-13

**Post関連の機能を変更・追加するときは、まずこのMarkdownを読むこと。
設計変更は実装と同時にこの文書へ反映し、実装済みと未実装を区別すること。**
既存の参照を維持するためファイル名は変更せず、従来のRelative Contact仕様書を
Post全体の入口資料へ拡張した。仕様は既存配置の `docs/` に集約し、
`server/retarget/POST_PROCESSING.md` は重複作成しない。

2026-10-13: ユーザーの実装依頼により、以下の確定事項をschema 2.0として実装。
Relative Contact専用モジュールへ分離し、数値テストとPost→Common IK→保存を検証する。
Common IK/target NPZ schemaとGround Contactの計算は変更しない。

### 設計確認で確定した10項目（実装済み）

| 項目 | ユーザー回答により決定済み |
|---|---|
| 1. release_distance_m=0 | 入力エラー。Dは有限の正数 |
| 2. 区間端 | start/end自身も補正0。適用はstart<f<end |
| 3. 時間窓の単位 | 常に出力frame数。source Eventを解決した後に計算 |
| 4. Event別ratio | ratioだけ線形補間し、Event列の前後は端のeffective ratioを保持 |
| 5. 旧方式 | 廃止し、新方式へ明示移行。schema 2.0・D/N必須 |
| 6. full correction | 各frameの元Main位置から直接計算 |
| 7. 補正0時のタスク | 元Main位置をIK目標として保持 |
| 8. 詳細debug CSV | debug_csv=true時のみ。通常は要約を保存 |
| 9. generator | 新方式はrelative_contactのみ受理。clapは受理しない |
| 10. 移行エラー | 旧schema 1.1やclapに対し2.0・relative_contact・D/Nへの移行を要求 |

現在は2.0のみ実行する。旧1.1/clapは移行要求エラーとなる。
workspace全体の自動移行は行わず、ユーザー指定の
`2609090003/retarget/g1_29dof/2609090002/2609090002-01/post.json`だけを移行した。
既存Eventを保持し、start=0/end=4655、D=0.30/N=10とした。D/Nはこのファイルの初期設定でありコード既定値ではない。

## 0. 文書の読み方・状態

| 区分 | 意味 |
|---|---|
| 決定済み | ユーザー要求または既存契約。実装済みを意味しない |
| 現行実装 | 関数と呼び出し経路で確認できた挙動 |
| 推奨 | 実装フェーズへ向けた提案。未承認・未実装 |
| 将来構想 | 今回実装しない拡張案 |
| 未決定 | 実装前に選択・合意が必要な事項 |

文書の構成:

- A〜D: 全体の目的、実コード調査、責務、共通境界。
- 「旧仕様 v1.1」以下の英語節: 過去のUI・保存・生成契約の記録。旧生成アルゴリズムは廃止済み。
- E〜K: 新Relative Contact設計、互換性、将来構想、検証、変更規模と未決定事項。

参照契約: [特殊座標計算処理](special-coordinate-processing.md)、
[IK Target Interface](ik-target-interface.md)。新方式の数式は本書に記録するが、
共通NPZ形式・IK重みの契約を変更するものではない。
`deletion_candidates/` は現行仕様・現行実装の根拠にしない。

## A. Purpose / Design Principles

**決定済み:** Postは、完了したMainの運動に追加の意図を反映して別成果物を作る上位ステージ。
現在は前処理でTargetを生成してCommon IKを解くが、将来のMotion Smoothingのような
運動列そのものへの処理も含められる。`Post = Position Target Generator` とは固定しない。

1. IKはgenericに保ち、clap・Event・距離窓などの意味をCommon IKへ持ち込まない。
2. Relative Contactは任意のBody/GEOM上の2点を近づける処理。拍手、手と肩・頭・太もも等は利用例。
3. 元Main Motionを破壊せず、独立したPost Config・spec・Target・motionを保存する。
4. 生成座標の補正率とIKの目的関数の重みを分離する。後者はPost Configに置く。
5. 特殊座標前処理 / Common IK / 運動後処理を区別し、順序はPost orchestrationが管理する。
6. 共通化するのは座標・時間・Robot識別・artifact契約。全processorに共通基底クラスや同一APIを強制しない。
7. 同じ `(body, point)` の競合を黙って上書き・加算しない。合成が必要なら明示的な規則を先に決める。
8. Targetの一致と、重み付きIK後の実際の接触達成を区別する。初期姿勢は位置保持の拘束ではない。

## B. Current Pipeline — 実コード調査

```text
UI: app/retarget/index.html の runPostRetarget()
  → POST /api/retarget/post/run-start
  → retarget_run_api.run_post_start()
      Main成果物確認 / Post ID / staging Config・spec snapshot
  → 子プロセス: python -m server.retarget.post_retarget ...
  → post_retarget.main() → run_post()
      → post_target.build_post_target()
          Main motion + Main target + Robot + Post Config + post.json
          → Main FK（全frameで1回ずつ）
          → Relative Contact補正 / Ground Contact再計算
          → canonical position table + initial_qpos等 → Post target NPZ
      → _post_position_weight_rows() / _merge_position_weights()
      → main_prepare.prepare_main_ik_from_target()
      → ik_solver.solve_ik_sequence()
      → _motion_from_result() → save_motion_npz() / save_gmr_pickle()
  → retarget_run_api._publish_post_artifact_set()
      staging成果物をMain配下のPost result directoryへ公開
```

UIの`runPostRetarget()`から同APIをfetchする経路もコードで確認した。
画面操作の実行検証は今回行っていない。

| ファイル / 関数 | 入力 | 出力・責務 |
|---|---|---|
| `server/api/retarget_run_api.py::run_post_start` | Capsule/Robot/Primary/Main/Post ID、UI Config、Main配下のpost.json | Main motion/target/config存在確認、specのJSON object確認、ID予約・staging、子プロセス起動。Post backendは現状local_python |
| 同 `::_post_runtime_config` | Main Config、Post overlay | Main identity/sourceを維持したPost Config。`post.position_weight_xyz`既定100、生成済みpoint weight rowsを除去 |
| 同 `::_publish_post_artifact_set` | stagingと最終出力先 | config/spec/motion NPZ/PKL/target NPZ必須、debug CSV任意。既存Post置換時はbackup/rollbackあり |
| `server/retarget/post_retarget.py::run_post` | Config/Main motion/Main target/specのパス | 生成→重み解決→IK→保存の順序。戻り値はmotion NPZとtarget NPZのパス |
| `post_relative_contact.py::_parse_spec` / `_resolve_frame` | spec、Mainのsource_frame_float、frame数 | RelativeContactSpec（start/end output index、ソート済みResolvedEvent、debug、frame_space、D/N） |
| `post_relative_contact.py::_entity` / `_entity_world` | Link/GEOM指定、model/FK data | Body-local点定義とWorld XYZ。GEOM-localは親Body-localへ変換 |
| `post_relative_contact.py::generate_relative_contact_targets` | 元Mainの全frame P1/P2、解決済みspec | 全frameのfull/final補正、Target、距離/time/max、ratioとdebug/summary |
| `post_target.py::_ground_contact_source` | Main target、所在 | 保存された生CA/FF。なければ親Primary targetを時間整合検証して読み取る |
| `special_coordinate_targets.py::ground_contact_targets` / `ground_contact_target_z` | Main FK足裏4点、CA/FF、PostのGCP設定 | 最低点でセンサー選択→平滑化等→足の4点へ同じZ平行移動。XYは維持 |
| `post_target.py::build_post_target` | Main成果物、spec、Config、Robot、出力パス | FK、接触と接地Target、NPZ組み立て/検証/保存、任意CSV、summary dict |
| `post_retarget.py::_post_position_weight_rows` / `_merge_position_weights` | Configとsummary.first/second | 2点の固定XYZコストを生成し、同じキーのruntime rowsを置換 |
| `main_prepare.py::prepare_main_ik_from_target` | 完成Target NPZ、Config | MainIKPreparation（model、initial configuration、solver frame specs、settings、diagnostic keys） |
| `position_targets.py::BodyPointPositionTask` | Body/point/local_position、World XYZ、XYZ cost | 任意Body固定点のWorld位置誤差とMuJoCo Jacobian |
| `ik_solver.py::solve_ik_sequence` | model、frame specs、solver settings | qpos列・診断。Eventやclapの解釈はしない |
| `post_retarget.py::_motion_from_result` | 元Main時間情報、IK結果、model | root/joint姿勢列、FPS/source mapping/timeを持つ保存用motion |

### 実装状況表

| 処理 | 状態 / 実行場所 |
|---|---|
| v1.1 Relative Contact（Event補正線形補間） | 廃止。旧specは明示移行要求エラー |
| Ground Contact | 現行実装、Post前処理。Primary高さ補正/Main scaleを再実行しない |
| Common body-point IK | 現行実装、MainとPostで共有 |
| Global Contact Anchoring | MainにはあるがPostのrun_postからは呼ばれない。Post導入は保留 |
| 距離/timeのmaxによるRelative Contact | schema 2.0で実装済み、Post前処理。端点ゼロ、ratio補間、移行拒否 |
| post_relative_contact.pyへの分離 | 実装済み。FK・Ground Contact・NPZ/CSV保存は外側 |
| External Hand / Foot Flat Extension / Motion Smoothing | 将来構想・未実装 |

### 現行仕様との照合・注意点

- spec解析・点解決・相対補正・debug数値は`post_relative_contact.py`へ分離済み。`post_target.py`は共有FK、接地再計算、NPZ、CSV保存、summary組み立てを担当する。
- APIの「post.jsonを予約前にvalidate」というコメントに対し、その時点で検証するのはJSON読取とobject型のみ。
  schema・Event・座標の意味検証は子プロセスの`build_post_target()`内。予約前の完全検証ではない。
- Wind-up検出は行わない。距離と時間の両weightが0になった場合に補正0となる。端点・区間外は別途0にする。
- `main_prepare.py`全体は前処理やMain向け補助処理も含む。Postが呼ぶのは
  `prepare_main_ik_from_target()`であり、`prepare_main_preprocessing()`やMain後処理は呼ばない。
- 接触Targetは全frameに存在する。区間外・補正0でも元Main位置がTargetとなり、Configコストが正ならIKタスクは有効。
- Common位置テーブルは8点固定ではない。一方、現行Post組み立ては足裏8点＋接触2点の10点に再構成する。
  Mainにある任意の追加位置Targetを自動継承する仕組みではない。
- IK Target文書のMain Foot順序検証の説明に対し、現行preparationは8点をキーで検索し、
  全体の長さや順番には依存しない。Post generatorの出力順は引き続きleft4/right4/first/second。
- frame/Nは整数を要求しbool・文字列・小数を拒否する。Dは有限の正数、debug_csvはboolを要求する。未知fieldの一律拒否は導入しない。

## C. Common IKとの境界

**調査結論:** 任意のBody固定点へのWorld XYZ目標は汎用化済み。
今回の新Relative Contactは座標生成側の変更で成立し、
`position_targets.py`・`main_prepare.py`・`ik_solver.py`を原則変更しない。

`PositionTargetDefinition/Table`、`position_target_arrays()`、`load_position_target_table()`は
`(body, point)`の一意性、Body-local XYZ、有限値、`(F,P,3)`等を検証する。
`point=origin`はlocal=[0,0,0]。`BodyPointPositionTask`は
`body_world_position + body_world_rotation @ local_position`とWorld目標の誤差を解く。
GEOMやRelative Contactという生成理由をsolverへ渡す必要はない。

`prepare_main_ik_from_target()`はcanonical Foot8点の存在とManifest座標を検証し、
Foot以外の任意数の点を受理する。Footの重みは`sole_position_weights`、
追加点は`position_target_weights`の明示的XYZ行から解決する。未定義重みはエラー。
全軸0の位置タスクはsolve対象へ追加しない。フレームごとにXYZは変わるが、この重みは固定。
Main-compatible Target内のPelvis、Foot、mapping等の必須情報も必要であり、
「任意点だけのNPZをそのままこのpreparationへ渡せる」という意味ではない。

`initial_qpos[f]`は`IKFrameSpec.initial_q`へ渡り、solverで各frameの初期姿勢を更新する。
同時に前フレーム解に基づくtemporal/速度/加速度等の処理があるため、
初期姿勢がMainでも出力がMainと等しくなるとは限らない。

**重要:** 本書の`distance_weight/time_weight/final_weight`は**座標の補正率**。
`w=0`は`target=P_original`、`w=1`は`target=C`であり、IKコストの0/1ではない。
Eventの「100%」は生成Target2点の一致を意味する。関節制限、他の目標、有限のコストにより
IK結果の2点一致を厳密保証しない。`r=1`のfirst固定も「元の各frameの位置をTargetにする」意味である。
**決定済み:** 区間外や補正率0でも元Main位置をIK目標として残す。
時間依存のタスク有効化は今回導入しない。

## D. Module Responsibility（実装済みの最小分離）

### 今回の最小構成（実装済み）

| モジュール | 担当 / 移動するもの | 担当させないもの |
|---|---|---|
| 新 `server/retarget/post_relative_contact.py` | Relative Contact spec解釈、ResolvedEvent、first/second指定の解釈、ratio、点解決、距離/time/max、各frame補正・Target、固有debugデータ。v1.1旧方式は廃止し、移行エラーを返す | Ground Contact、Common IK、motion保存、汎用NPZ保存、Post全体の順序 |
| 既存 `post_target.py` | Main読取/時間整合、Robot/FK一括計算、既存Ground Contact呼出、各生成結果の検証・合成、Main-compatible NPZ・summary組み立てと保存 | 新しいRelative Contact数式の実装本体 |
| 既存 `post_retarget.py` | orchestration、Configコスト解決、Common IK呼出、motion保存。既存呼出契約は極力維持 | Relative ContactのEvent意味解釈 |
| 既存 `special_coordinate_targets.py` | 既存のGround Contact座標計算を再利用 | Relative Contactへの結合、Post全体の管理 |
| 既存 `position_targets.py` | 共通点定義・配列・BodyPointPositionTask・generic CSV | Eventやclapの条件 |

Relative Contactの推奨入出力は、解決済みspec・時間軸・元のP1/P2配列を入力し、
2点の定義、Target XYZ、補正率/debug値、summaryをメモリー上で返す形。
spec解析/点解決はFK前、Target計算はFK後に呼べるよう分ける。
数値計算部はMuJoCoやファイル保存に依存させない。
`_entity_world()`は共通`body_point_world_position()`を再利用する。
既存のprivate helperを移したため、テストimportも専用モジュールへ追従した。

Relative Contact固有のCSV列定義/整形は専用モジュールに置けるが、
出力パス・保存条件・artifact公開は外側が管理する。
`_parse_spec`はtyped `RelativeContactSpec`を返す。`generate_relative_contact_targets`は`RelativeContactTargets`を返し、保存を行わない。共通processor frameworkは導入していない。

## 旧仕様 v1.1（履歴・生成アルゴリズム廃止済み）

**以下のPurpose〜Common IK節は2026-10-09以前の履歴であり、旧JSON・補間方式は実行できない。**
現行の生成契約はB/D/E/F、保存とIKの共通境界はCを参照する。
`docs/examples/post-clap-example.json`もschema 1.0の旧資料であり現行入力として使用しない。
実行用の例は更新済み`docs/examples/post.json`を使う。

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

X/Y/Z MUST use the same interpolation fraction. The original Main trajectory remains the additive baseline, but the interpolated correction may remain nonzero throughout separation between events. This does not guarantee an unmodified wind-up/separation trajectory.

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

## E. Relative Contactアルゴリズム（schema 2.0・実装済み）

### E.1 決定済みの方針と採用しない方式

- 内部の正規概念は`relative_contact`。clapは利用例であり、手や左右をアルゴリズムに固定しない。
- Wind-up / separation peak / Event間最大距離の明示検出は行わない。
  100,102のような近接Event、連続Event、局所最大、近接を保つ動作を特別扱いしない。
- 距離項は**元Main軌道の現在frameにおける2点の絶対距離**。Event距離との差分は使わない。
- 時間項は全Eventに対する三角形のweightの最大値。距離項との最終合成も**max**。
  掛け算、和、clampした和にはしない。
- Eventでは最終補正率を1とする。許可区間外では0。start/endは残す。
- `event_window_frames`はpost.jsonの非負整数設定。N=10は例であり固定値・決定済み既定値ではない。
- **決定済み:** Event補正ベクトル補間をやめ、各frameの元P1/P2からfull correctionを直接計算する。
  以下はこの確定方式での具体設計である。実装はまだ変更していない。

### E.2 数式

Fをoutput frame数、fをそのindex、eを解決済みEvent index、
P1(f), P2(f)を補正前Main FKのWorld点（m）とする。
D=`release_distance_m`、N=`event_window_frames`。
**決定済み:** Dは有限の正数、Nは出力frame単位の非負整数。D=0は入力エラー。

\[
d(f)=\|P_1(f)-P_2(f)\|,\qquad
w_d(f)=\operatorname{clamp}\left(1-\frac{d(f)}{D},0,1\right)
\]

\[
w_{t,e}(f)=\max\left(1-\frac{|f-e|}{N+1},0\right),\qquad
w_t(f)=\max_e w_{t,e}(f)
\]

start < f < endでは

\[
w(f)=\max\bigl(w_d(f),w_t(f)\bigr)
\]

start/end自身と区間外ではw(f)=0。
内部のEventでは常にw_t(e)=w(e)=1。
以下のrはそのframeのeffective ratio r(f)。Event overrideを含む展開規則はE.5で定義する。

\[
C(f)=rP_1(f)+(1-r)P_2(f)
\]

\[
\Delta P_1^{full}(f)=(1-r)(P_2(f)-P_1(f)),\qquad
\Delta P_2^{full}(f)=r(P_1(f)-P_2(f))
\]

\[
\Delta P_i(f)=w(f)\Delta P_i^{full}(f),\qquad
Q_i(f)=P_i(f)+\Delta P_i(f)
\]

Common IKに渡すのはQ_i(f)を格納した`position_target_xyz`。
同じ2点の定義・Body-local座標を使うため、NPZのcanonical field変更は不要。
差は`Q1−Q2=(1−w)(P1−P2)`となり、EventでTarget2点が一致する。
この恒等式はr(f)を使う場合も各frameで成立する。

### E.3 数値例と動作上の含意

| N | Eventからの差frameとtime weight |
|---|---|
| 0 | 0→1、1以上→0。Event以外の時間項OFF |
| 1 | 0→1、1→0.5、2以上→0 |
| 3 | 0→1、1→0.75、2→0.5、3→0.25、4以上→0 |
| 10 | 0→1、1→10/11、2→9/11、3→8/11、5→6/11、8→3/11、10→1/11、11以上→0 |

N=10でoutputが30fpsなら、Eventの11frame前後、約0.367秒で時間項が0になる。

| d、D=0.30 m | distance weight |
|---|---:|
| 0 m | 1 |
| 0.05 m | 5/6 ≈ 0.833333 |
| 0.06 m | 0.8 |
| 0.15 m | 0.5 |
| 0.30 m以上 | 0 |

Event時5cm、次frame6cm、N=10ならEventは1、次はmax(0.8,10/11)=10/11。
Eventの5cmを距離基準に引く必要はない。
100,102の間の101も、N=10・distance=0.8なら10/11となる。
100,101,102をすべてEventにすれば全3frameが1。特別なEvent groupingは不要。
ただしsource指定が同一outputへ丸められる場合は現行の重複拒否を維持する。

時間窓外でも近ければ補正が残る。例えば5cmならw=5/6となり、Target間隔は約8.33mm。
「近い」だけで完全接触を保証する方式ではない。d=0ならw_d=1だがfull correctionも0。
距離はPostの補正済みTargetやIK結果から再評価せず、常に元軌道から求める。
Event直後にd>=DとなってもN>0ならtime項が残る。N=0はこの保護を意図的に持たない。
maxは連続な入力に対して連続だが、優勢項の切替や三角窓の頂点は微分不連続であり、
速度・加速度の滑らかさまでは保証しない。

### E.4 frame_space・start/end（決定済み）

**現行実装:** `source_frame_float`に最も近いoutputへstart/end/Eventを個別解決する。
`np.argmin`なので等距離なら最初のindex。outputなら0〜F−1を直接指定。
解決後start<end、Eventはstart<e<end、同じoutputへの重複Eventは拒否。
start/end自身と区間外の補正はゼロである。

**決定済み:** このsource/output mappingを維持し、区間外をゼロにする。
Eventは許可区間内に置く。連続Eventの100,101,102は解決後outputでの性質である。

**決定済み — 窓の単位:** Nは常にMain/Post output frame数とし、Event解決後にtime weightを求める。
これならN=0でも解決済みEventのweight=1が保証され、outputの連続frameの意味が明確。
UIには「Event前後の補正フレーム数（出力frame、0=Eventのみ）」と明記し、
必要ならFPSから秒換算を併記する。frame_spaceは指定位置の解釈に限定する。

**決定済み — 端点:** 適用maskは`start < f < end`。端点と区間外は0、Eventもstrictly inside。
w=max式はmask内部だけに適用する。端点でd<Dや時間窓が重なってもmaskが優先する。
hard maskの境界で不連続が発生し得ることを示したうえで、ユーザーが端点ゼロを選択した。
旧線形ランプは新式からは生じない。境界近くのwが大きい場合の診断表示は推奨。
別のフェードweightは追加しない。

### E.5 first_ratioと既存Event override

**現行確認:** トップレベルrの既定値は0.5、有限な0〜1。
`events[].first_ratio`が存在し、`_parse_spec()`と既存テスト
`test_event_ratio_can_override_default`で確認できる。
r=1でfirstのTargetは元位置、r=0でsecondのTargetは元位置、r=0.5で中点。

**決定済み:** 新方式ではEvent間のratioだけを線形補間する。
各frameの補正ベクトルは元P1/P2から直接計算し、Event補正ベクトルの補間には戻らない。

| 案 | 評価 |
|---|---|
| 最寄りEventのratio | 単純だがEventの中間で切り替わり、2点が近くwが高いとTargetが跳ぶ |
| Event間のratioだけ線形補間 | 採用。Event overrideを正確に通り、rは0〜1を維持する |
| 全frameにトップレベルrのみ | 既存overrideを黙って無視するため非推奨 |

確定規則: 各Eventでoverrideが存在すればその値、なければtop-level defaultをeffective ratioとする。
`0`も有効なoverrideであり、真偽値による`or`でdefaultへ置換しない。
Event間はoutput indexでそのscalar ratioを線形補間、最初より前は最初のeffective ratio、
最後より後は最後のeffective ratioを保持する。Eventが1つならその値を全区間で使う。
default=0.5、e100=0.2/e102=0.8ならr101=0.5。
承認された規則を`np.interp`で実装済み。Event列の前後は端のratioを保持する。

### E.6 release_distance_m=0（案Aに決定）

| 案 | 単純さ / UI / 0除算 / N=0との関係 |
|---|---|
| A: D<=0をinvalid | **採用**。正距離の意味が一貫し、式をそのまま使え、誤入力も検出。division前のvalidationで回避。時間のみのモードは持たない |
| B: D=0ならdistance項OFF | 明示的分岐で0除算回避。簡単だが「0mなら一致点も距離理由で無効」という特別な意味をUIで説明する必要 |
| C: 明示enable flag | OFFが最も分かりやすいが設定・validationの組合せを増やす。時間のみの利用要求が明確になった時の候補 |

N=0はEventで1を維持するので「時間項を完全無効」にするわけではない。
D=0との対称性だけを理由にBを採用しない。Aを採用し、時間のみのモードは導入しない。
D/Nは必須指定で既定値を設けない。0.30と10は例。

### E.7 共通並進・共通回転

各frameで共通並進T(f)を加えると、P'i=Pi+T、C'=C+T。
従ってd'=d、weight不変、ΔP'i_full=ΔPi_full、Q'i=Qi+T。
歩行による全身移動を相対補正量へ取り込まない。

共通回転R(f)（直交回転行列）と並進に対してP'i=R Pi+Tとすると、
`||R(P1−P2)||=||P1−P2||`、C'=R C+T、
ΔP'i_full=R ΔPi_full、ΔP'i=R ΔPi、Q'i=R Qi+T。
したがって新しい各frame計算は時間変化する共通剛体変換にも共変。
実装では`_entity()`によるBody-local解決と、そのframeのFK World XYZを使えば成立する。
旧方式でも共通並進はEvent補正に入らず、一定の共通回転には共変だが、
Event時刻ごとの回転済みベクトルを補間するので、時間変化する回転に対する同じ性質は一般にない。

これはRelative Contact **generator**の性質。床World Zを持つGround Contact、
非等方なXYZコスト、joint/temporal制約等を含むPost全体のIK結果が任意回転に不変という主張ではない。

## F. post.jsonの提案と後方互換性

### F.1 現行schema 2.0の設定

現行は`POST_SPEC_SCHEMA_VERSION="2.0"`の文字列完全一致のみを受理。
generatorは`relative_contact`の明示指定を要求。省略/clap/未知名は移行要求エラー。
debug_csv既定false、first/second.local_xyz_m既定[0,0,0]。
Link originはpoint=origin、非ゼロ点はfirst_contact/second_contact、
GEOM originはGEOM名、それ以外はfirst_contact/second_contactとしてBody-localへ解決する。
first/secondの同一キー、canonical Footキーの再利用は拒否する。
物理的に同一点でも異なるキーなら別物になり得るため、将来の複数processorではキー管理が必要。

| 実装済み項目 | 値・validation | UI推奨名 |
|---|---|---|
| `release_distance_m` | 必須、有限数、D>0。未指定を0.30へ補完しない | 距離による補正が0になる2点間距離（m） |
| `event_window_frames` | 必須、出力frame単位の非負整数。bool/小数/stringを暗黙int変換しない。未指定を10へ補完しない | Event前後の補正フレーム数（出力frame、0=Eventのみ） |

「補正が0になる距離」だけではtime項が残ることを誤解するため「距離による」を付ける。
`distance_weight`等は生成パラメーターから計算する座標補正率で、post.jsonにIKコストを追加しない。

### F.2 version移行方針（決定済み）

| 方式 | 評価 |
|---|---|
| schemaを上げ、旧版も明示分岐 | 当初の推奨。ユーザーは旧方式廃止を選択したため不採用 |
| schemaを上げ、旧方式を廃止 | **採用**。旧specは移行要求エラー、新方式だけを実行 |
| 新field有無で切替 | 片方の欠落/typo/既定値で方式が変わりやすく非推奨 |
| generator_versionを追加 | 複数processor化では有用。ただし現状はschemaとversionの二重管理になるため保留 |
| 新方式をdefaultにして旧fieldへ互換値を補う | 旧Eventベクトル補間と新方式は一般に等価にならない。旧結果の黙った変更を避けられない |

**決定済み:** 新post specは2.0とし、1.1の旧アルゴリズムを廃止する。
2.0ではD/Nを必須指定にする。generatorは`relative_contact`だけを受理し、`clap`をaliasとして残さない。
旧schema 1.1や`generator: "clap"`に対し、schema 2.0・relative_contact・D/Nの明示指定への移行を求めるエラーを出す。
旧1.1にD/Nを付けただけでも実行しない。未指定・未知versionも明示エラー。
generatorを必須とし、方式を明示する。未知fieldは従来どおり一律拒否しないが、必須項目欠落はエラー。旧1.1へD/Nを足しただけでは実行できない。

Post spec 2.0（実装済み）とCommon target NPZ schema 2.0（既存）は別のversion体系。
Target配列形式を変更しないため、Relative Contact改修だけでNPZ schemaを上げる必要はない。
既存post.jsonは自動書換えしない。利用者がD/Nを選び、versionとgeneratorを明示的に移行する。
旧方式との数値互換や旧specの再実行は維持しない。schemaだけの変更で旧結果を再現できるとは案内しない。
保存済みMain/Primary/Post motionの読取・Viewerを禁止する変更ではなく、新Post生成の入力契約を変える設計である。
既存の`<post_id>_spec.json`、Config summaryに方式/version/D/N/ratio規則等を残し、再現性を確保する。
APIのRetryは現在Main配下のpost.jsonを再snapshotするため、保存済みspecを自動使用する再現実行ではない。
完全再現の導線は将来別途定義する。

### F.3 post.jsonの例（現行コード対応）

以下は出力frame単位の窓、D>0、端点ゼロ、ratio補間という確定仕様に基づく例。
`docs/examples/post.json`も同じschemaへ更新。workspaceはユーザー指定ファイルだけを変更する。

```json
{
  "schema_version": "2.0",
  "generator": "relative_contact",
  "frame_space": "output",
  "start_frame": 80,
  "end_frame": 140,
  "first_ratio": 0.5,
  "release_distance_m": 0.30,
  "event_window_frames": 10,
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
  "events": [{"frame": 100}, {"frame": 102}],
  "debug_csv": true
}
```

Event overrideは既存の`{"frame":102,"first_ratio":0.8}`を引き続き受理する設計とし、
新しいEvent fieldやgroupingは追加しない。JSONのrootをpipeline配列に変えることも今回は提案範囲外。

## G. Future Post Architecture（将来構想）

```text
Main motion + time/Robot metadata（immutable）
    ↓ Post orchestration
    ├─ Shared kinematics（必要なBody/pointだけ、同一motion revisionで共有）
    ├─ Relative Contact ──────────────┐
    ├─ External Hand Trajectory ─────┤ generic position targets
    └─ Ground Contact / Foot Flat ───┘
                 ↓ 明示的な競合検証・合成 + Config重み解決
             target.npz → Common IK → motion
                                     ↓ optional Motion Smoothing
                                最終FK・残差検証 → 保存/Viewer

別の将来経路: Main motion → Motion Smoothing → 保存（IKなし）
```

これは将来の責務図。全processorが既に実装済み、常に同時実行、またはこの順序が確定したという意味ではない。
前段でmotionを平滑化してからTargetを作る方式もあり、選択時は元軌道を明示し、FKを無効化/再計算する。

### External Hand Trajectory

- 候補モジュール`post_external_hand.py`。frame/時刻と左右Hand XYZを読み、Robotの指定点に対するWorld Targetへ変換。
- Relative ContactのEvent距離やratioの意味は共有しない。
- 未決定: 外部機器座標→Robot Worldの較正、単位、軸/左右、時刻同期、FPS/補間、欠損・外れ値、
  計測点とBody-local点の対応、較正の保存、root移動の扱い。
- XYZが揃えば既存BodyPointPositionTaskへ渡せる。欠測frameだけ拘束OFFにしたい場合は
  現行の固定重みでは表せず、mask契約を先に設計する。NaN埋めは禁止。
- Relative Contactと同一点に出力する場合、どちらの軌道を基準にするか/優先するかを明示。
  単に別名のpointを付けて衝突を隠さない。

### Foot Flat Extension

- 候補モジュール`post_foot_contact.py`。接地区間を拡張しHeel/Toe/sole等の接地Targetを組み立てる。
- 現行Ground Contactは4点へ共通Z移動を加えるので足の傾きを変えない。
  Flat Extensionは区間だけでなく足底姿勢・点間高さ・遷移の定義も必要な別機能。
- 未決定: 前後に延ばす量、接地判定、床面、toe-off/heel-strike、片足/両足、足底剛体形状と到達可能性、
  足の位置・姿勢・rootの変更範囲、既存Ground Contactとの優先順位。
- 同一FootキーのTargetは一つの所有者/明示合成へ集約し、同じキーを二重登録しない。
  常時Target座標を作るだけなら現在の境界を利用可能。接地区間限定の有効化は別途interface設計が必要。
- PostへMainのGlobal Contact Anchoringをそのまま接続しないという保留事項は継続。

### Motion Smoothing

- 候補モジュール`post_motion_smoothing.py`。MainまたはPost motionを入力し、新しいmotionを返す。
  Position Target generatorに変換することを必須にしない。
- 未決定: 関節角の周期/unwrap、root translation、SO(3)/quaternion補間、フィルターの種類、
  時間遅れ、窓端、変更禁止成分、joint/速度/加速度限界、接触点維持、処理順。
- IK後に適用すればEvent接触・接地・collisionを崩し得る。最終motionで再FKし残差を測る。
  再IKが必要かは別途決め、単なる平滑化を制約充足済みと扱わない。
- フレーム数/順序/FPS/source対応を維持する案を推奨。再サンプリングは別の明示仕様にする。

### 共通化するもの / 独立させるもの

共通: Robot identity、時間対応、m/World/Body-local契約、canonical point定義、
target合成の検証、Config重み解決、成果物の来歴と最終残差。
独立: Event解析・距離/time計算、外部機器読取/較正、足接地区間解析、motion平滑化の手法。
共通化は上記の受渡しまでとし、一つのprocessor class/interfaceで無理に統一しない。
将来のprocessorリスト・順序・設定ファイル書式は未決定。

## H. Performance Considerations

**現行確認:** `build_post_target()`はmodel/MjDataを作り、F frameのループで各1回
`mj_forward()`を呼び、同時にmapping quaternion、Pelvis、足8点、first/secondを得る。
Ground ContactとRelative Contactが別々に全frame FKする構造にはなっていない。
Common IKの反復中のFKは姿勢が変わるため別であり、このキャッシュで置換できない。

**今回の最小構成（実装済み）:** FKループはpost_target.pyに残し、
専用Relative ContactモジュールへP1/P2・時間軸を配列で渡す。
N/D/ratioの変更だけなら追加の全frame FKは不要。新アルゴリズムはnumpy配列上で計算する。
time最大値は最寄りEvent距離と等価なので、ソート済みEventのsearchsorted/前後走査で計算できる。
F×Event数の巨大なdense配列を作らず、O(F log E)またはO(F+E)を目安にする。
ratioのEvent間scalar補間も同じsorted timelineを使える。

**将来的に望ましい構成:** 利用Body/pointを先に集め、`post_kinematics.py`等が
一回のFKから必要なWorld transform・point XYZを生成する。
同じ元motion/model/点定義/時間軸の結果だけを共有し、motionが変わったら無効化する。
全Body×全frameの姿勢を無条件に永続保存せず、要求点だけの配列またはchunk計算を検討。
キャッシュキーにはMain内容、Robot asset、local point、時間対応を含め、job間の取り違えを防ぐ。
キャッシュ形式・永続化・モジュール名は未決定であり、Relative Contact分離のための必須先行作業にはしない。

## I. Debug / Test Strategy

### I.1 保存情報（実装済みと将来候補）

通常は要約を保存し、詳細CSVは`debug_csv=true`時だけ保存する。

| 区分 | 情報 / 方針 |
|---|---|
| 常時保存 | 現行のConfig/spec snapshot、Target NPZ（Q1/Q2を含む）、motion/PKL、既存時間対応。新規の大型CSVは必須にしない |
| summary / metadata | 正規generator名と元alias、spec/algorithm version、D/Nと単位、境界規則、ratio規則、入力Main/Robot識別、requested→resolved Event、effective ratio、EventのTarget gap、最大補正量、補正frame数、境界ジャンプ診断。既存summaryを拡張する候補 |
| debug時のみ: scalar表 | frame、source_frame、nearest_event_frame、frame_distance_to_event、point_distance_m、distance_weight、time_weight、final_weight、effective_first_ratio、inside_interval |
| debug時のみ: point表 | frame、entity(first/second)、body、point、original XYZ、full correction XYZ、final correction XYZ、target XYZ。既存2行/frameのCSV形式を拡張する候補 |
| 不要 / 非推奨 | Wind-up候補、separation peak、Event距離差分、全Eventのweight行列、入力World点から再計算できるfull correction等の常時重複保存 |

scalar表とpoint表は論理的に分ける。最小実装では既存`*_targets.csv`内でscalar値を繰り返す方法もあり、
別ファイルに分けるならAPIのoptional artifact listと公開処理を更新する必要がある。
今回の実装は既存`*_targets.csv`の2行/frame形式にscalar列を繰り返す。
列はframe/source_frame/entity/body/point、original/correction/target XYZに加え、
nearest_event_frame、frame_distance_to_event、point_distance_m、distance_weight、time_weight、
final_weight、first_ratio、inside_interval、full_correction XYZ。
component weightは区間mask前、final_weightだけがmask後。区間外でもcomponentが正になり得る。
等距離tieは小さいoutput indexを表示する。
常時summaryはversion/generator/D/N/単位/境界・ratio規則/点定義/Event requested・resolved/ratio・接触座標・補正を保存。
`diagnostics`にframe_count、corrected_frame_count、max_point_distance_m、max_correction_m、max_final_weight、
start_boundary_step_m、end_boundary_step_mを保存。境界stepは相対補正量の跳びを表し、元運動の移動量は含まない。
最終IK残差の独立保存は将来候補。
debugでのtie選択はmax計算結果を変えず、ratio補間の選択規則とも混同しない。

生成Targetの残差と最終IK結果の接触距離は別に測る。
将来smoothingを入れたらその後の残差を最終値として記録する。
現行run_postはsolverの全診断を独立した検証成果物へ保存していないので、
この将来の最終残差保存を実装済みとは扱わない。

### I.2 Post統合テスト（実装済み）

`server/retarget/test_post_target.py`には次がある。

- `test_first_ratio_contact_position`: 0/0.5/1の接触位置。
- `test_event_ratio_can_override_default`: Event ratio上書き。
- `test_source_frames_resolve_to_sampled_output`: source→output対応。
- `test_geom_point_uses_its_own_rotated_local_frame`: GEOM独自local回転とLink点。
- `test_default_post_position_weight_is_100_on_all_axes`: Config XYZ既定値。
- `test_legacy_post_generation_for_g1_and_k1`: 旧Main targetから新式10点生成、Common IK preparation→solve→motion/PKL保存、debug有無、Robot不整合等。
- `test_existing_v12_main_generates_v2_post_and_prepares_ten_points`: 代表Main入力を変更しない生成、
  raw GCP fallback、ground設定変更の接触Targetからの独立性。

`test_post_relative_contact.py`に数式と移行拒否の9テストを追加。
N=0/1/3/10、絶対距離、max、Event/近接/連続、端点、ratio/current-frame補正、
時間変化する剛体変換、source mapping/collision、必須型検証を含む。
統合テストは既存Mainの4656frame生成とG1/K1の5frame Post実行を一時ディレクトリで検証。
Main入力と利用者specはテストで書き換えない。

2026-10-13検証: `unittest discover -s server/retarget -p 'test_post*.py'`は16件成功。
`test_position_targets.py`は3件、`test_special_coordinate_targets.py`は2件成功。
`test_main_target.py`は3件成功、代表Primaryデータ未配置の1件をskip。
`git diff --check`も成功。利用者の4656frame全体のIK再生成とViewerでの動作確認は未実施。

### I.3 詳細テスト観点（計画一覧。実行済みはI.2で区別）

下表のtest名は候補。数値比較には適切な浮動小数許容差を使う。
端点ゼロ、D=0エラー、ratio線形補間、N出力frame単位はユーザー回答で確定済み。

| テスト名候補 | 入力 / 期待値 |
|---|---|
| `test_time_window_zero` | N=0、Δf=0→1、1→0（前後両方向） |
| `test_time_window_one` | N=1、Δf=0,1,2→1,0.5,0 |
| `test_time_window_three` | N=3、Δf=0..4→1,0.75,0.5,0.25,0 |
| `test_time_window_from_spec` | post.json N=10を解析しΔf=1→10/11、10→1/11、11→0。N=3へ変えて結果も変化 |
| `test_distance_absolute_linear_release` | D=.30、d=0,.05,.06,.15,.30,.31→1,5/6,.8,.5,0,0 |
| `test_distance_does_not_use_event_baseline` | Event距離だけ変えて現在d=.06を保つとw_d=.8のまま |
| `test_final_weight_is_max` | (time,distance)=(0,.9),(.75,0),(.6,.8),(0,0)→.9,.75,.8,0 |
| `test_event_is_full_contact_target` | Eventでd>=Dでもw=1、Q1=Q2=C。IKの残差0とは区別 |
| `test_close_events_keep_middle_weight` | e=100,102、N=10、w_d101=.8→w101=10/11、両Event=1 |
| `test_consecutive_events_all_full` | e=100,101,102→3frameとも1。grouping不要 |
| `test_near_points_keep_distance_correction` | 時間窓外、d=.05/D=.30→w=5/6、Target gap=.05/6 |
| `test_fast_separation_retains_time_weight` | N=10、Event直後d>=D→w=10/11。N=0の場合は0 |
| `test_far_and_late_has_zero_correction` | d>=Dかつnearest Event距離>=N+1→w=0、Q=P |
| `test_interval_mask` | 区間外でw_d>0/w_t>0でもw=0。start/end自身も0 |
| `test_interval_boundary_jump_is_reported` | 境界直内でwが高いfixtureで診断を確認。無断のフェードを加えない |
| `test_full_correction_ratio_extremes` | P1=(0,0,0),P2=(1,0,0)、r=0/.5/1→C=(1,0,0)/(.5,0,0)/(0,0,0) |
| `test_partial_correction_ratio` | 上記にw=.5：r=.5ならQ1=(.25,0,0),Q2=(.75,0,0)。全ratioでgap=(1−w)d |
| `test_event_ratio_override_and_between` | default=.5、e100 override=.2、e102 override=.8→Event値を保持、r101=.5、前後は端Event値。override=0も有効 |
| `test_framewise_correction_uses_current_points` | P2−P1の方向がEvent間で変わるfixture。補正がそのframeの相対ベクトルに平行で、旧Event補正補間ではない |
| `test_global_translation_equivariance` | frameごとに異なる共通T：d/w/Δ不変、Q'=Q+T |
| `test_global_rotation_equivariance` | frameごとに異なる共通R(+T)：d/w不変、Δ'=RΔ、Q'=RQ+T |
| `test_link_and_geom_contact_points` | Link origin/nonzero、回転したGEOM origin/nonzero、混在。FK worldと直接計算が一致 |
| `test_source_output_mapping_preserved` | source=[0,3.333333,6.666667,10,...]でe10→output3。output2/4は時間窓のΔ=1 |
| `test_source_event_collisions_rejected` | source指定が同じoutputへ解決された2Eventを拒否。連続source frameでも勝手に統合しない |
| `test_event_validation` | 空Event、範囲外、start>=end、strict端点Event、重複outputを拒否。unsorted Eventは時系列へ整列 |
| `test_new_parameter_validation` | N<0/小数/bool/文字列、D=NaN/Inf/負数/0、ratio範囲外を拒否 |
| `test_legacy_v11_requires_migration` | 1.1を旧方式で実行せず、2.0・relative_contact・D/Nへの移行要求エラー。入力ファイルは書き換えない |
| `test_new_schema_is_explicit` | 2.0で新方式。未知version、D/N欠落、1.1にD/Nを追加しただけのspecを拒否 |
| `test_clap_generator_requires_migration` | 2.0でもclapを拒否。relative_contactへ変更する移行案内 |
| `test_debug_csv_only_when_enabled` | falseでは詳細CSVなし、trueで詳細CSVあり。両方で通常summaryを保存 |
| `test_generic_ik_consumes_new_targets` | G1/K1でcanonical10点と重みを生成、既存preparation/BodyPointPositionTaskで読める。Common IKコード差分なし |
| `test_zero_correction_is_not_disabled_task` | 区間外Q=Pだが非ゼロConfig costならtaskは存在。IK cost全軸0ならsolve対象から除外 |
| `test_post_inputs_unchanged` | 一時出力でMain motion/target/config/spec、fallback Primaryのhash不変を確認 |
| `test_ground_contact_independent` | D/N変更でFoot Target不変、GCP設定変更でRelative Contact Target不変 |
| `test_conflicting_target_keys_rejected` | Footキー再利用/processor重複を黙って上書きしない |
| `test_shared_fk_and_time_weight_scaling` | source FKの呼出回数Fを維持、processor数で倍増しない。大きいF/Eでdense F×E作業配列なし |

新方式のtarget-only unit testsを先に置き、次に既存preparationとの統合、最後に短いIK結果を検証する。
IK結果は有限値・残差・制限・timelineを測り、目標の厳密一致を根拠なく期待しない。

## J. 今回の変更規模と将来候補

| 区分 | ファイル / 範囲 |
|---|---|
| 新規（実装済み） | `server/retarget/post_relative_contact.py`、数式と解析用の`test_post_relative_contact.py` |
| 変更済み | `server/retarget/post_target.py`（解析/生成委譲、FK維持、summary）、`test_post_target.py`（import移動/新方式統合/移行拒否）。旧spec fixturesを使う生成テストは新specへ明示更新 |
| 必要な場合のみ | `post_retarget.py`（summary/weight受渡しの変更時）、`server/api/retarget_run_api.py`（新debugファイル公開・validation拡張時）、対応API tests |
| 更新済み文書/例 | 本書、`special-coordinate-processing.md`、`docs/examples/post.json` |
| 原則変更不要 | `position_targets.py`、`main_prepare.py`、`ik_solver.py`、`special_coordinate_targets.py`、Common target schema、Main/Primary処理、Robot assets、motion保存形式 |
| UI | 今回不要。将来D/N編集UIを作る場合だけ`app/retarget/index.html`等を別スコープで変更 |
| 将来候補 | `post_external_hand.py`、`post_foot_contact.py`、`post_motion_smoothing.py`、必要になれば`post_kinematics.py`と各テスト |
| 削除済みロジック | 旧Event補正ベクトル補間とその専用テスト。ファイル削除はなし |
| データ変更 | 指定されたMain配下のpost.jsonだけを2.0へ移行。既存Main/Post/Primary成果物とGit状態は保持。自動一括移行なし |

最小改修はgenerator分離と座標計算・schema移行validation・テストに限定する。
将来processor群や共有FK基盤を同時に実装する大規模リファクタリングにはしない。

## K. Open Questions / Maintenance Rule

今回の10項目は冒頭表のとおり確定済み。残る事項:

1. 最終IK残差の独立保存方法（詳細CSV/summaryの今回の構成はI.1で記録済み）。
2. 境界ジャンプの診断表示とUI文言。端点ゼロという処理規則は確定済み。
3. 将来的な未知field全般の厳密さ。現状はgenerator明示必須・未知field一律拒否なし。
4. 将来のprocessor競合/順序、外部軌道較正、Foot Flat仕様、smoothing方式、
   motionを変更した場合のFK invalidation、時間依存task有効化は各機能の設計時に決める。

2026-10-13の実装依頼により新方式を実装。新式の数値・統合テストと旧spec/clapの移行拒否を検証する。
旧v1.1の計算結果を再現する互換実行は実装しない。

**Maintenance:** 今後Postを変更・追加するときは本書→共通座標処理仕様→IK Target Interfaceの順に確認し、
対象を前処理/Common IK/後処理のどこか明示する。設計変更を同時に記録し、Bの実装状況表、
影響する現行契約、Iの検証計画を更新する。計画を実装済みに書き換えるのは実行経路と検証が揃ってから。
この手順のために今回AGENTS.mdを編集したり、別の重複仕様書を作ったりはしない。


### Error reference values (2026-11-04)

Post uses the Common IK error normalization described in [IK Target Interface](ik-target-interface.md#error-reference-normalization-implemented-2026-11-04). Each Post Config stores its own distance_mm/angle_deg, defaulting to 10 mm/1 deg when absent. Relative-contact and Ground Contact targets are unchanged.
