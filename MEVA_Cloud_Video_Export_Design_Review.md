# MEVA Cloud 動画出力・動画変換 設計レビュー用仕様書

## 2026-09-27 合意事項・Phase 1 PoC

以下はリポジトリ調査後のユーザー合意であり、本文の候補案に優先する。
ユーザーは短い動画を実際に生成するPoCと、そのためのコード・文書追加を承認済み。
PoCの見た目を確認後、ユーザーは最小限の動画出力UI・Job・Download統合も承認済み。
第18・21節の実装前禁止事項は、この承認範囲には適用しない。

- Native MuJoCoで描画し、既存のRobot Registryと指定フレーム姿勢設定を再利用する。
- FPS変更時は動作時間を維持する。描画負荷による欠落は許さないが、意図した再サンプリングは許容する。
- 範囲は選択Stageのoutput frame、0始まり、Start/Endともinclusive。
- カメラはXY平行移動追随またはWorld fixed。Yaw/pitch/rollとroot Zには追随しない。
- 出力は元結果と別領域に新規作成する。製品UIはDownloadを基本とし、保存先選択は追加候補。
- 最初は短い動画の品質確認。UI・Job統合・長尺・Resume・Cloud/Agentは後続段階。
- 入力はCapsule `2607010001`（阿波おどり－女踊り）、Main `2609230001-01`、G1。
  完了済みMainの最終motion（後処理反映済み）の先頭10秒を使う。IK/後処理は再実行しない。
  実データは30fps・568フレームなので、範囲は0〜299、出力は300フレーム・10秒。

### PoCの実装規則

- CLI: `python -m server.retarget.video_export <motion.npz> --config <result_config.json> --end 299`。
- 必要なNPZ配列のみ展開する。関節速度・加速度などは読み込まない。既存Viewerの既定読込は維持する。
- CFRの入力区間長は `(end-start+1)/input_fps`。出力数は `ceil(duration*output_fps)`。
  非整数になる場合、動画の長さは元区間より0以上・出力1フレーム未満長くなる。時間を伸縮させない。
- root位置・関節角は線形補間、root回転は既存の最短経路SLERP。区間末尾の姿勢を保持し、範囲外を参照しない。
  関節角は範囲制限を跨ぐunwrapを行わない。補間は描画用であり、接触・力学整合を新たに保証しない。
- 最初のPoC画角はWorld azimuth=135°、elevation=-15°、FOV=42°。
  開始フレームのrootを注視点、Robot形状の大きさから距離を決め、その距離と高さを固定する。
  Robotごとの前方軸を仮定せず、front/sideの製品presetはまだ実装しない。
- RGBを同期pipeでFFmpegへ順次送る。RGB全件・中間PNG群を保持しない。
  姿勢列は選択範囲を再サンプリングして保持するため、総メモリがフレーム数に完全非依存ではない。
- FFmpegは既存インストールを利用。PoCはlibx264、CRF 20、preset medium、H.264/yuv420p、音声なし。
- `workspace/media_exports/<新規ID>/incomplete` に生成し、全動画のframe数・FPS・duration・codec・解像度を
  ffprobeで検証してから、metadata/hash/mappingとともに `complete` へディレクトリ単位で公開する。
  エラー時はincompleteに残し、既存結果や既存動画を上書きしない。Ctrl+C時はEncoderを終了する。
- `mapping.csv` は動画frame/time → Retarget frame/time → MEVA source frameの対応。
  Original VideoのPTSやVideo/MEVA同期を復元するものではない。

### 実装状況

| 項目 | 状態 |
|---|---|
| CLI・Native Renderer・NPZ選択読込・MP4生成・公開前検証 | 実装、指定Mainで動作確認済み |
| 指定Mainの720p/1080p × XY追随/World fixed | 4本生成、全frameのPTSと先頭/中間/末尾画像を確認済み |
| Web UI・Download API・既存Jobへの統合 | 実装済み（下記） |
| front/side preset・Yaw追随 | 未実装（Yaw追随は今回対象外） |
| 20,000+ frame、Resume、Worker restart、VFR/CVAT | 未検証・後続段階 |

### PoC検証結果（2026-09-27）

出力: `workspace/media_exports/20260927T094809Z_48118deb/complete/`。
全4本が300 frame、30fps、10.000秒、H.264/yuv420p、音声なし。
全1,200 frameのPTSが `k/30` と一致することを確認（ffprobe表示の丸め誤差1μs未満）。
入力NPZのSHA-256は生成前後で一致。mappingは300行、Retarget frameの端点は0と299。

| 解像度 | カメラ | 容量（byte） | 生成・検証時間（参考、秒） |
|---|---|---:|---:|
| 1280×720 | XY追随 | 762,000 | 70.3 |
| 1280×720 | World fixed | 752,345 | 115.5 |
| 1920×1080 | XY追随 | 1,260,186 | 91.8 |
| 1920×1080 | World fixed | 1,238,147 | 82.9 |

所要時間は今回の共有実行環境での参考値であり、解像度別性能の比較測定ではない。
各動画の先頭/中間/末尾の画像では、手上げを含めRobot全体が画面内に収まっている。
対象区間のroot移動幅はX約0.106m、Y約0.113mのため、長距離移動の追随検証は別途必要。
動画用テスト9件、既存Robot Viewerテスト5件が成功。
FPS変更は数値テスト済みだが、今回の実動画は30→30fps。異なるFPSでの実動画、
K1/Primary/Postの動画、長尺メモリ測定、実プロセスの中断・容量不足は未検証。
ユーザーによる見た目の評価は「悪くないです」。新規ライブラリ導入、元motionやRobot assetの変更は行っていない。

### 最小UI・Job統合

- Retarget画面の `VIDEO EXPORT` からStage（Primary/Main/Post）、完成済みResult ID、
  Start/End、FPS（1〜120、有理数可）、720p/1080p、XY追随/World fixedを指定する。
  現在の選択結果を初期候補とし、正規NPZとConfig snapshotがある結果だけを列挙する。
- 現在はMEVAサーバーのPython環境でNative MuJoCoとFFmpegを実行する。
  Local AgentやRemote Workerへの配信、処理場所の選択は未実装。
  FFmpeg/ffprobeはPATH、または `MEVA_FFMPEG_PATH` / `MEVA_FFPROBE_PATH` で指定する。
- 動画は1件ずつ実行し、実行中・待機中を合わせ8件まで受け付ける。動画処理に固定時間制限は設けない。
  既存の永続Job storeと進捗・Cancel APIを共有するが、IKの処理経路は変更しない。
- ブラウザー再読み込み後は同じCapsule/Robotの直近Jobを復元する。
  開始要求には一意IDを付け、通信エラー後の再送でも重複生成しない。
  failed/cancelledのRetryは新規Jobとして生成する。画面を閉じても処理は続く。
- Cancelは待機中にも実行中にも対応し、実行中はRenderer/Encoderのプロセスツリーを停止する。
  完了公開とCancelを同じロックで調停し、cancelledの動画はDownloadに公開しない。
- 入力NPZとConfigのhashを開始時に固定し、Worker開始時と生成後に検証する。
  完成検証後のみ `complete` へ公開し、Download APIはdoneのMP4だけを返す。
  保存先選択はブラウザーのDownload設定に従う。
- サーバー再起動時、途中Jobは既存の復元処理でfailedにする。Resumeは未実装。
  完了Jobの参照期間は既存Job storeの保持期間（7日）に従う。動画ファイルの自動削除は行わない。
  中断・失敗時のincompleteも診断用に残す。

API: `GET /api/retarget/video/sources`、`POST /api/retarget/video/jobs`、
`GET /api/retarget/video/jobs/{job_id}/download`。
状態取得と中止は既存の `/api/retarget/job/{job_id}` と `/cancel` を利用する。

検証: 動画API・時間計算・API契約・Managed Processの26テストが成功。
Primary/Main/Postの解決、未完成結果除外、二重送信、公開直前Cancel、再起動後状態、
Downloadパス制限を含む。

実画面検証（2026-09-27）:
- 指定Mainの0〜29を720p・60fpsへ変更し、60フレーム・1秒のMP4が完成。
  Job `27a71499977e4d0e8941fc6a99dbd5a9`。DownloadはHTTP 200、video/mp4、
  attachment、41,982 byteを確認。ページ再読み込み後も完成JobとDownloadを復元。
- 1080p・568フレームの生成中、31フレームの進捗表示後にCancelしcancelledへ遷移。
  Job `f0befb8ed8d94c238f6a39b8c8c81d16` にcomplete領域がないことを確認。
- Retryで0〜5へ短縮し、別Job `1d1bdfb35acb4e408517c76336751716` として完成。
- 実画面でのブラウザーエラーなし。Primary/Post/K1の実動画、長尺・容量不足、
  実サーバー再起動試験は引き続き未検証（再起動時のJob復元は単体テスト済み）。

---

## 0. この文書の目的

この文書は、MEVA Cloudの以下の機能について、**実装前にCodexが現行リポジトリを調査・レビューするための仕様整理資料**である。

- Retargeting結果（Primary / Main / Post）の動画出力
- 追随カメラを使ったRobot動画生成
- MP4 / H.264へのエンコード
- 長尺データへの対応
- Original VideoのFPS / 解像度変換
- CVAT / Annotation用Proxy動画生成
- Original Video / MEVA / Retargeting Result / Annotation frame間の対応管理
- 将来的なCloud処理 / Local処理の共通化

この段階では、**実装方式を必要以上に確定しない**。

特に以下は、現行MEVA Cloudリポジトリを確認するまでは確定しない。

- Local Media Agentを採用するか
- Local Media Agentをどの言語で実装するか
- Browser Robot Viewerを動画Rendererとして再利用するか
- 専用Rendererを別に作るか
- Cloud Workerをどの段階で導入するか
- FFmpegを同梱するか
- libx264を標準encoderとするか
- localhost helper / outbound Agent / Browser Extensionのどれを採用するか

---

# 1. 情報の区分

本文では以下の3種類を明確に区別する。

## Confirmed requirement

ユーザから明示された要求。

## Proposed design

現時点で妥当と考えられる設計案。

ただし、リポジトリ確認前に採用確定とはしない。

## Repository verification required

Codexが実際のコード、docs、依存関係、実行環境を確認しないと判断できない事項。

---

# 2. Confirmed requirements

## 2.1 動画出力

HTML上からRetargeting結果の動画出力を開始できるようにする。

対象Stage：

- Primary
- Main
- Post

最低限指定可能にしたい項目：

- Stage
- Result ID
- Start frame
- End frame
- FPS
- Resolution
  - 720p
  - 1080p
  - その他
- Camera preset
  - Follow 3/4
  - Follow front
  - Follow side
  - World fixed
- Quality
- Output format
- Processing location
- Output destination

操作：

- VIDEO EXPORT
- Progress
- Cancel
- Retry
- Download
- 必要に応じてOpen folder

---

## 2.2 フレーム精度

実時間でViewerを再生し、その画面を単純録画する方式を必須とはしない。

むしろ以下を優先する。

- 指定フレームを欠落させない
- Browser描画処理落ちによるframe skipを避ける
- 指定範囲を決定論的に描画する
- 完成動画のFPSを正確にする
- 完成動画のdurationを正確にする
- 動画生成時間が実時間より長くても構わない

例：

300 frameを生成するのに2分かかってもよい。

30 fpsで出力する場合、完成動画が正しく10秒になればよい。

---

## 2.3 長尺データ

20,000 frame以上を扱える設計とする。

以下を前提にしない。

- 全RGB frameをメモリへ保持する
- 巨大なPNG群を中間生成する
- 長時間Jobに固定時間timeoutを設定する

考慮すべき事項：

- streaming
- bounded buffer
- backpressure
- temp file
- disk space
- Cancel
- Retry
- Resume
- Agent / Worker restart
- PC sleep
- duplicate execution prevention
- incomplete outputの扱い
- concurrency limit

---

## 2.4 動画形式

基本方針：

- Container: MP4
- Video codec: H.264
- Pixel format: yuv420p
- Audio: なし
- FPS: 基本30 fps、変更可能
- Windows / Web / PowerPoint等での再生互換性を重視

画質・容量を決める主因はencoderであり、MP4 container自体ではない。

---

## 2.5 Camera

動画ではRobotを追跡するcameraを使いたい。

要求：

- 注視点はPelvisまたはrootを候補とする
- RobotのX/Y移動へ追随
- camera距離と仰角は基本固定
- pitch / rollには追随しない
- yaw追随する場合は細かな揺れを平滑化
- frame range先頭でcameraを初期化
- Follow front / side / 3/4 / World fixedを区別
- 長距離移動してもRobotが画面外へ消えにくい
- 急旋回時にcameraが瞬間回転しない
- FPSが変わってもsmoothingの時間的意味が変わらない

---

## 2.6 将来Cloud化

将来的にMEVA Cloud本体はCloud Service化する。

その場合：

- 利用者PCにMEVA Cloud本体のlocal serverを要求しない
- 動画処理専用Local Media Agent / Companion Appは候補として許容
- BrowserからPC上のffmpeg.exeを直接起動する前提にしない
- FFmpeg path等のPC固有情報をRetargeting Configへ保存しない
- Cloudから任意commandを送ってPCで実行させない
- 利用者にport管理等をさせたくない

---

## 2.7 CVAT / Annotation動画前処理

Original Videoについて、将来的に以下を行う。

- FPS変換
- Resolution変更
- H.264 MP4への統一
- Annotation Proxy生成
- Keyframe interval調整
- frame image抽出
- thumbnail生成
- 部分切り出し
- CVAT / Annotation機能への入力生成

動画前処理とRetargeting動画出力は、可能な範囲で同じJob / Media基盤を共用したい。

---

## 2.8 Frame / Timestamp mapping

最重要要求。

変換後動画とOriginal Videoの対応を失わないこと。

特にVFR動画では、単純なframe number対応だけを正規情報としない。

最低限保持したい情報：

- Annotation frame
- Output timestamp
- Original PTS
- Original timestamp
- Original frame number（可能な場合、補助情報）
- Sampling method
- Source hash
- Output hash
- FFmpeg version
- Conversion parameters
- FPS conversion rounding rule
- generated_at
- schema_version

Annotation結果を後から以下へ戻せることを目指す。

- Original Video
- MEVA data
- Retargeting result
- Primary / Main / Post output frame
- 必要に応じてsource frame

---

# 3. 現時点で推奨できる設計原則

以下は、現行リポジトリを確認しなくても、要求から比較的強く推奨できる。

## 3.1 実時間録画と動画生成を分離する

動画exportの基本概念を、

```text
frame index
→ exact motion state
→ render
→ encoder
```

とする。

Viewerの実時間playback clockやBrowser tabの描画速度を、動画のframe timingそのものとして使わない。

---

## 3.2 RGB全件保持をしない

基本pipeline候補：

```text
Renderer
→ bounded frame buffer
→ Encoder
→ MP4
```

Encoder側が遅ければRendererを待たせる。

無制限queueを作らない。

---

## 3.3 Media Jobとして抽象化する

動画出力とCVAT前処理を、可能な範囲で同じJob lifecycleに乗せる。

共通化候補：

- Job ID
- status
- progress
- Cancel
- Retry
- input identity
- output identity
- hash
- executor
- logs
- artifact finalize
- error
- timestamps

Operation例：

```text
render_motion_video
transcode_video
build_annotation_proxy
extract_frames
generate_thumbnails
```

ただしoperation名やschemaは既存Job実装確認後に合わせる。

---

## 3.4 Cloudから任意commandを渡さない

将来Local Agentを使う場合も、Cloudから以下を渡さない。

```text
shell_command
ffmpeg_command_line
arbitrary_ffmpeg_args
arbitrary_filter_string
arbitrary_absolute_output_path
```

代わりに構造化Jobを渡す。

例：

```json
{
  "operation": "transcode_video",
  "fps": 30,
  "resolution": "1080p",
  "codec": "h264",
  "quality": "high"
}
```

Worker / Agent側でallowlistされたparameterから安全なencoder argumentsへ変換する。

---

## 3.5 Frame番号だけでなくTimeを持つ

特にOriginal Videoについては、

```text
frame number
```

だけをcanonical identityとしない。

VFRでは少なくとも、

```text
PTS
time_base
presentation timestamp
```

を基準とする。

---

## 3.6 不完全artifactを正式結果にしない

基本的に：

```text
temp
→ encode complete
→ validate
→ metadata/hash complete
→ atomic finalize
→ official artifact
```

とする。

途中でCancel / crashしたMP4を完成ResultとしてUIに表示しない。

---

# 4. 現時点で未確定とすべき事項

以下は**まだ第一推奨として確定しない**。

## 4.1 Local Media Agent

将来Cloud HTMLから利用者PC上のNative FFmpeg等を使いたい場合、outbound Local Agentは有力候補。

ただし採用前に以下を確認する。

- 現在のMEVA Cloud backend architecture
- 既存Job framework
- Viewer rendererの再利用可否
- Cloud処理だけで十分なユースケース
- Local saveの必要性
- Agent installationの運用負担
- Enterprise環境でのinstall制約
- updater / signing / pairingの運用

したがって、現時点では：

**Proposed architecture candidate**

とする。

---

## 4.2 Agent実装言語

Windows-firstなら.NET系は候補だが、まだ確定しない。

確認事項：

- 現在のMEVA Cloudのlanguage/runtime
- 開発チームの保守性
- installer
- tray UI
- auto update
- process control
- signing
- cross-platform requirement

---

## 4.3 Browser Robot Viewer再利用

以下を確認するまで決めない。

- motionをexact frameで設定できるか
- requestAnimationFrameから切り離せるか
- framebufferを取得できるか
- Browser依存コードとrenderer coreを分離できるか
- offscreen rendering可能か
- MuJoCo WASM / Three.js依存をAgentへ持ち出せるか
- 専用MuJoCo rendererを作る方が小さいか

---

## 4.4 Encoder

Native FFmpegは有力候補だが、次は未確定。

- libx264を標準にするか
- hardware encoderをどの程度使うか
- FFmpegをAgentへ同梱するか
- user-installed FFmpegを利用するか
- Cloud Workerではどのbuildを使うか

---

# 5. Camera contract案

## 5.1 World Fixed

```text
camera position = fixed
look-at = fixed
```

Robotが移動してもcameraを動かさない。

---

## 5.2 Follow Translation

Robot root / pelvisのX/Yのみ追う。

frame range先頭を基準：

```text
P0 = target position at start frame
C0 = camera position at start frame
T0 = look-at at start frame
```

frame k：

```text
d = (Px - P0x, Py - P0y, 0)

camera_position = C0 + d
look_at         = T0 + d
```

Robot yawではcameraを回さない。

---

## 5.3 Follow Yaw

X/Y translationに加え、Robot heading yawへ追随する。

pitch / rollは使わない。

Robot forward vectorをground planeへprojectしてyawを得る。

ただしRobotのforward axisを決め打ちしない。

RepositoryでRobot definition / Viewer実装を確認する。

---

## 5.4 FPS非依存smoothing

frame単位固定係数ではなく、時間定数を使う案。

```text
alpha = 1 - exp(-dt / tau)
```

これにより30 fps / 60 fpsでsmoothingの時間的意味を概ね維持できる。

angleはwrapを考慮する。

急旋回についてはmaximum camera angular velocityを別途設定する案もある。

具体値は実映像で調整する。

---

## 5.5 Preset

候補：

```text
follow_front
follow_side_left
follow_side_right
follow_3_4_left
follow_3_4_right
world_fixed
```

ただしUI上は必要以上に選択肢を増やさない。

---

# 6. Frame / Timestamp contract案

## 6.1 frame_space

候補：

```text
retarget_source
retarget_output
video_source
annotation_output
```

実際の既存命名へ合わせること。

---

## 6.2 Start / End

内部表現として、

```text
[start_frame, end_frame)
```

を候補とする。

例：

```text
start = 100
end   = 400
```

なら300 frame。

ただし、既存MEVA Cloudの`end_frame`がinclusiveなら勝手に変更しない。

特にPostの既存schemaとの整合性を確認する。

必要なら、

- UI: inclusive
- internal media contract: exclusive

の変換も検討する。

---

## 6.3 Output FPS

floatではなく可能ならrationalとして保持する。

例：

```text
30/1
30000/1001
```

---

## 6.4 CFR

Output frame kの理想presentation time：

```text
t = k / output_fps
```

---

## 6.5 VFR

Original timestampを、

```text
frame_index / nominal_fps
```

だけから作らない。

Original PTSとtime baseを保持する。

---

## 6.6 duplicate / dropped frames

FPS変換時には、

- 1つのOriginal frame / timestampが複数Output frameへ対応
- Original frameがOutputへ採用されない

ことがあり得る。

これをerrorとして扱わず、mapping sidecarに明示する。

---

## 6.7 MEVAとの同期

重要な未確認事項。

Original VideoとMEVA dataの同期には、FPSだけでは足りない可能性がある。

概念上：

```text
video_time = a * meva_time + b
```

のようなtimeline mappingが必要になる可能性がある。

確認すること：

- capture start offset
- device timestamp
- source clock
- existing sync metadata
- drift correction
- source→output interpolation metadata

これらが存在しない場合、

**Annotation frameからMEVA frameへ完全に正確に戻せると断定しないこと。**

---

# 7. Job contract案

以下は概念案。

既存Job frameworkがある場合はそちらへ合わせる。

```json
{
  "schema_version": "1.0",
  "job_id": "...",
  "operation": "render_motion_video",

  "source": {
    "type": "retarget_result",
    "id": "...",
    "sha256": "..."
  },

  "robot": {
    "id": "...",
    "version": "..."
  },

  "retarget": {
    "stage": "main",
    "result_id": "...",
    "frame_space": "retarget_output",
    "start_frame": 100,
    "end_frame": 400
  },

  "timing": {
    "source_fps": "30/1",
    "output_fps": "30/1"
  },

  "video": {
    "width": 1920,
    "height": 1080,
    "codec": "h264",
    "pixel_format": "yuv420p",
    "quality": "high"
  },

  "camera": {
    "preset": "follow_3_4"
  },

  "destination": {
    "type": "local_alias",
    "alias": "default_exports"
  },

  "execution": {
    "processing_location": "auto",
    "attempt": 0
  },

  "status": "queued",
  "progress": {
    "phase": "queued",
    "completed_frames": 0,
    "total_frames": 300
  },

  "created_at": "...",
  "started_at": null,
  "completed_at": null,
  "error": null
}
```

---

# 8. Output artifact案

Jobごとの候補：

```text
output.mp4
metadata.json
manifest.json
thumbnail.jpg
mapping.csv
worker.log
```

必須 / optionalは実装時に確定する。

## Naming

内部storageではJob ID基準を候補とする。

```text
/jobs/{job_id}/...
```

Human-readable filenameは別に生成可能。

---

# 9. Local Media Agentを採用する場合の注意

## 9.1 outboundを候補にする理由

最終Cloud化で、

```text
Agent → Cloud
```

のoutbound connectionなら、利用者PCへのincoming connectionを要求しなくて済む。

ただしこれも最終確定ではない。

---

## 9.2 localhost helper

PoCとしては簡単な可能性がある。

一方で最終製品では、

- port
- CORS
- Origin validation
- localhost attack surface
- Browser lifecycle

などの考慮が増える。

Phase 1だけで使う可能性は残す。

---

## 9.3 Browser Extension + Native Messaging

技術的には候補になり得る。

ただし、

```text
Web App
+ Extension
+ Native Host
```

の3要素になり、配布 / 更新 / Browser差異が増える。

特段の既存理由がなければ優先度は低い。

---

# 10. Security上の注意

Local Agentを導入する場合は特に重要。

## 10.1 Arbitrary command禁止

Cloudからshell commandを受け取らない。

## 10.2 FFmpeg args

arbitrary argsを受け取らない。

固定schemaからAgent内部で生成する。

## 10.3 Path

Cloudから任意absolute pathを指定させない。

Agent側のlogical aliasを使う案：

```text
default_exports
project_exports
```

## 10.4 Path traversal

filename / relative pathをsanitize。

`../`等は禁止。

## 10.5 Job replay

Job ID、execution ID、lease、expiry等を使いduplicate executionを防ぐ。

## 10.6 Signed URL

source / upload URLは期限付きにする。

## 10.7 Local-only処理

ローカル動画をCloudへ送らず、status / hash / metadataだけ返すmodeを許容できる設計にする。

## 10.8 Agent update

将来auto updateする場合、署名検証を行う。

## 10.9 FFmpeg

悪意あるmedia inputを扱う可能性を考慮し、

- non-admin execution
- current security updates
- working directory制限
- resource limit
- output directory制限

を検討する。

---

# 11. FFmpeg / License上の注意

法的結論はこの文書では出さない。

確認が必要な事項：

- Userが既にinstallしたFFmpegを呼び出す場合
- FFmpeg binaryをAgentへ同梱する場合
- libx264を含むbuildを配布する場合
- hardware encoderを利用する場合
- Cloud Worker containerへFFmpegを含める場合
- source / notice / license obligation
- H.264関連のcommercial licensing

設計とライセンス判断を混同しない。

---

# 12. Performance上の注意

RGB24の場合の概算：

## 720p

```text
1280 * 720 * 3
≈ 2.76 MB/frame
```

20,000 frame：

```text
≈ 55 GB
```

## 1080p

```text
1920 * 1080 * 3
≈ 6.22 MB/frame
```

20,000 frame：

```text
≈ 124 GB
```

したがって、

**全frameをRAMまたは大量PNGとして保持する設計を避ける。**

---

# 13. Resumeについての注意

H.264 encodeの内部stateを任意frameから完全再開することは簡単ではない。

候補：

- short job: single encode
- long job: segment単位でencode
- segment完成単位をcheckpointとする
- 最終的にconcat / remux

ただしsegment boundaryでencoder stateがリセットされるため、

- compression efficiency
- GOP
- lookahead

等への影響を評価する。

Resumeのために最初からsegment方式を必須にするかは、Phase 1で決めない。

---

# 14. UI案

利用者に内部実装を過剰に見せない。

候補：

```text
Stage
Result ID
Start frame
End frame
FPS
Resolution
Camera
Quality
Processing
Output destination

[ VIDEO EXPORT ]

Progress
Cancel
Retry
Download
Open folder
```

Processing：

```text
Auto
This PC
Cloud
```

内部の、

```text
libx264
NVENC
CRF
GOP
WebCodecs
```

等は通常UIに出さない。

---

# 15. 実装Phase案

## Phase 0 — 調査とContract

目的：

- 現行実装の確認
- frame semantics確認
- Job contract案
- Camera contract案
- Frame / timestamp contract案

**コード変更なし。**

完了条件：

- Repository factsとproposalが区別されている
- 未決事項が列挙されている

---

## Phase 1 — 最小PoC

目標：

**現在のローカル環境で、指定frame rangeから正確なMP4を1本作れること。**

まだLocal Agentを前提にしない。

調査結果に応じて候補：

### A

既存Browser Robot Viewerをexact frame単位でdriveし、現行backend / helperからNative FFmpegへ渡す。

### B

専用renderer + Native FFmpeg。

比較して小さい方を選ぶ。

完了条件例：

- 300 frameを生成
- 30 fps
- expected duration一致
- frame skipなし
- 720p / 1080p確認
- Follow / World fixedの最低限確認

---

## Phase 2 — UI / Job化

- VIDEO EXPORT
- Job state
- progress
- Cancel
- Retry
- artifact finalize

---

## Phase 3 — Local処理方式の確定

この段階で初めて、

- outbound Agent
- localhost helper
- その他

を正式比較して決定する。

---

## Phase 4 — CVAT Proxy

- VFR
- timestamp mapping
- Proxy
- mapping sidecar
- hash

---

## Phase 5 — Cloud Worker

必要性を確認して追加。

---

# 16. Codexが最初に確認する項目

## 16.1 Repository

1. `AGENTS.md`
2. 関連docs
3. `git status`（読み取り専用）
4. project layout
5. frontend / backend boundary

---

## 16.2 Standard Result Viewer

確認：

- entry point
- motion load
- Primary/Main/Post切替
- frame index管理
- camera
- rendering library
- result取得API

---

## 16.3 Browser Robot Viewer

確認：

- MuJoCo WASMの実際の使用箇所
- Three.jsの実際の使用箇所
- exact frame設定
- playback loop
- requestAnimationFrame依存
- root translation
- current follow camera
- framebuffer capture可能性
- offscreen rendering可能性

---

## 16.4 Retargeting data

Primary / Main / Postそれぞれについて：

- 保存形式
- Result ID
- motion取得経路
- FPS
- frame count
- source→output mapping
- interpolation
- metadata
- Robot model association

---

## 16.5 Job framework

既存の以下を確認：

- async Job
- worker
- progress
- cancel
- retry
- status
- heartbeat
- task queue
- database model
- result artifact

既存機構がある場合、新しいMedia Job frameworkを重複して作らない。

---

## 16.6 FFmpeg

現在PCを読み取り専用で調査：

- path
- version
- build configuration
- libx264
- hardware encoder
- ffprobe

install / update / config変更はしない。

---

## 16.7 Video / MEVA synchronization

確認：

- Original Video timestamp
- MEVA capture timestamp
- video start offset
- source FPS
- output FPS
- drift情報
- existing frame mapping
- gcp等との時間対応

---

# 17. Codexが報告すべき内容

実装前に以下を報告する。

## A. Confirmed repository facts

実際にコード / docsで確認した事実のみ。

## B. Existing mechanisms that can be reused

特に：

- Renderer
- Job system
- Storage
- Progress
- Cancel
- API
- File management

## C. Proposed designとの不一致

例：

- Viewerがexact frame renderできない
- Browser依存が強い
- Result formatが想定と違う
- end_frame semanticsが既存仕様と違う

## D. Phase 1最小案

変更対象module / file候補。

## E. Alternative

最低1つ以上。

## F. Risks

- regression
- performance
- timestamp
- security
- licensing
- storage

## G. User decisionが必要な点

ユーザ承認前に勝手に確定しない。

---

# 18. 実装前の禁止事項

ユーザが明示的に実装を許可するまで：

- source codeを変更しない
- docsを変更しない
- Workspace dataを変更しない
- migrationしない
- FFmpegをinstallしない
- dependencyを追加しない
- git commitしない
- git pushしない

読み取り専用調査に留める。

---

# 19. Acceptance test候補

実装後に最低限確認する。

- exact frame count
- exact duration
- Start boundary
- End boundary
- Primary
- Main
- Post
- Robot差異（G1 / K1等）
- Follow Translation
- Follow Yaw
- World Fixed
- long-distance motion
- sharp turn
- 20,000+ frame
- bounded memory
- Cancel
- Retry
- Agent / Worker disconnect
- Resume
- disk shortage
- FFmpeg unavailable
- H.264 encoder unavailable
- VFR input
- duplicate / dropped mapping
- Annotation frame mapping
- Chrome playback
- Edge playback
- Windows player
- PowerPoint
- incomplete outputが正式artifactにならない
- 同一入力 / 同一設定でframe sequenceとtimestampが再現する

Encoderが異なる場合のMP4 binary完全一致までは、必須の再現性条件としない。

---

# 20. 現時点の懸念事項

## 20.1 Browser Robot Viewerが動画Rendererとして再利用できるか不明

最重要。

ここが難しい場合、architecture全体が変わる可能性がある。

---

## 20.2 Local Agentを先に作ると過剰設計になる可能性

まずPhase 1で、

```text
exact frame render
→ Native FFmpeg
→ correct MP4
```

が成立することを確認する。

---

## 20.3 MEVAとOriginal Videoの同期情報が不足している可能性

CVAT mappingの品質を左右する。

FPSだけで解決しない。

---

## 20.4 end_frame semantics

既存Primary/Main/Post/Post refinementのframe指定と矛盾しないよう注意。

---

## 20.5 RendererとEncoderの配置

Raw RGBは非常に大きい。

RendererとEncoderを別machineへ分離すると通信負荷が大きくなる。

---

## 20.6 Hardware Encoder

高速だが、

- quality scale
- availability
- driver
- reproduction

がsoftware encoderと異なる。

UI上で同一CRF値として扱わない。

---

## 20.7 FFmpeg version差

User-installed FFmpegを使う場合、capability / build差がある。

manifestへ実際のversionとencoderを残す。

---

## 20.8 Agent security

Local Agentは便利だが、PC上でNative processとfilesystemへアクセスできるため、Cloud側の任意command実行機構にしてはいけない。

---

# 21. Codexへの依頼

この文書を読んだ後、**まだ実装しないこと。**

以下の順番で調査する。

1. `AGENTS.md`を読む。
2. 関連docsを読む。
3. `git status`を読み取り専用で確認する。
4. Standard Result ViewerとBrowser Robot Viewerを区別して追跡する。
5. Primary / Main / Postのmotion保存形式と取得経路を調べる。
6. exact frame renderingが可能か確認する。
7. current follow cameraを確認する。
8. existing Job / progress / Cancel / Retry機構を確認する。
9. storage / artifact管理を確認する。
10. Video / MEVA timestamp同期情報を確認する。
11. 現在PCのFFmpeg path / version / capabilityを読み取り専用で確認する。
12. Phase 1を最小変更で実現する案を2案程度比較する。
13. Local Media Agentが本当に必要か評価する。
14. この仕様書のうち、現在のコードと矛盾する点を列挙する。
15. 未確認事項を推測で埋めない。
16. ユーザが明示的に許可するまでコードを変更しない。

---

# 22. Codexから欲しい最初の回答形式

以下の順に回答すること。

## 1. Repository facts

## 2. Existing Viewer architecture

## 3. Primary / Main / Post data flow

## 4. Existing Job / Worker architecture

## 5. Existing video / timestamp information

## 6. FFmpeg availability and capability

## 7. What can be reused

## 8. Conflicts with this specification

## 9. Recommended Phase 1 implementation

## 10. Alternative Phase 1 implementation

## 11. Local Media Agent: needed now / later / unnecessary

## 12. Open decisions requiring user confirmation

## 13. Files that would need modification if implementation is approved

## 14. Test plan

この回答を受けてから、実装方針を決定する。
