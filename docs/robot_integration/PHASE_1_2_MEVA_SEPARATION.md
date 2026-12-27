# Phase 1-2：MEVA固有情報の混入と分離可能性

調査日：2026-12-16（Asia/Tokyo）。対象：`C:/works/MEVA_Cloud_Dev`、dev、HEAD `878417c1444c4dd427b2d454a0481b5ab41ff4db`。

## 1. 結論

**ロボットモデル、MEVAとの対応設定、リターゲット処理は分離可能と評価する。ただし、現在のアプリ全体が完全に分離済みという意味ではない。**

- G1/K1のモデルの読み込み・関節角からのFKは、MEVAの動作や対応付けなしで成立する。今回、連携メタデータを外したメモリ上の定義でも確認した。
- 明確な結合は、モデルXMLよりもManifestと共通Registry／Runtime定義にある。MEVA Offset参照、Pelvis対応点、足裏のCA/FF分類が主な境界になる。
- 主軸・副軸、足裏点のローカル座標、ロボット初期姿勢は、ロボット固有の意味情報として残す価値がある。「retargetingというキーの下にある」という理由だけで全てをMEVA固有と判定しない。
- `approved_offsets.json` はMEVAとロボットの**組合せに依存する派生データ**であり、純粋なロボットモデルではない。形式・算出処理はG1/K1共通だが、その共通性とMEVAからの独立性は別である。
- 既存リターゲットUIは、部位対応、full/axis、重み、solver調整、Config保存に活用できる。一方、ロボットの主軸・副軸、基準点、支持点、承認Offsetの生成・承認を管理する編集機能は、調査した画面には確認できなかった。

本書は調査と分離案に限定する。コード、設定、モデル、既存レポート、workspaceを変更しない。Phase 2のメーカー原本比較、Phase 3の自動登録要件策定は行わない。

## 2. 対象・判定方法

Phase 1-1本編と追加データ契約レポートを前提に、Registry、Runtime、Viewer、Offset、UI保存、Primary/Main/Postの境界を確認した。関連仕様は `docs/special-coordinate-processing.md`、`docs/ik-target-interface.md`。根拠はリポジトリ相対パス・開始行・関数名で示す。

以下を区別する。

| 分類 | 判定基準 |
|---|---|
| ロボット固有 | 入力がMEVAでなくても形状・運動学・ロボット上の点や軸として意味がある |
| MEVA固有 | MEVA部位名、入力列、人体の基準方向、GCPチャンネル等に依存する |
| 対応関係 | MEVAと特定ロボットを結ぶ対応・座標補正。片方だけでは確定できない |
| アプリ固有／構造制約 | 左右4点、1 free Joint、hinge出力、表示Skeleton等。MEVA固有とは限らない |

「確認事実」はソースと限定実行に基づく。「分離案・評価」はその事実から導いた提案で、実装済み・合意済み仕様ではない。メーカー由来か独自改変かは本Phaseで判定しない。

## 3. A・B：情報の所在と分類

### 3.1 ロボットモデルファイル

対象は有効Variantの `server/robots/unitree/g1/g1_29dof.xml`、`server/robots/booster/k1/K1_22dof.xml` と、各対応source URDF。現行読み込みは `server/retarget/robot_runtime_definition.py:430` `load_robot_runtime_definition` の `MjModel.from_xml_path`。

確認したXML/URDFでは、MEVAのsource_segment→target_linkの対応表、MEVA基準方向表、承認Offsetを計算に適用する処理は確認されなかった。これらは外部JSONとPythonにある。モデル内の `pelvis`、手足などの名称はロボットのBody名でもあり、人体に似た名前だけでは混入と判断しない。

モデルの形状、joint axis/range、Bodyローカル変換、meshスケール、初期qposはロボット運動学として使用される。**その数値が過去にMEVA向けに変更されたかは未確認。** 現行ファイルでキーワードが見つからないことは、メーカー原本から未変更である証明ではない。STL形状の由来も調べていない。

### 3.2 Manifestと承認Offset

| ID | 所在・根拠 | 確認した情報と分類 |
|---|---|---|
| M1 | G1 `manifest.json:30`、K1 `manifest.json:30`、両機種 `retarget_assets/meva/approved_offsets.json:1` | MEVA Offsetのpolicy/file/hashと、MEVA部位・方向表・補正値。**対応関係／MEVA固有** |
| M2 | G1 Manifest`:118`、K1`:126`、`robot_runtime_definition.py:387` `_pelvis_reference_definition` | `landmarks.pelvis_reference`。Bodyとlocal_positionはロボット上の点だが「MEVA Pelvisに対応する」という役割は**対応関係**。省略時root原点にfallback |
| M3 | G1 Manifest`:123`、K1`:131`、`robot_runtime_definition.py:222` `_orientation_definitions` | target_geometryのBody間方向／local_vector。**ロボット固有の軸定義**。Runtime初期姿勢で計算 |
| M4 | G1 Manifest`:139`、K1`:157`、同関数 | terminal_semanticsのprimary/secondaryとpalm_normal等。方向自体は**ロボット固有の機能的意味**。MEVAと同じ意味名を要求する比較処理は対応層の責務 |
| M5 | G1 Manifest`:166`、K1`:191`、`foot_support.py:79` `load_foot_support_definition` | 左右の足Body、4支持点、foot-to-ground距離は**ロボット幾何＋アプリの二足・4点契約** |
| M6 | 同支持点の `CA_ypos/CA_yneg/FF_ypos/FF_yneg`、`special_coordinate_targets.py:28` `ground_contact_targets` | 点名のCA/FF接頭辞からMEVA GCPのCA/FFチャンネルを選ぶ。**ロボット点の名前に入力チャンネル分類が結合** |
| M7 | `robot_registry.py:205` `_validate_skeleton_ui`、`:276` `_validate_skeleton_semantics` | UI Skeletonのtriangle/semantic_axisはterminal_semanticsに依存。**アプリ表示とロボット軸の結合**。MEVA部位対応そのものではない |

M3/M4を機械モデルから別メタデータへ置くことは可能だが、MEVA側へ全て移す必要性はない。手のひら法線、足裏法線、頭の前方といった意味は、MEVA以外の入力やロボット単体の軸表示でも利用できる。

M5の距離は、MEVAの足の原点から地面までの距離とは別の値である。名称がoffsetでも、Quaternion Offset、ロボット寸法、MEVA補助値を同一の責務にまとめない。

### 3.3 読み込み・検証への混入

| ID | 根拠 | 確認した依存 |
|---|---|---|
| L1 | `robot_registry.py:330` `_validate_retarget_assets`、`:513` `load_registry` | 共通Registryが宣言済みMEVA Offsetファイルの存在と参照書式を確認。モデル表示だけでも、Registry経由なら宣言済み連携ファイルの欠落が入口を妨げ得る。内容hash照合は後段 |
| L2 | `robot_runtime_definition.py:430` `load_robot_runtime_definition` | モデルコンパイルと同じ関数で軸、Pelvis基準点、足支持点を構築・検証。Native Viewerもこの関数を呼ぶため、単体表示に不要なメタデータの不正が表示を止め得る |
| L3 | 同`:82` `RobotRuntimeDefinition.validate_config` | source_segmentがLeftHand/RightHand/LeftFoot/RightFootのfull対応ならsecondaryを要求。**ロボット定義クラスにMEVA部位名を用いたConfig検証が存在** |
| L4 | `robot_registry.py:745` `validate_retarget_config`、`:812` | Registry側のリターゲットConfig検証にもterminal sourceの判定が存在。これ自体はretarget検証だが、基本Registryと同じモジュールに責務が集約 |
| L5 | `robot_model_info.py:346` `robot_model_metadata` | モデルBody/Joint情報にaxis capabilityを付け、mappingsがある場合にanalytic cluster情報も追加。基本モデル記述とリターゲット用情報が同じレスポンスに存在 |

RegistryはOffset方針の省略を許容し、Runtimeもretargetingの省略を許容する。従って「全てのロボットがMEVA対応を必須とする」という強制ではない。しかし、定義が存在すると単体表示でもその検証に巻き込まれる構成である。

### 3.4 モデル変換・座標変換

通常モデル読み込みはMuJoCoへXML/URDFを渡す。調査した登録・Viewer読込経路に、MEVA基準姿勢をモデルXMLへ焼き込む独自のURDF→MJCF保存処理は確認されなかった。変換履歴や外部スクリプトの利用有無を否定するものではない。

MEVA側の基準変換は `server/retarget/check_offsets.py:65` の `Q_BVH_TO_MEVA`、固定人体方向表は `server/retarget/meva_canonical_geometry.py:16`、終端意味表は `check_offsets.py:129` にある。**現在はリターゲット用Offset生成に配置されており、モデルFKへの混入ではない。**

Offsetは `check_offsets.py:951` `build_mapping_offset`、実行への適用は `mapping_tasks.py:331` `resolve_targets`。`q_world_alignment × q_MEVA × q_offset` の順序で目標姿勢を生成する。この補正をモデルのBody回転へ移しても等価であるとは判断しない。

初期姿勢には境界上の差がある。RuntimeのBody間方向はManifest initial_poseを使用するが、Offset補助計算の `check_offsets.py:627` `body_world_pose_qpos0` はモデル既定姿勢を使う。G1/K1はmodel_defaultで一致するが、keyframe使用ロボットへの分離・一般化では確認が必要。

### 3.5 リターゲットアルゴリズム・UI・保存設定

| 所在 | 確認事実／評価 |
|---|---|
| `check_offsets.py:1180` `offset_fingerprint`、`:1278` `load_approved_offsets` | MEVA方向表、モデル、Manifest retargeting、対応組を承認条件に使う。対応資産にMEVA情報があることは適切。問題は基本Registryからの参照必須性や、他の責務を含むretargeting全体とのhash結合 |
| `mapping_tasks.py:122` `segq`、`:331` | MEVA Quaternion、複合部位、対応Offsetを目標へ変換。リターゲットの入力・対応層にあるべき情報 |
| `primary_prepare.py:43`、`:124` `prepare_primary` | MEVA部位／入力列、Pelvis→Foot方向、初期heading等。モデルの機械定義ではなくPrimary準備の責務 |
| `main_calibration.py:291` `_fit_scale_through_origin`、`:400`以降 | MEVAとロボットのPelvis–Foot高さからscaleを算出。GCPも使用。**人体とロボットの対応処理**であり、ロボットモデルのスケールではない |
| `special_coordinate_targets.py:28` | 接地目標生成でCA/FFチャンネルと点分類を消費。前処理にあること自体は適切。点名文字列に分類を埋める点が分離境界 |
| `app/retarget/index.html:3702` `mappingForRow`、`:3718` `collectConfig` | source_segment、target_link、full/axis、重みを保存。同一targetをUIで重複排除。対応情報の置き場として適切 |
| `server/retarget_config_store.py:336` `normalized_shared_config`、`:391` `runtime_config` | 再利用ConfigとCapsule/Run入力を分離し、モデル固定値はRegistryから解決する。ただし全未知項目を厳密に除去する保存スキーマではない |

Common IKの位置タスクはBody・ローカル点・World XYZを扱う。Mainは `main_retarget.py:381` の準備→`:397` common solver→`:556` Global Contact Anchoring。Postは `post_retarget.py:141` target生成→`:166`共通準備→`:167` solverで、同後処理は呼ばない。Ground Contact／Relative Contactは前処理、Global Contact Anchoringは後処理という既存仕様の境界を維持できる。

一方、Common IKの準備まで完全にロボット単体の汎用APIになっているとはいえない。`main_prepare.py:445` では承認Offsetを読む。solver本体、準備処理、stage全体を同一視しない。

## 4. C：分離可能性・保存先・影響の評価

以下は**提案**。保存先は論理的責務を示すもので、新規パス／JSON schemaを確定していない。既存のConfig保存先と機種別 `retarget_assets/meva/` を活用する案を基本とする。

| 対象 | 必要な理由・分類 | 分離案／保存先 | 既存UI | 必要な変更と互換性リスク |
|---|---|---|---|---|
| M1/L1 承認Offset参照 | MEVA補正の承認・再現性。対応関係 | assetは既存mevaディレクトリに保持。基本モデルの登録検証とMEVA実行検証を分ける | 現状の生成・承認編集は不可 | Registryとretarget resolverの責務変更。旧Manifest参照を読める互換経路が必要。hash未確認のassetをIKで通す変更は避ける。リスク中 |
| M2/L2 Pelvis対応点 | MEVA高さ・位置基準。ロボット点＋MEVA役割 | ロボット上の点座標を固定メタデータに保持し、Pelvis役割への割当を対応設定に分離可能 | 通常mappingはBody選択。local点・役割割当は未対応 | Runtime、calibration、target検証の参照変更。root原点fallbackを維持しないとG1/K1や旧Configの基準位置が変わる。リスク高 |
| M3/M4 主軸・副軸 | ロボットの機能的方向 | ロボットメタデータに保持。MEVA終端との意味照合のみ対応層に置く | 軸の表示あり、定義編集は未確認 | loaderとretarget validatorを分ける。軸の向き・優先順位・初期姿勢を保持。Offset再計算結果に直結。リスク中～高 |
| M5 足点の座標・高さ | ロボット幾何、二足4点契約 | 固定ロボットメタデータに保持。基本FKでは不要、接地使用時に検証 | 重み・接地調整を再利用。点の固定座標編集は不可 | loaderの基本／機能別検証を分ける。既存targetのpoint順・座標照合を保持。リスク中 |
| M6 CA/FF接頭辞 | GCPをどの足点へ使うか。入力対応 | 点ID・座標はロボット側、CA/FFチャンネル割当はMEVA接地設定に分離可能 | GCP設定はあるが点別チャンネル割当は未対応 | 前処理の接頭辞解釈を明示対応へ変更する必要。旧CA/FF名・配列順・保存targetを保持する互換が必要。GCP選択が変わると接地結果が変わる。リスク高 |
| L3/L4 MEVA部位名検証 | sourceとロボット能力の適合性 | MEVA用retarget validatorに集約可能 | source選択・mode制限表示を再利用 | Runtimeはロボット能力だけ提供し、対応層でHand/Footの要件を検査。検査の移動で検査抜けを作らない。リスク中 |
| M7 Skeleton依存 | ロボット軸の可視化 | ロボット表示メタデータに保持可能。MEVA対応不要 | 既存Viewerを活用 | 軸メタデータを移す場合は表示参照も追随。手のprimaryのみとsecondaryありを区別。リスク中 |
| L5 モデル情報と解析情報 | Mapping UIへの能力提供 | 基本モデル情報と、Config依存の補助情報を内部的に分離可能 | 現在の画面・API形状を保つ選択肢あり | consumerが期待するフィールドを維持。単体モデル取得でConfig完成を要求しない。リスク中 |
| MEVA基準方向・座標変換 | 入力系の定義 | 現在のMEVAリターゲットモジュールに保持 | 一般利用者の通常調整項目にしない案 | 既に適切な層。今回分離のために値を変える必要なし。変更すれば全Offsetに影響 |
| source→Body、mode、weight | ユーザーの対応・調整 | 現在の共有／個人／Capsule Config | **そのまま活用可能** | 承認範囲との照合を維持。Mappingが選択できることと承認Offsetがあることを混同しない |
| scale・GCP・世界alignment | リターゲット入力／動作条件 | 現行の前処理・Config・target成果物 | 既存調整機能を活用 | モデルの寸法や初期姿勢へ焼き込まない。動作ごとのscaleと固定幾何を維持 |

全てを一つのConfigへ移す案は適切とは評価しない。複数Configでロボットの固定軸や足点が食い違うと、同じモデル名でも別の幾何として処理されるためである。ロボット固定データは共通に保ち、対応・重み・動作条件をConfigで管理する責務分担が自然である。

## 5. D：三つの責務を独立させられるか

### 5.1 評価した構成

```mermaid
flowchart LR
    R[ロボットモデル・固定幾何・初期姿勢] --> V[単体表示・関節角入力・FK]
    R --> C[MEVA対応設定と承認Offsetの解決]
    U[既存リターゲットUI・保存Config] --> C
    M[MEVA入力・人体基準方向・GCP] --> P[リターゲット前処理]
    C --> P
    P --> T[確定したtargetとIK設定]
    R --> I[Common IK]
    T --> I
    I --> O[stage別後処理・保存・表示]
```

図は分離案であり、実装済みフローではない。現行との差は、主に単体モデルの入口がMEVA連携資産の検証に巻き込まれないこと、役割割当や入力名の検証を対応層へ置くことである。solverを機種別に作り直す提案ではない。

### 5.2 MEVA対応なしで成立する範囲

| 操作 | 現状の事実 | 評価 |
|---|---|---|
| モデルをMuJoCoへ読込 | MJCF/参照meshを直接compile可能 | MEVA不要 |
| MEVA Cloudへ登録 | 基本Registryはretargeting／Offset方針省略を受理するが、宣言済み情報は検証 | 独立登録の基礎はある。機能別の利用可能状態と検証責務を分ける余地あり |
| 初期姿勢・FK | Runtimeでmodel_default／keyframe設定、mj_forward | MEVA不要。今回両機種でメモリ上の省略実験成功 |
| 単体外観表示 | NativeはRuntime経由、BrowserはRegistry→参照asset→WASM | mappingやMEVA動作なしの経路あり。ただしRegistry・Runtime検証の間接依存が残る |
| 関節角入力 | qposへの角度設定とFK、Native motionの名前・順序対応あり | 計算上独立可能。専用関節編集GUIが完成済みとはいえない |
| MEVA retarget | 対応、軸能力、承認Offset、入力、stage固有の足・Pelvis等が必要 | 独立モデル登録の後に別途成立させる機能 |

Nativeの根拠：`server/retarget/robot_motion_viewer.py:85` `RobotViewerModel.from_variant`、`:181` `apply_motion_frame`。Browserの根拠：`server/robot_browser_viewer.py:96` `browser_viewer_config`。Browser設定はmodel_path/files/initial_poseと任意motion_urlを返し、MEVA mapping自体をWASMへ渡してFKする構成ではない。

ただし、既存motion再生やIK出力にはfree Joint数、scalar Joint、hinge順等の制約がある。これらはMEVA固有情報を分離しただけでは解消しない。固定ベースや四足など未知構成の対応完了を本評価から導かない。

## 6. 既存UIを活用できる範囲

確認した実装は `app/retarget/index.html:3412` の軸表示、`:3702` `mappingForRow`、`:3718` `collectConfig`、`server/retarget_config_store.py:298` `_with_metadata`。

| 機能 | 再利用評価 |
|---|---|
| ロボットBodyの候補取得・軸能力表示 | 再利用可能。モデル定義とmapping未設定を区別する |
| MEVA部位→Body、full/axis、重み | 再利用可能。分離後も主な対応設定画面として使える |
| Configの個人保存・共有・標準選択 | 再利用可能。固定ロボットデータの複製先にしない |
| Ground Contact等の調整 | 再利用可能。ただし点と入力チャンネルの割当編集とは別 |
| 初期姿勢、主軸・副軸、足点、Pelvis役割の定義編集 | 現行リターゲットUIの保存処理では確認できない。追加編集手段が必要になる可能性 |
| Offsetの生成・承認・Manifest hash更新 | 現行はsetup/CLIと承認資産の経路。UIの対応変更だけでは完結しない |

新規登録GUIの画面設計や自動推定手順はPhase 3の対象であり、本書では必要性の境界だけを示す。

## 7. G1・K1と保存済みデータへの互換性

分離を実装する場合に保持すべき条件の評価であり、今回は変更していない。

1. Body名・Joint順・初期姿勢・ローカル軸を変えずに責務を移す。Offset値が同じでもfull/axisの承認組は別である。G1の追加UpperLeg full対応とK1のprimaryのみの手を保持する。
2. G1 Pelvis=`pelvis`原点、K1 Pelvis=`Trunk`原点の対応点を保持する。単純に「rootとPelvisは同じ」と一般化しない。
3. 足点名・順序・座標とCA/FF分類を保持する。G1のsphere_centers_compatibilityとK1のbox_bottom_cornersを分離の名目で統一しない。由来比較はPhase 2。
4. `offset_fingerprint` はretargetingオブジェクト全体をhashするため、ファイルを移すだけでも同一JSON構造を再構成しなければ旧承認との照合が変わる。旧Manifest／Config読取、承認資産、remote Workerのモデル解決も同時に確認する必要がある。
5. 保存targetはBody-local点、対応順、初期qpos等の意味を持つ。現行 `main_prepare.py:473` `prepare_main_ik_from_target` の照合を弱めて古い結果を黙って再解釈しない。
6. 既存仕様の前処理→target→Common IK→stage別後処理を維持する。Postと後処理を混同せず、分離に伴って未実装のPost Anchoringを有効化しない。

既存2機種の出力が変わらないことの確認には、将来の実装時に同じ入力・Configでtarget、Offset、IK結果、足点・Pelvis位置、Viewerを比較する必要がある。本Phaseでは実装前後比較を行える変更自体を作っていない。

## 8. 実行確認・未確認・補足訂正

### 8.1 読み取り専用の分離実験

既存 `.venv/Scripts/python.exe -B` を使用。Registryのruntime robot辞書をメモリ上で取得し、`retargeting`、`retarget_assets`、`ui` を除いたコピーを `load_robot_runtime_definition` に渡した。Config/mapping/MEVA動作は渡していない。初期qposでFK後、最初のhingeを+0.1 radして再度FKした。

| 対象 | compile | Body数（world除く） | FK有限値 | Body回転行列の最大要素変化 |
|---|---|---:|---|---:|
| G1 g1_29dof | 成功 | 30 | 成功 | 0.09983341664682815 |
| K1 k1_22dof | 成功 | 23 | 成功 | 0.09983341664682815 |

Runtime内ではPelvis基準のroot fallbackが依然生成される。従ってこの実験は「MEVAの対応データなしにモデルFKができる」根拠であり、「RuntimeクラスからMEVA概念が消えている」証拠ではない。Registryは元の実ファイルを解決済みであり、Offsetファイル欠落時の登録成功を試したものでもない。ファイルは削除・上書きしていない。

### 8.2 未確認事項

- モデル内数値のメーカー原本との差、変更理由、URDF→MJCFの過去の生成手順。Phase 2に残す。
- メタデータ分離後のRegistry/API/Workerの実動作。今回は分離を実装していない。
- Native/Browser GUI操作、全関節・全姿勢、Primary/Main/Postジョブの再実行・品質比較。
- 任意keyframe、足のないモデル、四足、固定ベース、ball/slide主体の全経路適合性。
- バンドル済みブラウザコードとの完全一致。UI評価はソース上の定義・保存処理の静的確認。

### 8.3 追加データ契約レポートの訂正事項

前レポート `PHASE_1_1_DATA_CONTRACT_ADDENDUM.md` の「retarget_assets.meva_offsets」の表で参照キーを `path` と記したが、**実装上のキーは `file`**。`robot_registry.py:350` と両Manifest`:30`が根拠。またSHA256は入力を小文字化してから検証する（`:354`）ため、入力時に小文字だけを受理するという記述は厳密ではなかった。本書で訂正し、依頼範囲を保つため既存レポート自体は変更していない。

### 8.4 成果物と停止範囲

成果物は本書のみ。既存Phase 1-1本編と追加レポートは作業前後のSHA256一致で不変を確認する。追跡ファイルの差分とGit statusも確認する。調査後はここで停止し、分離実装、Phase 2、Phase 3、コミット・プッシュを行わない。

## 9. 具体的な変更案（追加：2026-12-16）

### 9.1 状態・合意した範囲

**方針は合意済み。段階1の旧Manifest互換resolverを2026-12-17に追加した（§10）。新profileファイル読込・本番経路切替など、それ以外の構成・インターフェースは提案段階。** 以下は2026-12-16時点の変更案で、第8節までの調査事実は維持する。

合意した方針は「ロボット固有情報を残し、MEVAとの対応・補正・入力処理を分離する」。今回の成果物は文書のみ。公開データセット対応は将来の可能性であり、特定データセットの選定、インポータの実装、自動登録GUI、Phase 2/3の開始は含めない。

目標とする動作は次のとおり。

1. MEVA連携設定やOffsetがなくても、ロボットを登録・選択し、単体表示・FKできる。
2. MEVAリターゲットを開始するときにだけ、対応・補正・MEVA入力条件を検証する。不足していれば、ロボットの不正とは別の連携エラーとして示す。
3. 既存G1/K1は同じ入力・設定で同等のtargetと姿勢を生成する。既存の保存データを一括移行・上書きしない。

### 9.2 データを三つの場所に分ける

| 所有者 | 残す／置く情報 | 提案する場所 |
|---|---|---|
| ロボット定義 | モデル・mesh、関節、root、初期姿勢、出力順、Body主軸・副軸、固定点、足裏点座標と高さ、表示情報 | 現行の機種ディレクトリとManifest。独立のロボット定義ファイルを重複作成しない |
| 入力骨格とロボットの連携定義 | 入力骨格ID/版、Pelvis等の役割割当、足点→CA/FF割当、承認Offset参照 | 新規 `server/robots/<maker>/<robot>/retarget_assets/meva/profile.json`。複数Variantの設定を収容 |
| 利用者のリターゲットConfig | source→Bodyのmapping、full/axis、重み、solver・接地調整、連携定義の選択 | 現行の標準／個人／共有／Capsule Configを利用 |

`profile.json` は固定の連携条件をまとめるファイルで、mappingやIK重みの第二の原本にはしない。Mappingの原本はConfig、承認済みの対応集合はOffset assetとし、役割を区別する。

`approved_offsets.json` は**現行の場所・内容を当初維持する**。分離のための一括再生成はしない。変更するのは参照・検証の所有者である。

### 9.3 ロボットManifestの扱い

提案する新規記述では、ロボット固有情報を `robot_semantics` にまとめる。内容は現行 `retargeting` のtarget_geometry、terminal_semantics、foot_contacts等を引き継ぎ、軸・座標・点名・点順の数値は変えない。`ui` とモデル情報も維持する。

- `retargeting.landmarks.pelvis_reference` は「固定点の座標」と「MEVA Pelvis役割」に分割する。前者は `robot_semantics.landmarks.<point_id> = {body, local_position}`、後者はprofileからpoint_idを参照する。point_id案は `base_reference`。rootを一律にPelvisとして扱わない。
- 足点のCA/FFを含む既存名は保存targetとの識別子なので変更しない。新しい接地処理はその文字列の接頭辞ではなくprofileの明示割当を読む。点名がCA/FFでも、ロボットloaderは単なる識別子として扱う。
- 旧 `retargeting` は互換入力として受理する。新旧を両方宣言して内容が異なる場合はエラーとし、黙って片方を優先しない。
- 既存G1/K1 Manifestを新形式へ書き換えるのは、互換読込と回帰確認の後の別工程とする。当初はメモリ上で責務を分け、物理ファイルの移動を最小限にする。

新キーを含むManifestのschema版は、旧版読込を維持した上で別版として導入する案。具体的な版番号は実装時に確定する。旧loaderが新キーを無視して動いてしまう運用は避ける。

### 9.4 連携profileの具体例

以下はG1の構造例であり、そのまま登録する完成設定ではない。右足を含む全使用点の割当と実SHA256が必要。

```json
{
  "schema_version": "1.0",
  "source_skeleton": {
    "id": "meva",
    "geometry_version": "meva-canonical-geometry-1.0"
  },
  "variants": {
    "g1_29dof": {
      "roles": {
        "pelvis_reference": {"robot_landmark": "base_reference"}
      },
      "contact_channels": {
        "left": {
          "CA_ypos": "left_ca",
          "CA_yneg": "left_ca",
          "FF_ypos": "left_ff",
          "FF_yneg": "left_ff"
        }
      },
      "offset_asset": {
        "policy": "approved",
        "file": "approved_offsets.json",
        "hash_algorithm": "canonical-json-sha256-v1",
        "sha256": "<承認済みassetの実ハッシュ>"
      }
    }
  }
}
```

profile内のfileはprofileの親を基準とし、許可ディレクトリ外を拒否する。現行Manifestのfileは機種ディレクトリ基準なので、互換resolverで明確に区別する。K1は同じ形式でk1_22dofを定義し、固定点の参照先はTrunk上の現行点を引き継ぐ。

Configには `retarget_profile`（例：`meva`）という選択IDを追加する案とする。パスを利用者Configへ直接持たせない。既存の `source` は実行時のCapsuleファイル・時間軸情報なので流用しない。旧MEVA実行経路のConfigでIDが欠ける場合のみmevaと解釈する。新しい外部入力経路でIDを省略してMEVAに推測fallbackすることは禁止する案。

profileの解決・検証は、新規の小規模モジュール `server/retarget/retarget_profile.py` に集約する案。プラグイン基盤や汎用クラス階層は導入しない。

### 9.5 ロボット読込と連携検証を分ける

| 変更対象 | 具体的変更 | 維持すること |
|---|---|---|
| `server/robot_registry.py` | 基本登録ではモデル情報・ロボット固有情報のみ検証。MEVA assetのファイル存在／policy検査はprofile resolverへ移す。旧Manifestの連携部分は互換resolverが読む | ID、パス安全性、モデル存在、Variant選択の検証 |
| `server/retarget/robot_runtime_definition.py` | モデル・軸・固定点・足幾何を構築。MEVA Pelvis役割を必須プロパティにせず、source_segment名によるHand/Foot適合検証を連携層へ移す | MuJoCo compile、関節数、軸の有限性、ロボット上の参照実在検証 |
| `server/retarget/retarget_profile.py`（新規案） | profile／旧Manifestの解決、役割割当、チャンネル割当、入力骨格とロボット能力の適合検証、MEVA実行の事前検査 | 未承認・不一致を拒否する現在の安全性 |
| `server/retarget/robot_model_info.py` | ロボット能力情報の生成と、任意Configからのanalytic情報付加を内部的に分ける | 既存UIレスポンスを必要以上に変更しない |
| `robot_motion_viewer.py` / `robot_browser_viewer.py` / `api/retarget_robot_api.py` | 単体表示は基本ロボットloaderだけを利用することを確認・必要箇所修正 | motionなし表示、初期姿勢、既存再生契約 |
| `api/retarget_config_api.py` / `api/retarget_run_api.py` | Configのprofile選択を保持し、実行時に対応条件を解決。model_availableとretarget_readyを区別して失敗理由を返す | 現行Config保存・実行入口、Capsule固定ロボットの制約 |

基本ロボットの不正な軸や点は引き続きロボット定義エラーとする。「MEVAに依存しない」ことを理由に、ロボット固有情報の検証まで無効にしない。

### 9.6 Offset処理の変更

`server/retarget/check_offsets.py` の承認読込は、Manifestから直接MEVA参照を取る代わりに解決済みprofileを受け取る。生成計算は既存関数を再利用し、まずMEVAについて計算式と結果を維持する。

1. MEVA固定方向表・終端意味・座標変換定数は、MEVA入力定義から与える。汎用のQuaternion／フレーム計算関数にMEVA部位名を直接埋め込まない。
2. 読込結果を「Body別Quaternion」だけでなく、**選択した(source,target,mode)に対応するQuaternionとaxis情報**として返す内部形式にする案。`mapping_tasks.py`、`primary_prepare.py`、`main_prepare.py` はこの解決結果を使用する。追加対応のdetailsが選択に追随しない現状の曖昧さを取り除く。
3. schema2.1 assetは旧形式として読み、現在のdetailsからaxis情報を得る。新しいasset形式を導入する際は別schemaにし、旧assetを黙って書き換えない。
4. 旧fingerprint検査では、元のretargeting JSONを保持して現行hashを再現する。新しいロボットメタデータから似たJSONを推測して旧hashを作らない。元データを保持できない移行では明示的な再承認が必要。
5. 将来の新fingerprintは入力骨格ID/版、算出アルゴリズム、モデル参照集合、実際に使用した初期姿勢・ロボット軸・対応組を対象にする案。足のGCP調整やIK重みを回転Offsetの再承認理由にしない。参照集合のhash方法は実装前に定義する。

承認CLIのfile参照とhash表示もprofileに対応させる。通常IK内の自動再生成は禁止したままにする。分離の初回実装でschema2.1を新assetへ一括変換する必要はない。

### 9.7 MEVA入力処理の分離

新規 `server/retarget/meva_input.py` をMEVA入力の入口にする案。既存 `meva_schema.py`、`meva_canonical_geometry.py`、BIN読込を再利用し、CSV列の定義・Quaternion列解釈・複合部位・入力座標解釈を各consumerから入口へ集約する。既存BIN機構を作り直さない。

入口の内部出力案は以下。新しい保存ファイル形式を追加するのではなく、target生成へ渡すメモリ上の値とする。

| 値 | 契約案 |
|---|---|
| source_skeleton_id / geometry_version | 入力骨格とローカル部位フレームの識別。データセット名だけを識別子にしない |
| segment_names / world_quaternions | `(S,)` と `(N,S,4)`、wxyz、有限・正規化。部位ローカルの意味は識別された入力骨格に従う |
| landmark_positions | 必要な名前付き点のWorld XYZ、m。存在しない点をゼロで補わない |
| time / source_frame_float | 秒と元入力グリッドとの対応。同期Capsuleの現行意味を保持する |
| contact_channels | 名前付きCA/FF等と利用可能性。値がないことを接地確率0とは扱わない |

外部入力は最終的に+X前/+Y左/+Z上、m、wxyzに正規化する案。ただし**世界座標の正規化は、部位ローカルフレームの統一とは別**。同じ座標系へ変換しただけでMEVA用Offsetを再利用しない。既存MEVA経路に新たな90度変換を重ねず、現在の入力値と目標Quaternionを一致させる。

主なconsumerは `primary_target.py:25` `build_primary_target`、`mapping_tasks.py:122` `segq`、`primary_prepare.py`、`main_calibration.py`。旧CSV直接呼出しは互換入口として残し、同じMEVA入力関数へ委譲する。

公開データセット用の入口は今回は実装しない。GCPを持たない入力はMEVA用Main接地処理をそのまま実行できない。必要機能の入力不足を明示し、接地を省略する別処理や推定を導入するかは対象決定後に検討する。黙って疑似GCPを生成しない。

### 9.8 足・Pelvis・stage処理の変更

- `foot_support.py` はロボット足幾何のみを解決する。`main_calibration.py` 等はprofileからPelvis役割を取得して、その固定点のFKを使う。
- `special_coordinate_targets.py:28` のCA/FF接頭辞判定を、profileが解決した点→チャンネル配列へ置き換える。最低点の選択・GCP補正・Z補正の数式は維持する。旧profileがないMEVAデータでは互換resolverが現在の接頭辞規則から同じ割当を作る。
- `main_prepare.py` はtarget内の固定点を、ロボット幾何と解決済み役割に対して照合する。Common IKのBodyPointPositionTaskやXYZ重みの契約は変更しない。
- Primaryの初期heading、root Z補正、MainのGlobal Contact Anchoring、Postの実行順は維持する。分離作業に別の数値改善を混ぜない。

### 9.9 既存UI・保存・remoteへの影響

Mapping画面、full/axis、重み、Config保存を継続利用する。まず追加する表示は、ロボット単体の利用可否とMEVA連携の不足理由。入力がMEVAだけの間は一般利用者にprofile選択欄を必須表示しない。主軸・足点を編集する新規GUIは本変更案の初回実装範囲外。

新規Run snapshotには解決したprofile ID/版/hashを記録する案。再利用Configは選択IDを持ち、実行時に最新解決した版をsnapshotへ固定する。過去snapshotを再実行する際に版が再現できなければ、不一致を明示し、最新profileへ黙って置換しない。

関連対象は `server/retarget_config_store.py`、`server/ik_contract.py`、`server/remote_ik_client.py`、`server/ik_execution.py`。remoteではprofileも固定Robot資産の一部としてidentityと照合対象に追加する。localだけ通ってremoteが別定義を使う状態を避ける。旧job契約は旧版として受理するか明示拒否し、新版要求を無視するWorkerへ送らない。

### 9.10 実施順序と完了条件（未実施）

| 段階 | 作業単位 | 次へ進む条件 |
|---|---|---|
| 1 | 旧Manifest互換resolverを追加済み（§10）。本番呼出しは未切替 | G1/K1の役割・足点・asset参照の一致と、既存の全28承認対応の再計算一致を確認 |
| 2 | 単体Registry/RuntimeモードとViewer経路を追加済み（§11） | 欠落Offset・不正なMEVA基準点でも単体読込可能。リタゲの既定検証とロボット幾何検証を維持。40件の関連テスト成功 |
| 3 | Offsetと対応検証をprofile経由に切替。UI/API/snapshot/remoteを追随 | G1の16承認組・K1の12承認組、選択axis、旧Config、Worker identity照合が一致 |
| 4 | MEVA入力入口、Pelvis役割、足点チャンネル解決を切替 | 同じ入力から同じ時間軸・Quaternion・scale・GCP選択・targetを生成 |
| 5 | 既存モデルで実行比較・仕様更新。必要ならG1/K1の宣言を新形式へ変更 | 同条件のPrimary/Main/PostとViewerの回帰確認。旧workspaceデータを変更せず読める |

主要な検証は、ファイルの配置だけでなく挙動の境界に置く。隔離した一時テストデータで、MEVA profile欠落、未承認mapping、不正Body、不正軸、旧asset、profile版不一致を確認する。実workspaceのファイルを欠落させてテストしない。

数値比較ではOffsetはQuaternionの符号同値を考慮し、target／足点／時間対応は要素単位で比較する。IK結果は同じ依存ライブラリ・solver設定で比較し、丸め誤差以外の差が出たら原因を説明してから進む。許容誤差を後から広げて差を隠さない。K1の同梱標準Configがないため、再計算比較用の代表Config・入力は実装開始時に特定する必要がある。

実装時に更新する仕様は本書の提案状態、`server/robots/README.md`、`docs/ik-target-interface.md`、`docs/special-coordinate-processing.md` の関係する境界・実装状況。現時点ではそれらを実装済みへ変更しない。

### 9.11 今回の成果と保留事項

今回決めたのは具体的な分離案と順序であり、実装の開始ではない。最小の着手単位は段階1の「旧定義を同じ意味に解決するprofile resolver」。大規模なモデル移動、数値の再調整、全データ移行を先行させない。

実装前に確定する項目は、新Manifest／assetのschema版、profile版の保管方法、新fingerprintの参照集合hash、K1の回帰用入力・Config。公開データセットの骨格・単位・基準姿勢・接地情報は、対象が決まった段階で確認する。本提案だけで任意データセット対応を保証しない。

## 10. 段階1：旧Manifest互換resolver（2026-12-17）

### 実装した範囲

`server/retarget/retarget_profile.py` の `resolve_retarget_profile(record, profile_id="meva")` を追加。profile_idは明示指定を必須とし、MEVA以外・未指定をMEVAへ推測変換しない。Registryで解決したRobotVariantから次の値を読み取り専用で返す。

- profile ID、MEVA canonical geometry版、Variant ID、由来 `legacy_manifest`。
- Pelvis対応Bodyとローカル位置。旧landmarks省略時は現行と同じroot原点。
- 左右の足点ID→MEVAチャンネル。元の点順を保持し、現行のCA/FF接頭辞規則と一致させる。
- Offsetのpolicy、解決済みパス、SHA256、hash方式。既存Registryの資産参照検証を再利用する。
- 旧retargeting JSONの独立コピー。旧fingerprint用の値を再構成・丸め・移動しない。

`missing`と`none`を区別する。未宣言Offsetを承認済み・恒等補正とは扱わない。asset参照の検証と、asset内容・fingerprint・対応範囲の承認検証は別である。このresolverの成功だけで「MEVA実行可能」と判定してはならない。Body実在・幾何・Offset内容の検証は現在のRuntime／Offset loaderに残る。

返却dataclassの属性はfrozen。`legacy_retargeting`の入れ子辞書は呼出しごとのdeepcopyで、元Registryや別の解決結果には影響しない。深い不変オブジェクトとは扱わない。

### 今回切り替えていない範囲

本番Registry、Runtime、Offset loader、IK、Viewer、保存Config、Worker、UIからの呼出しは追加していない。新 `profile.json` の自動探索・読込や、新Manifestへの移行も未実装。新 `robot_semantics`／`retarget_profiles` 宣言をこの旧版adapterへ渡した場合は明示拒否する。新schemaは別工程で決定する。

従って、G1/K1のモデル・Manifest・承認Offsetを変更せず、従来のリターゲット経路をそのまま維持する。段階2以降で検証責務と実際の呼出しを切り替える。

### 検証

`python -B -m unittest server.retarget.test_retarget_profile server.retarget.test_robot_runtime_definition server.test_robot_registry`：19件成功。

新規テストはG1/K1のRuntime基準点・asset参照・足点順の一致、独立コピー、旧root fallback、missing/none、未知profile、不正な旧定義、参照の逸脱・欠落・不正hash方式を確認する。変更しない本番経路の全モーションIK再実行を保証するテストではない。

既存の読み取り専用検証 `prototypes/robot-registration/verify_existing_models.py` で全28対応のOffsetとfingerprint、入力ファイル非変更を再確認済み。G1の16組の最大差は2.22e-16、K1の12組は0。検証に生成・承認CLIやworkspace書込みを使用していない。

### UIの確定方針

Retarget画面の最下部にRobot Managementを配置し、モーダル内で新規・編集・削除・管理を行う。B案の中央説明文・右側ボタン、既存の日英切替を採用する。今回の段階1では画面を実装しない。

「編集・削除」は将来UIの機能要件であり、現在の標準G1/K1や参照中データを無条件に上書き・削除する許可ではない。対象の所有権・参照状態・固定モデル方針に沿った操作条件を登録バックエンド実装時に定める。

## 11. 段階2：単体読込と連携検証の境界（2026-12-17）

### 実装内容

Registryの `load_registry` / `resolve_variant` / `public_catalog` とRuntimeの `load_robot_runtime_definition` にキーワード `validate_meva` を追加。既定値はTrueで、従来のリターゲット呼出しは変更しない。単体用呼出しだけFalseを明示する。

- Registryの単体モードは宣言されたMEVA Offsetの参照検証を後段へ延期する。宣言内容を消去・修復・承認せず保持する。モデル・パス・ID・UI軸等の既存検証は継続する。
- Runtimeの単体モードはMEVA用Pelvis役割を解決せず、`pelvis_reference=None` とする。関節・root・初期姿勢・出力順・主軸／副軸・足の固定幾何は検証する。
- 単体Runtimeの `validate_config` は明示拒否し、MEVA実行時に通常Runtimeを読み直すことを要求する。
- 単体Registryで得たrecordを `validate_retarget_config` に渡しても、宣言済みOffsetの検証を再実施する。単体モードによる検査回避を許さない。
- Nativeの `RobotViewerModel.from_variant` とBrowser Viewerのconfig/asset入口、カタログAPIを単体経路へ切り替えた。Browser configではPythonによる基本モデル検証も実施し、読み込めないモデル・不正幾何を422として返す。asset配信の参照ファイル制限は維持する。

この段階は入口の分離であり、全リターゲット検証をprofileへ移し終わったわけではない。新profileファイル、Offsetのprofile経由切替、source_segment検証の移管は後続工程。Registryのカタログに表示されることはMEVA実行可能を意味しない。利用可能状態を示す管理UIは未実装。

### 互換性と検証結果

隔離したTemporaryDirectoryの小型モデルを使用し、実workspace・標準ロボットを欠損させず検証した。

`python -B -m unittest server.retarget.test_model_only_loading server.retarget.test_retarget_profile server.retarget.test_robot_runtime_definition server.test_robot_registry server.test_robot_browser_viewer server.retarget.test_robot_motion_viewer server.test_robot_viewer_launcher`：40件成功。

- Offset欠落・不正MEVA基準点を持つモデルでもカタログ、Browser config、許可asset配信、Native読込が成功。
- 同条件のリタゲ検証、未知Body、ゼロ軸、不正足定義、DOF不一致、モデル欠落は拒否。
- G1/K1の通常／単体Runtimeで出力順・初期qpos・軸・可動範囲・body変換・足幾何が一致。共通の3姿勢でFK位置・回転が配列完全一致。
- G1/K1の通常／単体カタログとBrowser configの内容が一致。既存Viewerテストも成功。

段階2後にも読み取り専用検証を実施し、G1の16組・K1の12組のOffset再計算を確認済み。最大差はそれぞれ2.22e-16と0、asset hashと全fingerprint項目が一致し、検証対象ファイルの前後hashも一致した。今回の40テストとOffset検証は、全モーションのPrimary/Main/Post再実行ではない。

変更は読込・検証・Viewer入口に限定。モデル、Manifest、承認Offset、Config、既存結果は変更していない。Mainは前処理→Common IK→Global Contact Anchoring、Postはtarget生成→Common IKであることを実行コードと既存仕様で照合した。これらの処理・target契約・数式は変更しないため、既存stage実装状況表は維持する。

Robot Managementの配置・モーダルCRUD方針は§10のまま。今回、登録・編集・削除画面やファイル投入機能は追加していない。
