# Phase 1-1：新規ロボット登録に必要な現状仕様

調査日：2026-12-16（Asia/Tokyo）  
状態：現行実装の調査報告。仕様変更・改善提案・登録機能の実装は含まない。

## 1. 対象・方法・確認範囲

- 対象：`C:\works\MEVA_Cloud_Dev`、`dev`。
- 基準コミット：`878417c1444c4dd427b2d454a0481b5ab41ff4db`。
- 調査開始時：`git status --short --branch` は `## dev...origin/dev` のみ。未コミット変更なし。
- 現在の作業ツリーを静的解析し、一部の読み取り専用処理を既存Python環境で実行した。GitHubの再取得、安定版の調査・変更、既存ジョブの起動は行っていない。
- 今回の成果物は本ファイルのみ。Phase 1-2の分離評価、Phase 2のメーカー元データ探索・比較、Phase 3の自動化要件策定は対象外。
- 根拠表記は `リポジトリ相対パス:開始行` と関数名／定義名。行番号は基準コミットのソースに対するもの。
- 「静的確認」は実際の分岐・参照・呼び出しの確認、「実行確認」は第8節の限定的検証、「未確認」は実行していない機能や確認範囲外を意味する。静的確認だけで動作保証とはしない。

参照した関連仕様：`docs/robot_install_gpt_prompt.md`、`docs/ik-target-interface.md`、`docs/special-coordinate-processing.md`、`docs/post-relative-contact.md`、`server/robots/README.md`。既存仕様は変更せず、差異は第7節に記録する。構成は `docs/spec-template.md` の対象範囲・入出力・処理・設定・制約・確認方法を本調査用に整理した。

## 2. 結論と登録単位

**現行の「ロボット追加」は、モデルファイルだけを置く操作ではない。Registry、機種ManifestとVariant、モデルと参照アセットを用意し、リターゲットには対応付け・承認済みOffset方針・足などの固定定義・Configを追加する構成である。** 表示、選択、IKの実行、結果表示の成立条件は異なる。

| 単位 | 現行の意味とキー | 根拠 |
|---|---|---|
| Manufacturer | `manufacturer_id`。メーカー名と区別される識別子 | `server/robot_registry.py:513` `load_registry` |
| Robot | メーカー内の `robot_id`。機種単位でManifestを参照 | 同上、`server/robots/robots.json:3` `robots` |
| Variant | 機種Manifestの `variants[]`。`id` はRegistry全体で一意。モデル、DoF、初期姿勢などを選択する実行単位 | `server/robot_registry.py:369` `_validate_manifest`、`:551` グローバルID検査 |
| 有効状態 | 機種の `enabled` とVariantの `enabled` の両方が必要 | `server/robot_registry.py:23` `RobotVariant`、`:575` `resolve_variant` |

現行登録の静的確認およびRegistry読み取り結果：

| メーカー／機種 | Variant | 状態 | 実行モデル | source URDF | 初期姿勢／出力順序 |
|---|---|---|---|---|---|
| unitree / g1 | `g1_29dof` | 有効 | `server/robots/unitree/g1/g1_29dof.xml` | 同階層 `g1_29dof.urdf` | `model_default` / `model_hinge_order` |
| unitree / g1 | `g1_23dof` | 無効 | 同階層 `g1_23dof.xml` | 同階層 `g1_23dof.urdf` | 同上 |
| unitree / g1 | `g1_23dof_rev_1_0` | 無効 | 同階層 `g1_23dof_rev_1_0.xml` | 同階層 `g1_23dof_rev_1_0.urdf` | 同上 |
| booster / k1 | `k1_22dof` | 有効 | `server/robots/booster/k1/K1_22dof.xml` | 同階層 `K1_22dof.urdf` | 同上 |

根拠：`server/robots/unitree/g1/manifest.json:11`、`:192`、`:205` のVariant、`server/robots/booster/k1/manifest.json:11`。無効なVariantもRegistry読み込み時のファイル・書式検証を受ける。無効だから参照ファイルを削除してよい、とはならない（`load_registry` は全Manifestを検証後に `resolve_variant` で有効状態を判定）。

## 3. A：ファイルとデータの依存関係

### 3.1 固定アセットと設定

| ファイル・情報 | 保存場所／役割 | 実行時の要否・読取先 |
|---|---|---|
| Registry | `server/robots/robots.json`。メーカー・機種・Manifestパス・enabled | MEVA Cloud経由の登録解決に必須。`server/robot_registry.py:513` `load_registry` |
| Manifest | `server/robots/<manufacturer>/<robot>/manifest.json` | Variant固定情報の原本。`server/robot_registry.py:369` `_validate_manifest` |
| MJCF/XML | `variants[].model.file` をManifestの親ディレクトリから解決 | 現行有効2Variantの実行モデル。Body階層、Joint、Geom、mesh、actuatorなど。`server/retarget/robot_runtime_definition.py:430` `load_robot_runtime_definition` |
| URDF | `variants[].source.urdf`、または `model.format=urdf` の `model.file` | G1/K1のsource URDFは現在のMJCFによるFKには渡さないが、宣言があるのでRegistryの存在確認に必要。`server/robot_registry.py:443`。URDFを実行モデルとして指定する分岐自体は受理されるが、未知URDFの実用対応は未確認 |
| mesh（現在の有効モデルはSTL） | モデルの `compiler.meshdir` と `asset/mesh.file`。両機種とも `meshes/` | 実際にモデルから参照するファイルはコンパイル・外観表示に必要。同じフォルダにある全meshが当該Variantに必要なわけではない |
| include／texture等 | XMLからの参照先 | 参照される場合に必要。ブラウザ用収集はincludeを再帰的に追い、mesh/texture/asset directoryを解決。`server/robot_browser_viewer.py:35` `_collect_cached` |
| 承認済みMEVA Offset | 各機種の `retarget_assets/meva/approved_offsets.json`。Manifestから参照 | G1/K1のproduction IKに必要。asset hash、アルゴリズム、モデル・MEVA geometry・robot metadata fingerprint、mapping identityを検証。`server/retarget/check_offsets.py:1278` `load_approved_offsets` |
| 標準Config | `server/retarget_assets/configs/meva/<manufacturer>/<variant>/` | 登録一覧や単体表示の必須条件ではない。Quick RetargetにはPrimary/Main両方が必要。詳細画面は未配置時に空mappingのConfigを生成する |
| 個人・Workspace Config | 第5.3節 | 利用者が保存したリターゲット設定。ロボットの形状ファイルとは別 |
| Runtime成果物 | Capsuleの `retarget/<variant>/...` | 計算後のConfig snapshot、target NPZ、motion、Viewer BIN等。新規モデルの登録時にあらかじめ用意する入力ではない |

XMLの根拠：`server/robots/unitree/g1/g1_29dof.xml:2` `compiler`、`:4` `asset`、`:44` 付近の `worldbody`、`:241` 付近の `actuator`。K1は `server/robots/booster/k1/K1_22dof.xml:1` 以降の `compiler/default/asset/worldbody/actuator`。

今回実行した `browser_viewer_asset_paths()` の結果はG1がXML 1＋STL 36＝37ファイル、K1がXML 1＋STL 24＝25ファイル。これは現在選択されるXMLの参照集合であり、機種ディレクトリ全体の配布物一覧ではない。

### 3.2 Manifestの必須性を分ける

| フィールド | 現行の検証・利用条件 | 根拠 |
|---|---|---|
| `schema_version` | Registry/Manifest JSONの対応版を検証 | `server/robot_registry.py:153` `_read_object` |
| `manufacturer.id`、`robot.id` | Registryのidentityと一致 | `server/robot_registry.py:369` `_validate_manifest` |
| Variant `id/name/dof/enabled/model/root_body/floating_base` | ID・型・正のDoF・モデル存在などを検証。コンパイル後にroot存在と出力Joint数を照合 | 同`:397`、`server/retarget/robot_runtime_definition.py:472`、`:519` |
| `initial_pose` | 省略時 `model_default`。`keyframe` はname必須、runtime loaderで実在確認 | `server/robot_registry.py:452`、`server/retarget/robot_runtime_definition.py:198` `_initial_data` |
| `output_joint_order` | 省略時 `model_hinge_order`。明示名前リストも書式上受理するが、IK出力との制約は第4.3節 | `server/robot_registry.py:469`、`server/retarget/robot_runtime_definition.py:497` |
| `retarget_assets.meva_offsets` | Registryは省略も受理。`approved` 宣言時はファイル存在・SHA256の書式などが必要。IKで未宣言はエラー、`none` はidentity quaternionを返す | `server/robot_registry.py:330`、`server/retarget/check_offsets.py:1308` |
| `retargeting.target_geometry` | Bodyのprimary axisを `body_to_body` / `local_vector` で定義。全Bodyをmapping候補にするための許可リストではない | `server/retarget/robot_runtime_definition.py:222` `_orientation_definitions`、`server/retarget/robot_model_info.py:346` |
| `retargeting.terminal_semantics` | primary/secondary方向と意味名。Hand/FootのFull mappingにはsecondaryも要求される | `server/retarget/robot_runtime_definition.py:82` `validate_config` |
| `retargeting.landmarks.pelvis_reference` | Body-local基準点。landmarks省略時はroot原点へfallback。landmarksを置いた場合はpelvis_referenceが必要 | 同`:387` `_pelvis_reference_definition` |
| `retargeting.foot_contacts` | 単体runtime loaderでは省略可能。存在するなら左右各4点・Body・有限local座標・非負foot offsetを検証。Main/Post等は必須参照 | 同`:313`、`server/retarget/foot_support.py:79` |
| `ui.groups/symmetry/skeleton` | 表示補助。Skeletonがある場合は図形・意味・参照Bodyを検証し、結果BINにsnapshot | `server/robot_registry.py:205`、`:276`、`server/retarget/robot_model_info.py:108`、`server/retarget/motion_viewer.py:89` |

登録時検証とIK時検証は同じではない。例えばOffsetの存在はRegistryで確認しても、内容hashとmapping coverageは `load_approved_offsets()` まで検査されない。Registryが正常でも、未知mapping、軸未定義、足情報不足等で後段が失敗する。

### 3.3 開発時・登録準備時の資料

- `docs/robot_install_gpt_prompt.md:1` は対話による追加手順であり、アプリ実行時に読み込むモデルではない。
- `server/robots/unitree/g1/README.md`、画像、notebook、別VariantのXML/URDF等が存在する。ただし参照集合外というだけで全用途で未使用とは断定しない。メーカー配布原本かどうかは今回評価していない。
- `server/retarget/check_offsets.py:1405` `compute_offsets` と `:1670` CLIはsetup候補生成・承認用。通常IKは生成せず承認済みassetを読む（`server/robots/README.md:3`、`:21`）。今回生成・承認は未実行。
- ブラウザViewerは `app/robot-viewer/browser-viewer.js` を `scripts/build_robot_viewer.mjs:1` でbundleし、`app/assets/robot-viewer/browser-viewer.js` と `mujoco.wasm` を配信する。Node依存はこのbuild用、配信済みbundle/WASMはブラウザ実行用。新しいモデルを既存の収集・読み込み経路に登録するだけなら、機種一覧をbundleに埋め直す構造ではない。
- 共通Python依存は `server/requirements.txt:1`（Python 3.13、MuJoCo、Mink、NumPy等）、ブラウザ依存は `package.json:1`。ロボットごとの追加ファイルとは区別する。

## 4. B：モデル・関節角・FK・表示

### 4.1 モデルの情報と座標

`load_robot_runtime_definition()` はRegistryのruntime robotからモデルパスを解決し、`mujoco.MjModel.from_xml_path()` でコンパイルする。URDF→MJCFをアプリ独自の中間ファイルとして保存する処理は、この読み込み経路にはない（`server/retarget/robot_runtime_definition.py:430`）。

Bodyの親子関係、local位置・回転、Jointの種類・axis・range、Geomのlocal位置・回転・mesh参照はモデルの情報である。メタデータAPIはコンパイル済みmodelの `jnt_type/jnt_axis/jnt_range/jnt_qposadr/jnt_dofadr` 等からJoint一覧を作る（`server/retarget/robot_model_info.py:16` `joint_descriptors`、`:53` `body_descriptors`）。表示上の「controllable」やDoF数と、actuator数を無条件に同一視しない。

現行G1/K1 XMLは `angle="radian"`。MEVA Cloudの位置目標はWorld XYZ・m、Body上の点はBody-local XYZ・mで、World位置は `body_world_position + body_world_rotation * local_position`（`docs/ik-target-interface.md:91`、`server/retarget/foot_support.py:127`）。自由関節のqposはXYZとwxyz quaternion、hinge角はrad。表示のdegreeやvelocity UIのπ倍率は入出力時に変換される。

`root_body` は運動学上のRoot Body、`pelvis_reference` は人体Pelvisに対応するBody上の点であり、同じ概念ではない。G1は `pelvis` 原点、K1は `Trunk` 原点（両Manifestの `retargeting.landmarks`）。足の基準Body原点と4支持点も別である。

### 4.2 初期姿勢と表示経路

| 経路 | 読み込み・姿勢計算・表示 | Config／MEVAの必要性 |
|---|---|---|
| Native Robot Viewer | `tools/view_robot.py:69` → `RobotViewerModel.from_variant()` (`robot_motion_viewer.py:85`) → runtime loader → MjData → `mj_forward` → `run_native_viewer()` (`:344`) | motionなしで登録初期姿勢を表示できる。Capsuleやretarget Configは不要。ただしRegistryに宣言されたファイルとmetadataの検証は通る必要がある |
| Browser Robot Viewer | `app/assets/js/robot-viewer.js:2` → `/robot-viewer/` → `/robots/viewer/browser/config` →参照アセットをWASM FSに配置→ブラウザ内MuJoCo→Three.js描画 | motionなしの経路あり。サーバ側設定は `retarget_robot_api.py:227`、収集は `robot_browser_viewer.py:96`、ブラウザcompileは `app/robot-viewer/browser-viewer.js:140` |
| Retarget Result Viewer | サーバでmotionからFKしたlink位置/quaternion、Joint情報、足点、Skeleton等をViewer BIN化し、ブラウザで読み描画 | 過去の実行結果が必要。ブラウザの棒人間描画自体はMJCFをcompileしない。`motion_viewer.py:130`、`viewer_data.py:275`、`app/retarget/retarget-viewer.js:2`、`app/assets/js/motion-viewer/renderer.js:49` |

Nativeの初期姿勢は `_initial_data()` の `mj_resetData` または `mj_resetDataKeyframe` 後にFKする。現行2機種は `model_default`、実行確認でもkeyframe数0。

**Browserの差異：** configレスポンスに `initial_pose` はあるが、ブラウザの通常 `model_default` 選択は直接 `mj_resetData` を呼ぶ。`standing_pose` / `poses.standing` は別系統で `applyPoseDefinition()` がkeyframeまたはqposを適用する。登録 `initial_pose=keyframe` とNativeの挙動が一致するとはいえない（`server/robot_browser_viewer.py:121`、`app/robot-viewer/browser-viewer.js:316`、`:341`、`:349`）。現在のG1/K1ではmodel_defaultのため、この差は顕在化しない。

Browser UIで確認した入力は姿勢選択、Body/Joint選択、軸・collision表示、再生timeline等である。任意の各Joint角を編集する専用slider群は確認していない（`app/robot-viewer/index.html:25` 以降、`browser-viewer.js:226` 以降）。NativeのMuJoCo標準UIを含む手動操作の実地検証は行っていない。

### 4.3 関節角の入力と出力順序

- Nativeのmotion入力はNPZまたは信頼済みPKL。`root_pos=(N,3)`、`root_rot=(N,4)`、`dof_pos=(N,D)`、fpsが基本。quaternion orderは明示指定／metadataを解決し、PKL互換既定はxyzw（`server/retarget/robot_motion_viewer.py:198` `load_viewer_motion`）。PKLは任意コード実行可能な形式なので、同CLIもtrusted file限定と表示する。
- `validate_motion()` はDoF数、浮遊ベース、名前がある場合の `joint_names` と登録順序の一致を確認する（同`:152`）。`apply_motion_frame()` はroot quaternionをwxyzへ変換し、各列を `jnt_qposadr` へ設定後 `mj_forward`（同`:181`）。物理シミュレーションのトルク制御や `mj_step` による再生ではない。
- Native単体表示はfree Jointが0でも構築可能だが、root付きmotion再生はfree Jointを必要とし、2個以上は拒否する（同`:118`）。Common IK出力の `extract_output()` は正確に1個のfree Jointを要求する（`server/retarget/ik_solver.py:611`）。固定ベースも含む汎用ロボットの全経路対応とはいえない。
- Nativeの `_output_joint_addresses()` は既定でmodel hinge順、明示リストではhinge/slideのscalar Jointを扱う（`robot_motion_viewer.py:727`）。一方、IKの `extract_output()` とPrimary/Mainの保存は **常にmodel hinge順**（`ik_solver.py:181`、`:623`、`primary_retarget.py:556`、`main_retarget.py:828`）。Manifestの任意順序を全経路で尊重する実装ではない。
- Canonical motion NPZは `joint_names`、quaternion順序、frame/time関連配列と速度等も持つ（`server/retarget/motion_io.py:113` `canonical_motion`）。GMR PKL出力はxyzwへ変換する（同`:202` `save_gmr_pickle`）。Primaryの通常保存はNPZであり、すべてのstageが必ずPKLを保存するとは扱わない。
- Browser Robot ViewerはViewer BINの `header.joint_names` をモデル名からqpos addressへ解決し、root/dof値からFKする（`app/robot-viewer/browser-viewer.js:299`、`:382`）。Nativeとは入力ファイル経路が異なる。

### 4.4 結果Viewerのファイル依存

通常のPrimary/Mainは保存時にViewerデータを生成する。結果APIは既存BINがあればそれを返し、なければcanonical NPZ／legacy PKLとConfig・モデルからメモリ上で変換する（`server/api/retarget_viewer_api.py:336` `get_retarget_viewer_file`、`server/retarget/viewer_data.py:275`）。既存BINから描画する経路と、現在のモデルを必要とする再構成経路は区別する。

`ui.skeleton` は結果Viewerの描画定義としてBINにsnapshotされる（`server/retarget/motion_viewer.py:89`）。Browser Robot Viewerのmesh形状はMJCF/meshから作るので、Skeleton用のtriangleやsurfaceをmeshの代わりに使用するものではない。

## 5. C：画面設定・対応付け・保存・実行への受け渡し

### 5.1 現在の画面設定

以下はHTMLにラベルがあるだけでなく、Config収集処理を確認した項目群である。既存Configから引き継ぐ隠れた値まで、すべてGUIで直接編集できるとは扱わない。

| 設定群 | 値・JSON上の位置 | 実装根拠 |
|---|---|---|
| Robot／Config選択 | manufacturer/model/variant、scope/name、Primary/Main保存設定、Run選択 | `app/assets/js/retarget-robot-catalog.js:11`、`app/retarget/index.html:2935` `renderConfigCatalog`、`:3041` `loadMainConfigCatalog` |
| Mapping | MEVA `source_segment` → Robot `target_link`、orientation weight、`orientation_mode=full/axis`（Ignore Axis Rotation） | `app/retarget/index.html:3702` `mappingForRow`、`:3718` `collectConfig` |
| Analytic Joint Target | gain、Joint別weight | 同`:3729` |
| IK調整 | temporal_regularization、joint_limit_avoidanceのzone/base/max、hard XML limit継承、速度上限、加速度上限・penalty | 同`:3746`～`:3829` |
| Pelvis→Foot方向 | enabled、左右cost、gain | 同`:3782` |
| Self Collision | auto/manual、選択pair、approach zone、penetration scale/gain、cost、task gain | 同`:3802`。保存時enabledは選択pairの有無から算出 |
| 足・時間・solver | `foot_to_ground_offset`、計算sampling rate、反復上限、停止Δjoint・連続回数、Run note | 同`:3831`～、`:3850`～。robot足offsetはサーバでManifest優先に正規化 |
| 誤差基準 | 距離mm・角度degの基準値 | 同`:3564` `collectErrorReference`、各stage収集処理から呼ぶ |
| Main追加 | GCP平滑化ms、min/max/power、flying範囲、Ground Contact高さ境界、左右4点ごとのXYZ weight、Global Contact Anchoring | 同`:4562` `collectMainConfig`、`:4703` |
| Post追加 | Main類似IK/GCP設定、`post.position_weight_xyz`。接触指定本体はMain配下 `post.json` | 同`:5007` `collectPostConfig`、`:5172`、`server/api/retarget_run_api.py:1214` |

Primaryのroot position cost／mode、world alignment quaternionなどはConfigが持ち、solver側で使用する。ただし本調査ではそれぞれに専用GUI入力があるとは確認していない。`_blank_primary_config()` はroot位置保持・identity alignmentを初期化する（`server/api/retarget_config_api.py:230`）。Main/Postのmapping行は `position_weight=0` を組み立て、足やPost接触のXYZ重みを別項目で扱う（`app/retarget/index.html:4587`、`:5032`）。

### 5.2 Mappingとモデル依存

1. `robot_model_metadata()` はworld以外の全Bodyをmapping候補とし、axis定義の有無、Joint構造、グループ、対称性、collision pair等を返す（`server/retarget/robot_model_info.py:346`）。
2. Configはsource名・target Body名・mode・weightを保存する。Primaryでは同じtarget linkの重複をUI収集時に除く（`collectConfig():3722`）。
3. `validate_retarget_config()` / runtime `validate_config()` はidentity、Body存在、Joint override、axis対応などを検査する。Hand/FootのFullにはsecondary axisも必要（`server/robot_registry.py:745`、`server/retarget/robot_runtime_definition.py:82`）。
4. 本番IKは承認済みOffsetに同じ `(source_segment, target_link, orientation_mode)` があることを要求する。GUIで候補を選べることと、そのmappingが承認assetで実行可能であることは別（`check_offsets.py:1370`）。
5. Primaryの姿勢目標は `q_world_alignment * (q_MEVA * q_offset)`。FullはFrameTask、AxisはAxisAlignTaskへ渡す（`server/retarget/mapping_tasks.py:259` `MappingTaskSet`、`:331` `resolve_targets`）。
6. Foot支持点やPelvis基準点はManifest由来。Main/Post targetの点座標・mapping順序等は現在のRobot定義と照合する（`server/retarget/main_prepare.py:473` `prepare_main_ik_from_target`）。モデル・名前・定義の変更は過去Configやtargetと不整合を起こし得る。

### 5.3 保存形式と場所

すべてのConfigはJSON。以下の `workspace` は既定パスで、`MEVA_WORKSPACE_ROOT`、標準assetは `MEVA_RETARGET_ASSETS_ROOT` によるoverrideがある（`server/retarget_config_store.py:102`、`:107`）。

| 種類 | 保存先（既定） | 内容・根拠 |
|---|---|---|
| Xenoma標準 | `server/retarget_assets/configs/meva/<maker>/<variant>/primary_standard.json`、`main_standard.json` | `retarget_config_store.py:122` `config_directory` |
| Personal | `workspace/users/local_user/retarget_configs/meva/<maker>/<variant>/<filename>.json` | 同上。`save_user_config():541` |
| Workspace共有 | `workspace/workspaces/<workspace_id>/retarget_assets/configs/meva/<maker>/<variant>/<filename>.json` | 同上。`publish_to_workspace():605` |
| Capsule作業設定 | `workspace/users/local_user/capsules/<capsule>/retarget/<variant>/primary_config.json`、`main_config.json` | `server/api/retarget_artifact_api.py:34` `robot_dir`、`:64`、`:71` |
| Primary snapshot | 上記Variantフォルダの `<run>/<run>_primary_config.json`、同階層target/motion/Viewer | `primary_retarget.py:409` `_write_primary_outputs`、`retarget_artifact_api.py:553` `run_config_path` |
| Main snapshot | `<variant>/<run>/<main_id>/<main_id>_main_config.json` | `retarget_run_api.py:904`、`retarget_artifact_api.py:90` 以降。旧配置の読取fallbackあり |
| Post | `<main_dir>/post_config.json`、入力 `post.json`、実行ごとの `<post_id>/<post_id>_config.json` とspec/target/motion | `retarget_run_api.py:993`～、`:1091`、`:1214` |

共有Configの保存時は `normalized_shared_config()` がCapsule、source、frame range、sampling、Run IDやcache情報を除去する。Robot identityは残し、モデル場所・初期姿勢などはRegistryから再解決する（`retarget_config_store.py:336`）。metadataにはscope、owner、config_id、version、status等を付与する（同`:221`、`:298`）。

現行ソースの標準Configを列挙すると、G1用の有効Primary/Mainとarchived世代がある。K1用の標準Configは同梱ディレクトリにない。個人・Workspace内に利用者が作ったK1設定が存在するかは今回調べていない。

### 5.4 初期値・継承・APIから実行まで

- Primary context：Capsule作業Configがあればそれを読み、なければXenoma `primary_standard.json`、それもなければRobot別の空mapping Configへfallback。Robot構造はConfig未完成でも取得する（`server/api/retarget_config_api.py:533` `get_context`）。構造取得の例外の一部は `robot_model.warning` として返すため、context取得成功だけでモデル正常とは判定できない。
- Main：選んだPrimary snapshotを元に作業default等をoverlay。source/targetのmapping identityはPrimaryを維持し、Mainのweightやmode等を上書きする（`retarget_config_api.py:652` `_overlay_main_defaults`、`:721` `get_main_config`、`retarget_config_store.py:421`）。
- Post：Main snapshotを元にPost設定をoverlayし、Robot/source/timeなどはMain由来を維持する。生成済みpoint weight rowsは捨て、実行時にpost.jsonから再作成する（`retarget_run_api.py:1056` `_post_runtime_config`）。
- UIのConfigは `/api/retarget/configs`、`/default`、`/main/default`、`/post/default` 等へ渡る。実行は `/run-start`、`/main/run-start`、`/post/run-start`。各APIがruntime identity・入力を解決し、Config snapshotを書き、stageのPython入口へ渡す（`retarget_config_api.py:379`、`:805`、`:874`、`retarget_run_api.py:609`、`:753`、`:1214`）。
- Primary `_prepare_run()` は現在のManifestで `robot` 全体を再構成し、MEVA sourceをBINに変換・参照させ、request Configを経由して `server.retarget.primary_retarget` を起動する（`retarget_run_api.py:198`）。このAPI自体はデータを書き込むため、今回呼び出していない。
- Primary/Mainはlocal/remote分岐を持つ。Postの入口はlocal Python。remote実行は別環境にも対応Robot assetsが必要であり、今回通信・Worker動作は確認していない（`retarget_run_api.py:500` `_run_remote_job`、`:609`、`:753`、`:1284`、`docs/remote-ik-worker.md:10`）。
- Quick RetargetはRegistryで選択しても、Primary/Main標準Configが両方なければ409を返す（`server/api/capsule_delivery_api.py:131` `start_quick`、`:161`）。またCapsuleに固定済みtarget robotがある場合は選択が制限される（`app/assets/js/retarget-robot-catalog.js:17`、`:37`、`retarget_run_api.py:189` `_require_fixed_robot`）。

## 6. D・E：用途別成立条件と実行フロー

### 6.1 用途ごとの最終成果物

| 用途 | 用意するもの | 必須ではないもの／成立条件 | コード追記の扱い |
|---|---|---|---|
| 1. MuJoCoで外観表示 | compile可能なモデルと参照mesh等。MEVA Cloudの既存Viewer経由ならRegistry＋Manifest＋宣言ファイル | mapping Config、MEVA motionは不要。単体MuJoCoそのものの条件とMEVA Cloudの登録検証は異なる | 現行の対応形式・制約内ならRegistry/Manifest等のデータ追加で解決する経路。未知URDFの全面対応は未確認 |
| 2. 関節角で動かす | 1に加え、qposアドレス／名前に対応した角度。Native再生ならroot_pos/root_rot/dof_pos/fps等のmotion | MEVAとのmappingは不要。Native motionは浮遊ベース・scalar出力Joint条件あり。任意Joint GUI editorが実装済みとはいえない | hinge順・1 free Joint等の現行契約外は、そのまま動作するといえない。変更案は本Phaseでは作らない |
| 3. MEVAからリターゲット | 1＋対応mappingとIK Config＋MEVA source/timeline＋承認Offset方針・asset＋必要な軸/terminal semantics＋足/Pelvis定義 | 空Configで画面を開けても実用mappingは完成していない。標準Configは詳細設定実行の唯一の入口ではないがQuickには必要 | G1/K1同型の契約を満たす登録データなら共通IK経路を使用。足のない構成、複数free、非hinge出力などは現行対応を保証しない |
| 4. ターゲット選択 | Registry entry、Manifestに有効Variant、検証されるモデル/source/assetの存在 | 選択一覧生成ではMuJoCo compileやproduction Offset coverageを保証しない。Config未配置でも一覧表示可能 | 詳細画面／Quickの一覧は動的。同期結果APIの固定2機種リストは別途コード依存が残る |

3の足情報について：Main/Postでは `load_foot_support_definition()` が明示的に必須。Primaryも通常の保存経路で `build_primary_post_diagnostics()` → `analyze_main_calibration()` に進み、足・Pelvisを用いた補正と診断を作る（`primary_retarget.py:520`、`main_input_diagnostics.py:83`、`server/retarget/main_calibration.py:400` の必須足定義読み込み）。「Primaryのorientation IKタスクを組める」だけで、アプリのPrimary全処理が任意モデルに完了するとはいえない。結果Viewer共通生成には足定義をoptionalにする箇所もある（`motion_viewer.py:147`）ため、全Viewerで必須と一括りにはしない。

### 6.2 新機種で注意が必要な固定値・コード依存

| 種類 | 確認した箇所 | 現状への意味 |
|---|---|---|
| 実際の2機種固定列挙 | `server/api/multimodal_api.py:95` `catalog` | G1/K1のみ列挙。`results():107` と `motion():110` の結果許可判定もこのcatalogに依存。新機種をRegistryへ追加しただけではこの経路に出ない |
| G1の既定identity | `retarget_config_api.py:535`、`retarget_run_api.py:139`、`app/retarget/index.html:2965` 等 | 引数・選択情報がない場合のfallback。Variantを正しく渡す通常経路と区別し、全件を機種別実装と扱わない |
| 出力Joint種別・free数 | `ik_solver.py:181` `hinge_info`、`:611` `extract_output` | model hinge順・1 free Jointという構造制約。任意output_joint_orderや固定ベース全対応ではない |
| Foot点数／左右 | `robot_runtime_definition.py:313`、`foot_support.py:79` | 左右各4点の現行契約。点のBody名・座標はManifestから取得する |
| 身体名とJoint override | `robot_runtime_definition.py:82`、`robot_model_info.py:346` | Body候補・Joint名をモデルから取得する。新機種のBody名をそのままG1名として解釈しない |
| 旧G1名称 | `main_prepare.py:388` の `G1_*` 診断列、`main_calibration.py:453` のローカル変数、`app/retarget/index.html:7144` `g1ToMeva` | 名前だけでG1固定と判断しない。`g1ToMeva` は現在mappingを検索する。座標はruntime定義・FKに由来する経路 |
| 足offsetの旧fallback | `retarget_config_api.py:903` `_normalize_ground_contact_estimation` | Manifest値を優先し、なければ旧Config／0.035 mへfallback。K1はManifestの0.038 mを使用 |
| collision候補 | `robot_model_info.py:261`、`:308` `collision_pair_descriptors` | model contact metadata、直接親子、explicit exclude等から候補を生成。ユーザー選択pairはConfig。候補生成と衝突の実動作検証は別 |

この表は調査した登録・Viewer・実行経路の事実を示す。リポジトリ全体に機種固定値が一切ないという証明ではなく、テストのfixtureや参考資料中のG1/K1名称をproduction変更必須箇所として数えていない。

### 6.3 登録・単体表示・姿勢計算

```mermaid
flowchart TD
  A[robots.json] --> B[機種ManifestとVariantを検証]
  B --> C[有効Variantを解決]
  C --> D[Native: runtime definitionをcompile]
  D --> E[登録初期姿勢またはmotionをqposへ設定]
  E --> F[mj_forward]
  F --> G[Native MuJoCo Viewer]
  C --> H[Browser: XML参照アセットを列挙]
  H --> I[ブラウザWASM FSへ配置しcompile]
  J[任意の結果Viewer BIN] --> I
  I --> K[qpos設定とmj_forward]
  K --> L[Three.jsでmesh表示]
  B --> M[Robot catalog API]
  M --> N[詳細画面とQuickの選択肢]
```

根拠：A〜Cは `robot_registry.py:513` / `:575`、D〜Gは `robot_motion_viewer.py:85` / `:181` / `:344`、Hは `robot_browser_viewer.py:35`、I〜Lは `app/robot-viewer/browser-viewer.js:140` / `:299` / `:382`、M〜Nは `retarget_robot_api.py:149` と `retarget-robot-catalog.js:2`。図中Jはmotionを表示するときだけ必要。

### 6.4 リターゲットと結果表示

```mermaid
flowchart TD
  UI[UI ConfigとCapsule選択] --> API[API: 現行Manifestを適用しsnapshot]
  ROB[Registry・モデル・固定metadata・Offset] --> API
  API --> PT[Primary前処理: MEVA BINからtarget NPZ]
  PT --> PP[Primary preparation: MappingとIK tasks]
  ROB --> PP
  PP --> IK[Common IK solve_ik_sequence]
  IK --> PZ[Primary保存処理: 足・Pelvis診断とroot Z補正]
  PZ --> PM[最終Primary motion・Config・target・Viewer BIN]
  PM --> MT[Main前処理: FK・scale・GCP・Ground Contact target]
  MT --> MP[Main target NPZとConfigからIK preparation]
  ROB --> MP
  MP --> MI[Common IK solve_ik_sequence]
  MI --> MA[Main後処理: optional Global Contact Anchoring]
  MA --> MM[最終Main motion・Config・target・Viewer BIN]
  MM --> POST[Post前処理: Main FK・Ground Contact・Relative Contact]
  SPEC[post.jsonとPost Config] --> POST
  POST --> PO[Post target NPZから共通Main IK preparation]
  PO --> PI[Common IK solve_ik_sequence]
  PI --> POOUT[Post motion・target・Config・spec]
  PM --> V[結果BIN API]
  MM --> V
  POOUT --> V
  V --> DRAW[Result Viewer: 保存済み座標・Skeletonを描画]
```

| ノード／境界 | 実際の関数・根拠 |
|---|---|
| API・Primary前処理 | `retarget_run_api.py:198` `_prepare_run` → `primary_retarget.py:764` `main` → `primary_target.py:25` `build_primary_target` |
| Primary準備・Common IK | `primary_prepare.py:124` `prepare_primary` → `primary_retarget.py:802` → `ik_solver.py:653` `solve_ik_sequence` |
| Primary後処理 | `primary_retarget.py:520` → `main_input_diagnostics.py:83`、`:156`。補正済rootを保存するのは `primary_retarget.py:548` |
| Main前処理 | `main_retarget.py:296` → `main_prepare.py:232` `prepare_main_preprocessing` → `main_retarget.py:316` `build_main_target` |
| Main/Common IK準備 | `main_retarget.py:381` → `main_prepare.py:473`。target内の `initial_qpos`、姿勢・点目標を消費し、この準備段階でPrimary motionを読み直して目標を再生成しない |
| Main後処理 | `main_retarget.py:556` `apply_global_contact_anchoring`。IK結果のWorld XYを補正し、最終結果を保存 |
| Post前処理 | `post_retarget.py:141` → `post_target.py:123` `build_post_target`。同`:237` FK、`:258` Relative Contact生成。Ground Contactは共通計算を使用 |
| Post/Common IK・保存 | `post_retarget.py:166` `prepare_main_ik_from_target` → `:167` common solver → `:179` NPZ/PKL保存。Global Contact Anchoring呼び出しなし |
| 結果表示 | `retarget_viewer_api.py:336` → 既存BINまたは `viewer_data.py:275` 変換 → `app/assets/js/motion-viewer/renderer.js:49` |

Main/Postのsolver境界はtarget NPZ＋Config。World XYZ目標は `(body, point, local_position, xyz)`、重みはConfig、`initial_qpos` は初期化であって位置保持拘束ではない。Ground Contact／Relative Contactは前処理であり、Common IK内の機能別solverではない。Postというstage名を「IK後処理」と読み替えない（`docs/ik-target-interface.md:21`、`:48`、`docs/special-coordinate-processing.md:20`）。

## 7. 仕様・実装の差異と解釈上の制限

修正・どちらを採用すべきかの提案は行わず、現状の差を報告する。

| 項目 | 仕様・表現 | 実装で確認したこと |
|---|---|---|
| Skeleton図形 | `docs/robot_install_gpt_prompt.md:82` はsurface/circle/triangle/supportの固定パターン | K1には `semantic_axis` がある（`manifest.json:109`）。`motion_viewer.py:99` がterminal primaryから方向をsnapshot。手順書の列挙は現行を網羅していない |
| sphere支持点 | 同`:95` はsphereのcenter-radius等、接地表面を使う | G1 Manifest `:161` は `sphere_centers_compatibility` と中心座標を保存する。接地表面指定と一致するとみなさない。由来・変更理由の評価はPhase 2対象外として保留 |
| Full mappingの候補 | 同`:59` は全有効Body/LinkをFull mapping可能とする | 一覧上は全Bodyだが、Hand/Foot sourceではsecondary axis必須（`robot_runtime_definition.py:112`）。対象Body候補の広さとsource依存の追加条件を区別する |
| Output Joint order | Manifestは明示名前配列を受理 | Nativeは指定順を使うがIK保存はhinge順。G1/K1はともにhinge順なので既存2機種では一致する。任意順序の新機種は同等動作を保証できない |
| 登録初期姿勢 | Manifestはkeyframe指定を許可、Native/runtime loaderは適用 | Browser通常姿勢はmodel_defaultへresetし、受信 `initial_pose` を適用していない。standing定義は別。現行2機種のmodel_defaultでは差が出ない |
| Post Anchoring | `docs/special-coordinate-processing.md:129` はPost未実装 | Post UIは `main.global_contact_anchoring.enabled` を収集（`index.html:5162`）するが、`run_post()` は適用しない。設定が保存できることを機能実装と判断しない |
| Offset方針必須の段階 | `server/robots/README.md:6` はenabled Variantにpolicyを要求 | Registryは未宣言も受理、production IKで拒否する。登録成功だけではREADMEの利用条件充足にならない |

実行経路と仕様が一致する主な点は、Main/Postの前処理→共通IK境界、MainにのみあるGlobal Contact Anchoring、PostのMain FKを用いる接触・接地生成、target XYZとConfig weightの分離である。Primaryには実装上のroot Z後処理もあるため、図では省略していない。

## 8. 実行確認と未確認事項

### 8.1 実行確認済み

既存 `.venv/Scripts/python.exe -B` から、モデル読み込み・メモリ上の姿勢計算・読取検証のみ実行。GUI、サーバ、IKジョブ、Offset生成コマンドは起動していない。

| 確認 | G1 29DoF | K1 22DoF |
|---|---|---|
| MuJoCo版 | 3.11.0 | 3.11.0 |
| Registry resolve／runtime compile／Native Viewer model構築 | 成功 | 成功 |
| nq / nv / njnt | 36 / 35 / 30 | 29 / 28 / 23 |
| Body数（world除く） / Geom / mesh / actuator | 30 / 74 / 36 / 29 | 23 / 45 / 24 / 22 |
| 初期root qpos（XYZ, wxyz） | `[0,0,0.793,1,0,0,0]` | `[0,0,1,1,0,0,0]` |
| keyframe数 | 0 | 0 |
| 最初の出力Jointを+0.1 radしてFK | 有限値、回転行列の最大要素差約0.0998334 | 有限値、回転行列の最大要素差約0.0998334 |
| Browser参照アセット収集 | 37ファイル、すべて存在 | 25ファイル、すべて存在 |
| approved assetのcanonical JSON SHA256とManifest照合 | 一致 | 一致 |

使用関数：`load_registry`、`load_robot_runtime_definition`、`RobotViewerModel.from_variant`、`mujoco.mj_forward`、`browser_viewer_asset_paths`、`server.ik_contract.canonical_json_sha256`。

G1同梱のPrimary/Main標準Configについて `load_approved_offsets()` を実行し、それぞれ14mappingの検証成功、`generated=False` を確認した。K1はassetのdigest一致までで、同梱標準Configによるproduction mapping照合は行っていない。K1の最初のJointはHead yawで、Body原点の位置変化が0でも回転が変わることを別途確認した。これは可視表示や全関節の可動範囲検証ではない。

### 8.2 未確認・対象外

- ブラウザWASMでの実コンパイル、meshの可視表示、Native GUI操作、動画再生品質は未確認。
- Primary/Main/PostのIK再計算、収束・動作品質、衝突や関節制限の実運動検証は未実施。ソース上の既存テストがあっても、今回実行済みとはしていない。
- 任意メーカーのURDF、OBJ、package URI、includeの複雑な組合せ、固定ベース・ball/slide主体・複数free Jointの全経路対応は未確認。model_formatの受理だけで対応済みとはしない。
- Browser配信用bundleとソースの完全な同一性は再buildして検証していない。Browser実装の記述はauthoring sourceの静的確認である。
- K1のユーザー保存Config・実行履歴、remote Workerへの登録反映状況は未調査。
- メーカー元ファイルの特定・比較、現行XMLの変更理由、MEVA固有情報の分離可能性、自動登録GUIの設計は今回の対象外。

### 8.3 成果物の確認

本レポート作成後、既存追跡ファイルの `git diff` は空、未追跡項目は `docs/robot_integration/` の本レポートのみであることを確認した。明示したリポジトリ相対パスと行番号の存在、および2つのMermaidコードブロックの対応を検査した。Mermaidの可視レンダリング検証は未実施。

Phase 1-1はここで完了とし、Phase 1-2以降は開始しない。コミット・プッシュは行わない。
