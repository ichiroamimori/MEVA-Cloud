# Phase 2 追加調査：メーカー公式公開データとの比較

調査日：2026-12-17 JST。対象：G1 29DoF、K1 22DoF。既存ファイルは変更しない。

## 1. 結論

**両機種とも、現在使用中のモデルと内容が一致するメーカー公開版を特定できた。**

| 対象 | 比較結果 |
|---|---|
| G1 URDF | Unitree公式 `unitree_ros` の対象ファイルと生バイト完全一致 |
| G1 MJCF | 同公式ファイルとCRLF/LFの改行差だけ。定義内容は一致 |
| G1メッシュ | 現在フォルダにある167個のメッシュすべてが同公式版と生バイト一致。使用中MJCFが参照する36個もすべて一致 |
| K1 URDF・MJCF | Booster公式初期公開コミットの対象ファイルと生バイト完全一致 |
| K1メッシュ等 | 同初期公開版のK1フォルダ全56ファイルが同じ相対パス・生バイトで一致（メッシュ52個とモデル4個） |

この結果から、対象版との比較では、関節名・軸・可動範囲・座標・初期姿勢・衝突定義・メッシュスケールなどにMEVA独自の内容変更は見つからない。G1 MJCFの改行差を除く。MEVA用Manifestと承認Offsetは公式セットにない追加ファイルである。

ただし、内容一致は当時のダウンロード操作そのものを証明しない。取得日・取得経路までは確定していない。また、メーカーの最新版全体と同じという意味ではない。K1には後述の公式更新がある。

前回の [PHASE_2_MODEL_COMPARISON.md](PHASE_2_MODEL_COMPARISON.md) はローカル資料だけの調査記録として保持した。その「原本未確認」は、本追加調査で上記範囲について解消した。ユーザーの既存ファイルを変更しない指示に従い、本追補と証拠ファイルを新規作成した。

## 2. 公式公開元と固定した比較版

ブランチ名だけで比較せず、取得時のコミットIDを固定した。取得したのはモデルファイル・GitHub APIのツリー情報・履歴。公式リポジトリのプログラムは実行していない。ローカルのGit操作は読み取りのみ。

| 用途 | 公式リポジトリ／コミット | 対象ディレクトリ |
|---|---|---|
| G1主比較 | [unitreerobotics/unitree_ros](https://github.com/unitreerobotics/unitree_ros/tree/42af0795621533717003885bdcbe1c88266a1ce4/robots/g1_description)、`42af0795621533717003885bdcbe1c88266a1ce4` | `robots/g1_description` |
| G1別公開元の確認 | [unitreerobotics/unitree_mujoco](https://github.com/unitreerobotics/unitree_mujoco/tree/1eb6642e3f3fdfb7fb13a9794fd6a2dd93ea0e7d/unitree_robots/g1)、`1eb6642e3f3fdfb7fb13a9794fd6a2dd93ea0e7d` | `unitree_robots/g1` |
| K1取得時最新版 | [BoosterRobotics/booster_assets](https://github.com/BoosterRobotics/booster_assets/tree/12a97516f57469078707afb587a5f84c1cb110d1/robots/K1)、`12a97516f57469078707afb587a5f84c1cb110d1` | `robots/K1` |
| K1一致する初期公開版 | [公式初期公開コミット](https://github.com/BoosterRobotics/booster_assets/tree/486da0f864016676de6dab724fd60a8a551655d1/robots/K1)、`486da0f864016676de6dab724fd60a8a551655d1`（2025-12-05 UTC） | `robots/K1` |

G1では公式の複数リポジトリに同名ファイルがある。`unitree_mujoco` の同名MJCFは現在のモデルと異なるため、それを唯一の原本と決めつけなかった。現在のものと一致するのは `unitree_ros` 側である。

## 3. G1：変更内容とフォルダ構造を分けた確認

現行パス：`server/robots/unitree/g1/`。

- `g1_29dof.urdf` は公式とバイト一致。
- `g1_29dof.xml` はLF正規化後に一致。SHA256は `dfcfd8b41d0980695d0e75d76fdfd9965f71431a1c67afc31c8dbe730eb66c72`。
- `meshes/` 内の既存167ファイルは公式Git blobハッシュと一致。ファイル内容だけでなくモデルからの相対パスも一致する。
- MEVA側の格納先は公式の `robots/g1_description/` から `server/robots/unitree/g1/` に変わるが、内部参照を加工した証拠はない。
- 公式側にのみ存在する9ファイルは、`g1_pl.urdf`、`g1_pl.xml`、その関連メッシュ6個、`motor_info.md`。これは現行G1 29DoFの依存ファイル不足を意味しない。
- 公式との内容差候補はREADMEおよび7つの `g1_29dof_mode_*` URDFにもある。これらは現在有効な `g1_29dof` とは別モデルなので、本調査では個々の機構差を掘り下げていない。全一覧は証拠JSONに保存した。

### URDFのメッシュ参照問題は公式ファイルにも存在

公式と現行がバイト一致するため、次の組み合わせも公式の当該URDFに含まれる。

- `g1_29dof.urdf:10` の `compiler meshdir="meshes"`
- 同43行の `mesh filename="meshes/pelvis_contour_link.STL"`

既検証環境では直接MuJoCo読み込み時に `meshes/meshes/…` を探して失敗した。この原因をMEVAでのフォルダ移動・加工に帰する根拠はない。公式URDFの当該設定と使用ローダーの組み合わせにより起こる問題として扱う。公式MJCFは別途存在し、現行MJCFと一致するため、MEVAが独自変換を行わなければMJCFを入手できない、という状態ではない。

根拠：[公式URDFの該当部分](https://github.com/unitreerobotics/unitree_ros/blob/42af0795621533717003885bdcbe1c88266a1ce4/robots/g1_description/g1_29dof.urdf#L8-L43)、[公式MJCF](https://github.com/unitreerobotics/unitree_ros/blob/42af0795621533717003885bdcbe1c88266a1ce4/robots/g1_description/g1_29dof.xml)。

### 別公開元について

`unitree_mujoco` の同名MJCFにはモーター用default、damping/armature/frictionloss等があり、現行と構成が異なる。同リポジトリのメッシュも全てが同一ではない。名前だけでモデルを取り替えることは適切でない。差分は `upstream_comparison_20261217/g1_mujoco/g1_29dof.xml.diff` に保存。こちらをMEVA独自変更の基準版とはしない。

## 4. K1：現行は公式旧版と一致し、最新版は更新されている

現行パス：`server/robots/booster/k1/`。

公式初期公開版に含まれる56ファイルは、現行の同じ相対パスのファイルとすべてバイト一致した。モデル4個は `K1_22dof.urdf`、`K1_22dof.xml`、`K1_22dof-ZED.urdf`、`K1_locomotion.urdf`。残る52個がメッシュである。

一方、公式の [2026-08-28更新コミット](https://github.com/BoosterRobotics/booster_assets/commit/38a0ae84b17743a8aa21511f69ed38e7d22d1664) にはjoint/link名の統一を含む変更が記録されている。現行モデルがMEVAのGitに追加された2026-08-27より後の更新である。したがって、最新版との差をMEVA独自改造と判断することはできない。

### 公式更新版と現行版の具体的な差

比較方向は「現行＝公式旧版 → 取得時の公式更新版」。名称対応はMJCFの木構造・出現順に基づいて照合し、正規化後の残差も確認した。

| 項目 | 現行（公式旧版） | 公式更新版 | 影響 |
|---|---|---|---|
| root名 | `Trunk` | `trunk` | 現行Manifest等の参照にそのままは一致しない |
| 頭body | `Head_1`, `Head_2` | `aahead_yaw_link`, `aahead_pitch_link` | リンク名による対応設定に影響 |
| 手先body | `left_hand_link`, `right_hand_link` | `left_elbow_yaw_link`, `right_elbow_yaw_link` | 同上 |
| 足先body | `left_foot_link`, `right_foot_link` | `left_ankle_roll_link`, `right_ankle_roll_link` | 接地設定・リターゲット設定に影響 |
| 関節名 | `AAHead_yaw` など | `aahead_yaw_joint` など | 22可動関節の名前が異なる。actuator参照も対応して変更 |
| 関節軸 | 22関節 | 対応する22軸は同じ | axisの数値変更はない |
| 可動範囲 | 旧範囲 | 18/22関節で変更 | IKの制約や許容角度に影響。足首4関節の範囲は同じ |
| カメラ座標body | なし | 頭に2座標フレーム追加 | カメラ位置・姿勢を定義。可動自由度の追加ではない |
| actuator force範囲 | 旧範囲 | 脚の複数motorで変更 | 動力学・制御条件に影響し得る |
| URDF effort/velocity | 旧値 | effortは脚、velocityは22関節で数値差 | 更新MJCFと同様にモデル仕様の版差として扱う |
| メッシュ | 52個 | 52個すべてバイト一致 | 外観メッシュ自体の更新はない |

MJCFでは、名称、関節range、追加カメラbody2個を比較上正規化すると、残る属性差はactuatorのforcerangeのみだった。これはディスク上のモデルを書き換えた処理ではなく、XMLをメモリ内で比較したもの。bodyの位置・姿勢、慣性、メッシュ参照、geom、スケール、root初期位置にそれ以外の属性差は確認されなかった。結果は `k1_structure_check.json`。

代表的な可動範囲差（rad）：

| 関節（現行名） | 現行 | 公式更新版 |
|---|---|---|
| AAHead_yaw | −1 ～ 1 | −1.012 ～ 1.012 |
| Head_pitch | −0.349 ～ 0.855 | −0.314 ～ 0.794 |
| ALeft_Shoulder_Pitch | −3.316 ～ 1.22 | −2.932 ～ 1.196 |
| Left_Elbow_Yaw | −2.44 ～ 0 | −2.242 ～ 0.816 |
| Left_Knee_Pitch | 0 ～ 2.23 | 0 ～ 2.321 |

根拠：[公式更新MJCFの頭・腕](https://github.com/BoosterRobotics/booster_assets/blob/38a0ae84b17743a8aa21511f69ed38e7d22d1664/robots/K1/K1_22dof.xml#L45-L119)、現行 `server/robots/booster/k1/K1_22dof.xml:45,54,56,61,67,82,124`。22関節の全数値は `k1_joint_comparison.json`、行単位の全差分は `k1/K1_22dof.xml.diff` と `k1/K1_22dof.urdf.diff` に保存した。

更新の個々の数値の採用理由までは公式コミット説明から確定できない。「MEVAでの動作に必須の加工」とは扱わない。今回アップデートは実施していない。

## 5. MEVA側で追加されているもの

一致する公式版を基準にすると、両機種のロボットディレクトリにのみある追加ファイルは次の2種。

1. `manifest.json`：モデル選択、root、出力順、UI分類、ロボット幾何・接地点など。
2. `retarget_assets/meva/approved_offsets.json`：MEVA人体との対応に対する承認済み補正。

つまり、今回の対象モデルについては、**メーカー版のモデル本体を利用し、その外側にMEVAの統合設定を足している構成**と確認できる。設定の責務・共通化についてはPhase 1の結論を継続して使用する。対象版のモデル本体に、MEVA対応のための関節名変更や座標変更が必須だったという証拠はない。

## 6. 証拠と検証方法

証拠フォルダ：[upstream_comparison_20261217](upstream_comparison_20261217/)。

- `compare_upstream.py`：公式コミット固定、ファイル取得、内容差分、既存モデルの前後ハッシュ確認。
- `inspect_history.py`：K1対象ファイルの公式履歴を取得し、過去版と比較。
- `finalize_evidence.py`：ツリー全体の照合、初期K1の56ファイル照合、関節比較。
- `check_structure.py`：K1 MJCFの名称対応・関節範囲・カメラフレーム差を取り除いた残差をメモリ内で検査。
- `results.json`：取得コミット、モデルSHA256、ファイル一覧、既存ロボットファイル273個の前後SHA256一致結果。
- `g1_ros/comparison.json`、`k1_history/inventory.json`：ファイル単位の一致証拠。
- `k1_history.json`：公式履歴のコミットID、日付、説明、内容一致結果。

大きなメッシュは重複ダウンロードせず、GitHubの固定コミットのGit blob SHA1と、ローカルの `SHA1("blob " + size + NUL + bytes)` を照合した。既存バイナリを改行変換して一致判定することはせず、メッシュの結論は生バイトのハッシュ一致に限定した。モデルテキストでは生バイト一致と改行正規化後一致を区別した。

既存ロボット関連273ファイルは比較処理の前後でSHA256が一致。既存レポート、アプリ、モデル、設定、workspaceは変更していない。追加物は本追補と調査専用フォルダ内の取得資料・比較スクリプト・結果だけである。

本調査は静的内容比較であり、新しい公式版を読み込んだリターゲット回帰試験ではない。最新版への更新、登録処理の実装、Phase 3は実施していない。
