# G1・K1：実ファイルによるPython検証

調査日：2026-12-16。対象は開発リポジトリ内の現行定義であり、メーカー配布原本を新たに取得・比較した調査ではない。画面遷移は変更していない。

## 結論

**Pythonで、ファイル参照・コンパイル・関節構造・数値的な姿勢計算・連携定義の整合性まで検証できる。実機と同じ形状や動きであることまでは自動判定できない。**

現行MJCFはG1/K1とも検証を通過。一方、source URDFをそのままMuJoCoに渡すと、G1は参照パス解決で失敗し、K1は読み込めるが現行MJCFと同じ構成ではなかった。画面は「ファイル不足」「参照解決」「読み込み可否」「アプリの用途への適合性」を別々に表示する必要がある。

## 実行方法・変更範囲

新規調査用スクリプト：`prototypes/robot-registration/verify_existing_models.py`。既存のRegistry／Runtime／Offset計算関数を読み取り用途で再利用。標準出力にJSONを返すだけで、スクリプト自身はファイルを保存しない。

```text
.venv\Scripts\python.exe -X utf8 -B prototypes\robot-registration\verify_existing_models.py
```

実行環境はMuJoCo 3.11.0。結果を本書と同じフォルダの `PYTHON_MODEL_VERIFICATION_RESULTS.json` に調査記録として保存した。追加したのは調査スクリプトとレポート・結果JSONのみ。モデル・Manifest・承認Offset・workspace・アプリコードを変更せず、サーバやIKジョブを起動していない。`compute_offsets`、承認CLI、XML保存・変換処理は呼んでいない。

検証前後に、現行MJCFの参照集合＋source URDF＋Manifest＋OffsetのSHA256を比較。G1 40ファイル、K1 28ファイルで一致した。この集合にはsource URDFだけが参照する全メッシュは含まれず、リポジトリ全ファイルのhash監査ではない。追跡ファイルのgit diffも空だった。

## 現行実行モデルの結果

| 項目 | G1 g1_29dof | K1 k1_22dof |
|---|---:|---:|
| Registry／Runtimeの構築 | 成功 | 成功 |
| MJCF＋参照asset | 37ファイル、存在確認 | 25ファイル、存在確認 |
| mesh数 | 36 | 24 |
| Body数（world除く） | 30 | 23 |
| hinge数 | 29 | 22 |
| free Joint数 | 1 | 1 |
| nq / nv | 36 / 35 | 29 / 28 |
| 初期qposの有限性 | 合格 | 合格 |
| 初期hinge角の範囲違反 | 0 | 0 |
| 全hingeの個別FK | 29/29合格 | 22/22合格 |
| 主軸が定義されたBody | 14 | 12 |
| 足裏点のFK | 左右各4点、有限 | 左右各4点、有限 |
| 承認Offsetのhash／fingerprint | 一致 | 一致 |
| Offset再計算照合 | 16組、最大差2.22e-16 | 12組、最大差0 |

全hingeについて、他の関節を初期値に戻し、その関節だけを可動範囲の下限・中間・上限へ変更して `mj_forward` を実行。Body位置・回転が有限で、回転行列が変化することを確認した。コンパイル後のJoint軸長は全て1だった。これは個別の運動学検証であり、関節の組合せ全探索、衝突なし、動的安定性、実機の軸方向の正しさを保証しない。物理シミュレーションの `mj_step` は行っていない。

初期姿勢の足支持点World ZはG1約0.00614 m、K1約0.44831 m。数値を取得できるが、特にK1の足が地面より高いことを自動的に登録エラーとは扱わない。モデル既定のroot高さと接地基準の意味を確認するための表示情報になる。

根拠：`server/robot_browser_viewer.py:87` `browser_viewer_asset_paths`、`server/retarget/robot_runtime_definition.py:430` `load_robot_runtime_definition`、`:222` `_orientation_definitions`、`:313` `_validate_foot_contacts`、`server/retarget/check_offsets.py:951` `build_mapping_offset`、`:1180` `offset_fingerprint`。

## source URDFを直接読み込んだ結果

### G1：参照ファイルの存在確認だけでは不十分

対象：`server/robots/unitree/g1/g1_29dof.urdf`。XML解析成功、link 40、joint 39。URDF親フォルダ基準でmesh filenameの参照先は全て存在する。しかし、MuJoCoの直接compileは以下で失敗した。

```text
Error: Error opening file 'meshes/meshes/pelvis_contour_link.STL'
```

同URDF`:10`に `compiler meshdir="meshes"`、`:43`に `mesh filename="meshes/pelvis_contour_link.STL"` がある。実エラーはmeshesが二重になった参照先であり、単に「STLをもう一度追加してください」と案内するのは不適切。compiler設定と参照パスの組合せを確認する画面が必要になる。

ここでは原因候補を特定しただけで、正規化・変換・修正はしていない。パス解決後に別の問題が現れる可能性もある。現行実行モデルは同階層の `g1_29dof.xml` で、そちらの読み込みは成功している。現行G1が壊れているという結果ではない。

### K1：compile成功と用途への適合は別

対象：`server/robots/booster/k1/K1_22dof.urdf`。XML解析成功、link 23、joint 22。直接compile成功、nq 22・njnt 22・Geom 20。

一方、現行 `K1_22dof.xml` はnq 29・njnt 23・Geom 45。MJCF`:48`にはfreeのworld_jointがある。URDFを読めたというだけでは、現行の浮遊ベースmotionや出力契約の代替になったとは判断できない。Geom数の差について、どの形状が省略されたか・理由は今回詳しく比較していない。

メーカー原本との差分や変換履歴は未調査。今回の結果は「リポジトリ内source URDFの直接読み込み」の結果に限る。

## 不正入力を検出できるか

メモリ上のコピーだけに不正な指定を加え、既存検証が拒否することを両機種で確認した。

| 入力 | 検出結果 | 画面で示す対象 |
|---|---|---|
| 存在しないtarget_link `__missing_body__` | `validate_config` が拒否 | 該当mappingと指定Body名 |
| root Bodyのlocal_vectorを `[0,0,0]` にする | Runtime構築がzero-length vectorとして拒否 | `target_geometry.<body>.vector` |

原本には書き戻していない。根拠：`robot_runtime_definition.py:82` `validate_config`、`:175` `_unit_vector`。ファイルをわざと削除するテストは実施していない。

## 登録画面へ返す検証結果の分け方

以下は今回の実行結果からの提案。まだAPIや画面に実検証を接続していない。

| 検証段階 | Pythonで判定する内容 | 今回の実証／不足時の表示 |
|---|---|---|
| 入力の解析 | XML構文、モデル候補、参照名 | 両URDFを解析。どのファイルをモデルとして選ぶかは利用者が確認 |
| 参照解決 | 読込規則を考慮した実際の探索先 | G1のように「存在するが探索先が違う」を区別。元参照・基準dir・解決先・エラーを表示 |
| MuJoCo compile | モデル・meshを実際にコンパイル | 成功／失敗を実測。後続項目は失敗時に「未実行」とする |
| 構造・アプリ適合 | Joint種別、free数、DOF、出力順、初期姿勢 | 現行MJCFのRegistry照合を実証。URDF単体では登録先契約も別途決める必要あり |
| 運動学 | 初期値、範囲、単関節FKの有限性 | 全51hingeで確認。自動で「実機と同じ回転」と判定しない |
| ロボット意味情報 | Body参照、主軸・副軸、固定点・足点 | 既存Manifestの数値／構造を検証。未知モデルで欠けた意味情報を自動決定したわけではない |
| MEVA連携 | mappingと軸能力、Offset hash・再計算 | 既存承認データ28組で一致。モデル単体登録の必須条件にはしない |
| 人の確認 | 大きさ・外観・姿勢・軸の意味 | Python検証の後に3D表示。今回は目視確認を実施していない |

問題詳細に必要な情報は、少なくとも「検証段階」「対象ファイル／Body／項目」「元の指定」「解決しようとした値」「エラー」「後続で未実行の検証」。エラー文字列だけから安全な自動修復を決定しない。

補完・参照変更を行ったら、関連する前段の結果を無効にして再compileする。今回のG1は、この反復の必要性を示す実例になった。ステータスは `pass / error / warning / not_run / needs_review` 等で分け、未実行を合格として数えない。

## 未確認・限界

- 新規アップロード、ZIP展開、package URI、悪意あるパスの隔離・サイズ制限等を備えた汎用インポータは未実装。本スクリプトは信頼済みの現行2機種専用。
- 欠落メッシュ補完後の再試行やURDFからの変換保存は未実施。現在のファイルを変更していない。
- Pythonの読み込み成功はブラウザWASM Viewerでの表示成功を保証しない。ブラウザ表示・実機動作・IK収束・衝突・安定性は未検証。
- 個別のJoint端点FKは物理的な安全性評価ではない。
- K1は標準Configを新規作成せず、asset内の承認mappingを使って整合性を確認。通常IKジョブの完走検証ではない。
- エラーが発生した場合はスクリプトが機種ごとのerrorをJSONへ返す。終了コード0だけで検証成功と判定しない。

次の実装では、まず「参照解決→実compile→構造検査」の結果を問題確認画面へ渡すのが妥当。モデル単体の検証と、MEVA連携の検証を分ける既定方針は維持できる。
