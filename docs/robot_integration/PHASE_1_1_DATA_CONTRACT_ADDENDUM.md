# Phase 1-1 追加調査：ロボット定義・Config・承認済みOffsetのデータ契約

調査日：2026-12-16。対象：`C:/works/MEVA_Cloud_Dev`、dev、HEAD `878417c1444c4dd427b2d454a0481b5ab41ff4db`。

本書は現行コードと保存データの分析であり、新しい仕様の決定ではない。既存の `PHASE_1_1_CURRENT_SPEC.md` を変更せず追加した。コード、設定、モデル、workspaceデータは変更していない。Phase 1-2、2、3には着手していない。以下のパス・行番号は調査時点のリポジトリルート基準。

## 1. まず簡単に

**`approved_offsets.json` は重要だが、これだけではロボットを登録できない。** 役割は「MEVAの部位とロボットBodyの向きの違いを補正する、承認済みの回転データ」である。位置のずれや骨の長さを格納するファイルではない。

| データ | 決めること | 主な作成元 |
|---|---|---|
| MJCF/XMLと参照メッシュ | 形状、関節、Body座標系、可動範囲 | ロボットモデル |
| `manifest.json` | モデルの選択、初期姿勢、ロボットの主軸・副軸、足裏などの意味 | 登録時のロボット定義 |
| Config | MEVAのどの部位をどのBodyに対応させるか、姿勢の拘束方法・重み | リターゲットUI／保存設定 |
| `approved_offsets.json` | 上記の対応で必要な回転補正と、その計算条件・承認対象 | Offset生成処理＋承認工程 |

**中身の定義は既にコードに存在する。** ただし、単一のJSON Schemaとして一括検証する構造ではなく、Registry、モデルのコンパイル、Offset読込、IKタスク生成に分散している。「保存されている項目」と「実行時に必須・検証対象となる項目」は一致しない。

特に、`details` 内の `robot_long_axis_link_local` はaxisモードで実行に使われる。単なる説明欄として省略できない。根拠：`server/retarget/mapping_tasks.py:305`、`MappingTaskSet.__init__`。

## 2. ファイルの所在と責任の境界

| 対象 | G1 | K1 |
|---|---|---|
| Manifest | `server/robots/unitree/g1/manifest.json` | `server/robots/booster/k1/manifest.json` |
| 使用Variant | `g1_29dof` | `k1_22dof` |
| 承認Offset | `server/robots/unitree/g1/retarget_assets/meva/approved_offsets.json` | `server/robots/booster/k1/retarget_assets/meva/approved_offsets.json` |
| Offset形式 | schema `2.1`、基本対応14組＋追加対応2組 | schema `2.1`、基本対応12組 |

共通カタログは `server/robots/robots.json`。標準Configの既定保存先は `server/retarget_assets/configs/<source>/<manufacturer>/<variant>/`、個人Configは `workspace/users/local_user/retarget_configs/...`、共有Configは `workspace/workspaces/<workspace-id>/retarget_assets/configs/...`。環境変数 `MEVA_RETARGET_ASSETS_ROOT` による標準保存先の変更がある。根拠：`server/retarget_config_store.py:107`、`xenoma_assets_root`、`:122`、`config_directory`。

今回のファイル列挙では、リポジトリ内の標準ConfigはG1のPrimary/Mainが存在する。K1の承認Offsetが存在することと、K1の標準Configが同じ場所に存在することは別である。個人のworkspace内Configを新規作成・変更して補っていない。

## 3. Manifestのデータ定義

### 3.1 登録・モデル選択

根拠：`server/robot_registry.py:153` `_read_object`、`:369` `_validate_manifest`、`:513` `load_registry`。表中の「必須」はその検証層で要求されるものを指す。

| 項目 | 型・値 | 意味／検証 |
|---|---|---|
| `schema_version` | string、`1.0` | 対応版を検証 |
| `manufacturer.id` / `robot.id` | string | カタログのIDと一致 |
| `variants` | 非空array | 機種バリエーションの一覧 |
| `variants[].id` | 安全な識別子string | 重複不可。全RegistryでもVariant IDが一意 |
| `.name` | 非空string | 表示名 |
| `.dof` | 正のinteger、bool不可 | コンパイル後の出力関節数とも照合 |
| `.enabled` | bool | 選択可否。無効VariantもManifest検証対象 |
| `.model.format` | `mjcf` / `urdf` | MuJoCoに読み込ませる形式 |
| `.model.file` | 相対パスstring | ロボットディレクトリ配下の既存ファイル |
| `.source.urdf` | 任意の相対パスstring | 宣言すれば存在確認が必要。実行モデルがMJCFでも同じ |
| `.initial_pose` | object | 省略時 `model_default`。`type:keyframe` なら `name` が必要 |
| `.root_body` | string | コンパイル済みモデルのBodyに存在すること |
| `.floating_base` | bool | ロボットの基底についての設定値 |
| `.output_joint_order` | `model_hinge_order` または非空string array | 既定はモデル内hinge順。明示配列は存在・重複とDOFを検証 |
| `.retargeting` / `.ui` | 任意object | 運動学上の意味／表示設定 |
| `.retarget_assets` | 任意object | 承認済みMEVA Offsetへの参照 |

モデルの実体検証は `server/retarget/robot_runtime_definition.py:430` `load_robot_runtime_definition`。`_initial_data`（`:198`）はmodel_defaultまたは指定keyframeをセットして `mj_forward` を行う。JSONの構造検証だけでは、Body名・関節名・keyframeの実在は確定しない。

### 3.2 ロボットの意味付けと座標・単位

以下の項目は `variants[].retargeting` 配下。位置はBodyローカルXYZ、m。方向ベクトルは無次元で、長さを正規化する。

| 項目 | 型・意味 | 規則 |
|---|---|---|
| `target_geometry.<body>.type` | `body_to_body` / `local_vector` | Bodyの主軸を決める方法 |
| `.distal_body` | string | body_to_bodyで先端側のBody。自身と同一不可 |
| `.vector` | number[3] | local_vectorのBodyローカル方向。有限・非ゼロ |
| `terminal_semantics.<body>.primary` | number[3] | 意味を持つ主軸。有限・非ゼロ |
| `.secondary` | 任意number[3] | 回り込み方向も決める副軸。主軸と平行不可 |
| `.secondary_name` | string | 副軸がある場合必須。例 `palm_normal`、`sole_outward_normal`、`face_forward` |
| `landmarks.pelvis_reference.body` | string | MEVA Pelvisに対応するロボット側基準点のBody |
| `.local_position` | number[3]、m | Body原点からの位置。省略時 `[0,0,0]` |
| `foot_contacts.robot_foot_to_ground_offset_m` | 有限number ≥ 0、m | 足の基準から地面までの距離 |
| `foot_contacts.left/right.body` | string | 左右の足Body |
| `.support_points` | 4要素array | 各要素 `name` と `local_position:number[3]`。名前は側ごとに一意 |
| `.generation_method` / `.source_geom` | 保存データの補助情報 | 上記支持点の検証では生成方法の再実行や由来の正しさまでは確認しない |

根拠：`robot_runtime_definition.py:174` `_unit_vector`、`:222` `_orientation_definitions`、`:313` `_validate_foot_contacts`、`:387` `_pelvis_reference_definition`。

`body_to_body` の主軸は初期姿勢で `normalize(R_bodyᵀ × (p_distal − p_body))`。その後 `terminal_semantics` が同じBodyにあれば、主軸・副軸の定義を置き換える。landmarks自体がない旧定義ではroot Body原点がPelvis基準点になる。landmarksを宣言した場合にはpelvis_referenceが必要。

手・足などの副軸の意味は任意のラベルではない。Full Offset生成時にはMEVA側の `secondary_name` と一致することを要求する。足の旧 `sole_up_normal` に限り互換処理がある。根拠：`server/retarget/check_offsets.py:787` `build_terminal_semantic_offset`、特に`:829`。

### 3.3 表示設定と承認Offset参照

`ui.skeleton.parts[]` は一意の `role` と `pattern` を持つ。検証されるpatternは `surface`（anchors 3点以上）、`segment`（2点以上）、`circle`（body、local_center、direction_local、正のradius_m）、`triangle`（body、local_points 3点）、`semantic_axis`（body、正のlength_m）、`support`（side=left/right）。位置・半径・長さはm、方向は無次元。triangleは主軸・副軸の両方、semantic_axisは主軸のみの意味定義に対応する。`hide_parent_edges` はBody名の配列。

根拠：`server/robot_registry.py:205` `_validate_skeleton_ui`、`:276` `_validate_skeleton_semantics`。型検証と全参照Bodyの実在検証は区別する。uiの全項目をこの関数が厳密検証しているわけではない。

`retarget_assets.meva_offsets` の定義（`server/robot_registry.py:330` `_validate_retarget_assets`）：

| 項目 | 規則 |
|---|---|
| `policy` | `approved` または `none`。noneに追加項目は不可 |
| `path` | approvedの場合、ロボットディレクトリ配下の既存ファイル |
| `sha256` | 小文字16進64文字 |
| `hash_algorithm` | `raw-sha256-v1` または `canonical-json-sha256-v1`。省略時raw |

参照定義を省略することはRegistryでは受け入れるが、通常IKのOffset読込では未承認としてエラーになる。`none` は恒等回転を返す特別な方針であり、G1/K1はどちらもapprovedを使用している。

## 4. Configのデータ契約

### 4.1 Mappingを決める項目

| 項目 | 型・単位 | 実際の意味 |
|---|---|---|
| `robot.manufacturer/model/variant` | string | Registryで固定ロボット定義を解決する識別情報 |
| `mappings` | array of object | MEVA→Bodyの対応一覧 |
| `mappings[].source_segment` | string | MEVA部位名。必要な入力Quaternion列にも関係する |
| `.target_link` | string | **関節名ではなくMuJoCo Body名** |
| `.orientation_mode` | `full` / `axis` | 省略時full。fullは回転全体、axisは主軸方向を合わせる |
| `.orientation_weight` | number | 姿勢タスクの重み。回転角や単位変換値ではない |
| `.position_weight` | number | 位置タスクの重み。Primaryではrootの設定で上書きされる場合がある |
| `world_alignment.offset_quaternion_wxyz` | number[4] | 全体に左から掛ける回転。Body別Offsetとは別 |
| `root.position_mode` / `.position_cost` | string / number | root位置の扱いと重み。空Configの既定はkeep_robot_initial／100 |

根拠：`server/retarget/robot_runtime_definition.py:82` `validate_config`、`server/retarget/mapping_tasks.py:259` `MappingTaskSet`、`:331` `resolve_targets`、`server/retarget/primary_prepare.py:201`、`server/api/retarget_config_api.py:230` `_blank_primary_config`。

axisにはロボット主軸が必要。Hand/Footをfullで対応させる場合は副軸が必要。K1の手に副軸がないからといって、任意の手full対応が承認されているわけではない。現在のK1承認対応はForearm→hand_linkをaxisで使用している。

`Thoracic2+LumberSpine` はコード上の複合部位名で、姿勢は両部位のQuaternionのSLERP（0.5）で算出する。文字列の綴りも契約に含まれる。根拠：`mapping_tasks.py:122` `segq`。対応名の変更は表示名だけの変更とは限らない。

### 4.2 調整値・保存管理・実行時情報

以下はOffsetとは独立したConfigの主な設定群。表はロボット登録・Offsetとの境界を説明するものであり、Main/Post全機能の全末端パラメータ仕様を置き換えるものではない。

| 設定群 | 内容と単位／生成元 |
|---|---|
| `solver` | name、dt_s（秒）、damping、反復上限、convergence_joint_delta_deg（度）、連続収束回数。空Config既定値は `_blank_primary_config`:263 |
| `error_reference` | distance_mmとangle_deg。省略時10 mm／1度、有限かつ正。`server/retarget/error_reference.py:6` `reference_values` |
| `analytic_joint_target` | gain、joint_weights（関節名→有限非負数）。実在関節を検証。`robot_runtime_definition.py:149`付近 |
| `joint_limit_avoidance` | enabled、enforce_hard_xml_limits、default／overrides。zoneは百分率、costは重み。空Config`:257` |
| `temporal_regularization` | enabled、cost。前後フレームの姿勢調整。Offset fingerprintに含まない |
| `interframe_joint_velocity_limit` | enabled、default_rad_s、関節別overrides。角速度rad/s |
| `interframe_joint_acceleration_limit` | enabled、default_rad_s2、weight_at_2x_limit、overrides。角加速度rad/s² |
| `spatial_constraints` | pelvis_foot_direction等の有効化・重み |
| `self_collision_avoidance` | enabled、mode、selected_pairs、damping。limit_zone_m／penetration_scale_mはm |
| 足・接地関連 | ロボット固定値とConfig調整値がある。旧ground_contact_estimationの正規化経路も存在。`server/api/retarget_config_api.py:903`以降 |
| `output` | root_rot_order等。実行時既定はxyzw。Offsetのwxyzと混同しない |

保存Configはschema `1.0`。`name`、`retarget_stage` と、`config_id/display_name/scope/owner_id/target_robot/version/created_by/source_config_id/created_at/updated_at/status/standard_key` を保存管理に使用する。日時はUTC ISO文字列、versionは更新時加算、scopeはxenoma_standard/personal/workspace。根拠：`server/retarget_config_store.py:298` `_with_metadata`。

保存時 `normalized_shared_config`（`:336`）はCapsule、source、frame_range、sampling、offsets、Run由来の項目、モデルパス・初期姿勢等を除く。実行時 `runtime_config`（`:391`）が現在のCapsuleのsource・フレーム範囲・sampling・出力先を追加する。**保存処理は未知の項目を全て拒否する厳密なスキーマではない。** robot内の全項目を識別子だけに絞り込むわけでもない。

固定ロボット定義は現行Registryが正となる。`server/robot_registry.py:622` `apply_variant_to_runtime_config`、`robot_runtime_definition.py:550` `load_robot_runtime_definition_for_config`。古いConfigにモデル情報が残っていても、それを現行Manifestと同等の独立した定義元として扱わない。

Mainの対応パラメータ上書きはsource_segmentとtarget_linkを保持し、それ以外を上書きする。したがってorientation_mode変更も承認Offsetの対応範囲に制約される。根拠：`retarget_config_store.py:421` `overlay_main_mapping_parameters`。

## 5. approved_offsets.jsonの項目定義

根拠：`server/retarget/check_offsets.py:1601` `compute_offsets`の出力、`:1278` `load_approved_offsets`、G1/K1の保存ファイル。

| 項目 | 型・意味 | 通常IK読込時の扱い |
|---|---|---|
| `schema_version` | string、現行生成値 `2.1` | この読込関数では版の一致を直接検証しない |
| `algorithm` | string、`geometry-v4.0-orientation-capabilities` | 実装の定数と一致必須 |
| `meva_canonical_geometry_version` | string | トップレベルは説明用。fingerprint内の同名項目を検証 |
| `meva_canonical_geometry_sha256` | string | 同上 |
| `robot_mjcf` | string | 生成元モデルの記録。実行時モデルはRegistryから解決 |
| `fingerprint` | object | 算出条件の照合情報。必須 |
| `offsets_wxyz_by_link` | object：Body名→number[4] | 承認基本対応の補正Quaternion。使用分を正規化 |
| `details` | object：Body名→object | 生成根拠。axis用主軸も含むため、実行データとしての役割がある |
| `mapping_offset_variants` | 任意array | 基本対応以外の承認されたsource/target/modeの組と補正値 |

### 5.1 fingerprint

| 項目 | 意味 |
|---|---|
| `algorithm_version` | Offset生成アルゴリズム版 |
| `meva_canonical_geometry_version` / `_sha256` | 固定MEVA部位方向表・終端意味の版とハッシュ |
| `mjcf_hash_algorithm` / `mjcf_sha256` | 現行はcanonical-text-sha256-v1によるルートモデルファイルのハッシュ |
| `robot_retargeting_sha256` | Manifestのretargetingオブジェクトをキー整列・コンパクトJSON化してSHA256 |
| `mappings` | source_segment、target_link、orientation_modeの配列。重みを含めない |

根拠：`check_offsets.py:1159` `mapping_signature`、`:1180` `offset_fingerprint`。

読込では上記の先頭6個のスカラー項目を照合する。mappingsは配列全体の同一性ではなく、**要求された各(source_segment, target_link, orientation_mode)が承認集合に存在するか**を確認する。部分集合や順番の違いはこの照合だけでは拒否しない。重みを変えてもOffset再生成は要求されない。

Manifestが持つassetのsha256と、asset内部のfingerprintは別の検査である。前者は承認したファイル内容、後者はモデル・意味定義・MEVA方向表との整合性を確認する。JSON意味値ハッシュの実装は `server/ik_contract.py:171` `canonical_json_sha256`、テキストハッシュは `server/content_hash.py:31`。

### 5.2 detailsと追加対応

| detailsの項目 | 型・座標・意味 |
|---|---|
| `source_segment` | string、計算元のMEVA部位 |
| `source_geometry_mode` | string、使用した計算法の記録。semantic_frame、meva_canonical_direction、primary_axis:*等 |
| `source_primary_axis_local` / `source_long_axis_canonical_local` | number[3]、MEVA部位ローカル主軸。計算分岐によりどちらかを使用 |
| `robot_long_axis_link_local` | number[3]、ロボットBodyローカル主軸。axisモードで必須 |
| `source_secondary_axis_local` | number[3]、MEVA部位ローカル副軸。意味フレーム使用時 |
| `robot_secondary_axis_link_local` | number[3]、ロボットBodyローカル副軸。同上 |
| `secondary_axis_semantics` | string、副軸の意味 |
| `uses_bvh_end_site` | bool、現行生成はfalse |
| `offset_quaternion_wxyz` | number[4]、計算結果の記録。通常読込の補正値本体はoffsets_wxyz_by_link |

追加対応の要素は `source_segment/target_link/orientation_mode/offset_wxyz` を持ち、保存例にはdetailsもある。G1には左右UpperLegのfullが追加承認されている。基本対応はaxis。同じ回転値でもmodeの承認は別になる。

`load_approved_offsets` は追加対応のoffset_wxyzを選ぶが、追加対応のdetailsをトップレベルdetailsに差し替えない。Primaryはassetトップレベルdetailsを読む（`primary_prepare.py:134`以降）。現在のG1追加対応はfullなので、その追加対応用axisを必要としない。将来の任意の追加対応にも問題がないとまでは確認できない。

## 6. Offsetの算出方法と適用順序

### 6.1 座標の意味

Quaternion順序は **[w,x,y,z]**、単位は無次元。MEVA世界は+X前、+Y左、+Z上。BVH系からの基準変換はX軸周り+90度（`Q_BVH_TO_MEVA`）。この変換をOffset全てに機械的にもう一度掛けるわけではなく、基準軸・参照方向を作る計算で使用する。

根拠：`check_offsets.py:35`、`:65`、`:181` `normalize_quat`。MEVA方向表は `server/retarget/meva_canonical_geometry.py:16`以降、終端意味は `check_offsets.py:129`以降。ユーザーの個別BVH End Siteから毎回推定する方式ではない。

### 6.2 共通の数式

主軸pと補助方向sから右手系の正規直交フレームを作る。

```text
e0 = normalize(p)
e1 = normalize(s − dot(s,e0) e0)
e2 = normalize(cross(e0,e1))
F  = [e0 e1 e2]   # 列ベクトル

R_offset = F_MEVA × transpose(F_robot)
q_offset = quaternion(R_offset)  # wxyz
```

補助方向が主軸と平行に近い場合は別の参照軸へフォールバックし、最後にe1を再直交化する。根拠：`check_offsets.py:258` `frame_from_primary`。

このR_offsetは、**ロボットBodyローカルの方向を、対応するMEVA部位ローカルの方向に写す回転**である。`R_offset × F_robot = F_MEVA` を満たす。

実行時の順序は次のとおり。

```text
q_target = q_world_alignment × q_MEVA × q_offset

full: q_targetをBodyの目標回転としてIKへ渡す
axis: direction_target = rotate(q_target, robot_long_axis_link_local)
      この主軸の方向をIKで合わせる（主軸回りの回転はこのタスクでは拘束しない）
```

根拠：`server/retarget/mapping_tasks.py:331` `resolve_targets`。Offsetは右から、world_alignmentは左から掛ける。順序を交換すると一般には別の姿勢になる。IK結果の関節角を直接保存しているファイルでもない。

### 6.3 計算分岐

根拠：`check_offsets.py:754` `build_primary_axis_offset`、`:787` `build_terminal_semantic_offset`、`:951` `build_mapping_offset`。

| 条件 | MEVA側 | ロボット側 |
|---|---|---|
| axis | 終端なら固定primary、それ以外は固定canonical方向 | Runtime主軸。主軸回りの基準は参照世界方向から補う |
| full、Head/Hand/Foot | 固定primaryとsecondary | Manifestのprimaryとsecondary。副軸の意味も一致確認 |
| full、非終端でRuntimeに主軸・副軸あり | canonical方向と補助方向 | 明示された主軸・副軸 |
| full、その他 | canonical方向と補助方向 | target_geometryによる軸。未定義ならBodyローカル基底を使う分岐あり |

補助世界方向は通常+X、MEVA主軸が+Xとほぼ平行（内積絶対値>0.85）なら+Z。これを各ローカル座標へ戻してフレームを作る（`:341` `preferred_world_reference`）。主軸だけでは回り込み角が一意でないため、この計算上の規則が必要になる。

**初期姿勢に関する差異：** Runtime主軸のbody_to_bodyはManifest指定初期姿勢を使用する。一方、Offset側の `body_world_pose_qpos0`（`:627`）や `robot_long_axis_local`（`:681`）はモデル既定姿勢を使用する。現在のG1/K1はmodel_defaultだが、任意keyframeを使う新規モデルで両者が常に一致するとは断定できない。

### 6.4 具体例

G1/K1の足full対応に保存されている補正は、おおむね `[0.70710678, -0.70710678, 0, 0]`。X軸周り−90度の回転であり、メートルや角度の配列ではない。MEVA足のprimary（前方）とsecondary（足裏外向き）をロボット側の対応方向へ整合させる結果である。

Quaternion qと−qは同じ回転を表すため、生成結果の比較で単純な文字列一致のみを基準にしていない。

## 7. 生成・承認・読込の規則

```mermaid
flowchart TD
    M[Manifest・モデル] --> R[Runtime定義のコンパイルと検証]
    C[Configの対応一覧] --> R
    R --> G[固定MEVA方向表と主軸・副軸からOffset計算]
    G --> K[セットアップ用キャッシュ]
    K --> A[承認ファイルへコピー・Manifestのハッシュ登録]
    A --> L[通常IKでハッシュと計算条件・対応範囲を検証]
    C --> L
    L --> T[MEVA姿勢に右からOffsetを適用]
    T --> I[fullまたはaxisのIKタスク]
```

`compute_offsets`（`check_offsets.py:1405`）はRegistryとConfigを検証し、空mappingsを拒否する。計算条件のfingerprintが同じキャッシュは再利用する。生成結果はschema2.1の基本対応とdetailsであり、**mapping_offset_variantsをまとめて生成する実装ではない**。

CLI `main`（`:1670`）の `--approve` はキャッシュを承認パスにコピーし、canonical JSON SHA256を表示する。ManifestのSHA256を自動更新する処理はその分岐にない。従って「生成コマンドを走らせただけ」で通常IKに利用可能になるわけではない。本調査ではキャッシュ生成・承認コマンドは実行していない。

通常IKは `load_approved_offsets`（`:1278`）を使用し、force_recomputeを拒否する。承認データ不一致を通常実行中に自動再生成して解消する挙動ではない。

## 8. 検証されること・されないこと

| 確認項目 | 現行コードから確認した範囲 |
|---|---|
| Manifest構造・ファイル | ID、型、存在、対応schema等をRegistryで検証 |
| ロボット実体 | MuJoCoコンパイル、Body・関節・keyframe、出力DOF、主軸・副軸、足支持点等を検証 |
| 承認ファイル内容 | Manifest指定SHA256と一致 |
| 計算条件 | algorithm、固定MEVA方向表、ルートモデル、retargetingのfingerprintを照合 |
| 対応範囲 | source・target・modeの組を承認集合と照合 |
| 回転値 | 使用するQuaternionを有限・非ゼロとして正規化。非単位値を必ず拒否する仕様ではない |
| asset schema_version | この読込関数では直接照合しない |
| detailsと補正値の再計算一致 | 通常読込時は再計算しない。details内の重複Quaternionとの一致検査もない |
| モデルの全依存ファイル | このOffset fingerprintはルートXMLのハッシュ。include先・メッシュを再帰的に全て含めるものではない |
| Configの全未知項目 | 一律拒否ではない。保存時除去・実行時検証が分散 |
| 同一targetへの複数対応 | 承認側では同一(source,target,mode)重複を拒否するが、選択結果はtargetをキーにした辞書。一般の重複targetを安全に合成する契約ではない |

上表の検査範囲はOffset読込経路についての記述であり、システム全体に他の検査が存在しないという意味ではない。

`policy:none` は恒等回転を返すが、axisタスクが必要とするトップレベルdetailsを生成しない。従って「noneを指定すればどのaxis対応でも動く」とは扱えない。根拠：`check_offsets.py:1308`、`mapping_tasks.py:305`。

これらは実装から確認した契約の境界であり、本書では修正や新規仕様を決定していない。

## 9. 読み取り専用の再現確認

`.venv/Scripts/python.exe -B` で現行Registryからモデルをメモリ上に読み込み、承認ファイル内の基本対応と追加対応それぞれについて `build_mapping_offset` を直接呼んだ。`compute_offsets`／CLI／保存APIは呼んでいない。比較は `min(||q_new−q_saved||, ||q_new+q_saved||)` を使用した。

| 対象 | 照合数 | 最大差 |
|---|---:|---:|
| G1 g1_29dof | 16（基本14＋追加2） | 2.220446049250313e-16 |
| K1 k1_22dof | 12（基本12） | 0 |

**確認結果：現在保存されている全28対応のOffsetは、現行生成関数で数値誤差の範囲内に再現できた。** 外観やモーション品質の目視評価、全フレームのIK再実行、未知ロボットへの適用、メーカー配布原本との比較は行っていない。

## 10. 今回の結論と未確認事項

1. Offsetの数式・座標系・順序はコードに定義済みで、G1/K1について保存値を再現できる。
2. 新しいロボットで事前に決める必要があるのは、モデルBody座標系だけでなく、主軸・副軸の意味、MEVAとの対応、full/axisの選択である。STLの形状だけからこれら全てを確定する処理は今回確認したOffset生成経路にはない。
3. Configは対応と実行条件、Manifestはロボット固定情報、承認Offsetはその組合せから得た補正と承認範囲を担う。3つを合わせて読まないと実行可能条件を説明できない。
4. detailsの実行依存、keyframeとqpos0の差、fingerprint対象範囲、追加対応detailsの扱い、全項目の一括スキーマ検証は、一般化する際に確認が必要な境界として残る。変更案や自動登録仕様の決定は本調査の対象外。

既存Phase 1-1レポートのSHA256（追加作業前）：`029fda9e785dada4f53a8d1797e412801a65ae01f036336c769c1b1e80eeb098`。
