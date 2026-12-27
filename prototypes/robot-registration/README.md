# ロボット登録 画面試作

現行の新規登録デモは modal-demo.html → 新規登録 → 基本情報 → サンプル読込 → 検証・不足補完・再検証 → 姿勢確認 → MEVA対応付け → Offset生成 → 阿波踊りでテスト実行 → 動作確認 → インストール完了。下記の旧手順にあるモデル単体での登録はこのフローでは行わない。模式図の再生はダミーで、設定に戻って再試行できる。登録確定時だけタブ内の一覧に追加し、永続保存しない。

## 阿波踊りの保存済み条件でのPrimary比較

`python -B prototypes/robot-registration/compare_awa_g1.py` はCapsule `2607010001` の実行履歴 `2611010001` のConfigを読み取り、現行G1と生成候補G1を同じ条件で再計算する。範囲1000～1200、30fps、対応付け・重み・solver設定は保存済み条件を維持し、UIの未承認下書きでは置き換えない。

候補側だけ、検証プロセス内でモデル解決とOffset読込を差し替える。Offsetは保存済みMappingに対して候補モデルから再計算する。既存のtarget生成→Primary preparation→Common IKを利用し、本番の承認ポリシーは変更しない。既存prepareのログは「approved」と表示するが、検証用候補は未承認のままである。

毎回 `generated/awa_comparison_<UTC日時>/` を新規作成し、両Configのコピー、target、qpos/time/source-frame配列、比較reportを保存する。本番の結果保存処理は呼ばず、workspace・原本・登録モデル・既存候補の前後hashを比較する。比較対象はPrimary IK結果であり、Mainの接地前処理／後処理、Post、UIからの実行・表示は含まない。

## 生成ManifestのG1を実3D表示（追加済み）

### MEVA対応付け・Offset候補の編集（2026-12-18追加）

同じ確認サーバーで http://127.0.0.1:8012/retarget/?capsule=g1-preview を開く。Robot Managementの実モデル入口にもリンクがある。既存Retarget画面のMapping描画・セグメント選択・full/axis・対応の重み編集を再利用する。上部の「対応付けを保存してOffsetを再計算」で候補専用履歴に保存し、OffsetのWXYZ値を展開して確認できる。

保存先：`generated/g1_meva_setup/revisions/<日時_ID>/` の `config.json`、`offsets_candidate.json`、`report.json`。既存履歴は上書きしない。再読込は最後に完了した履歴を復元する。編集すると古いOffset表示を消し、再計算・再保存を要求する。保存中に編集した内容は未保存として表示する。

初期重み等は現行G1 Primary Standardから引き継ぐ。今回はMappingだけが編集・保存対象で、関節単体のsolver重み・実行条件は編集対象外。動作データ未選択、リタゲ実行・標準Config変更・承認は提供しない。新しいViewerは作らず、既存MuJoCo Viewerへのリンクを使用する。

テスト：`python -B prototypes/robot-registration/test_preview_meva.py`。候補履歴保存／再読込、Offset一致、不正Body・source・重み・重複の拒否、原本／標準モデル／単体パッケージのhash不変、既存モデルmetadata互換性を確認。

リポジトリ直下で起動：

```bat
.venv\Scripts\python.exe -X utf8 -B prototypes\robot-registration\preview_server.py
```

http://127.0.0.1:8012/ を開き、モーダル内の **生成ManifestのG1 · 実モデル → 3D表示を開く** を押す。Englishでは **G1 from generated Manifest → Open 3D viewer**。回転・拡大、Body／Joint一覧で構造を確認できる。

この入口だけ実データ。`generated/g1_model_only/manifest.json` が指定するMJCFと36メッシュを、既存MuJoCo WASM Viewerへ渡す。従来のダミー登録フローや標準G1/K1の「詳細」とは別で、本番カタログには登録しない。file://や別の静的サーバーでは実モデルAPIを利用できない。

モーダルから実G1の描画・Body一覧までブラウザで確認済み。テストは `python -B prototypes/robot-registration/test_preview_server.py`。37資産、未知Variant・外部パス拒否、原本・標準モデル・生成物の前後hash不変を確認する。以下のダミーに関する説明は従来フローを対象とする。

## 不足・問題を解消する登録フロー

モーダルの「新規登録」→基本情報→ファイル取り込みへ進みます。フォルダ・ZIP・複数ファイルのドロップ、ファイル／フォルダ選択に対応。ディレクトリ内の名前と相対パスだけを列挙し、内容は読み込み・送信しません。ZIPは実展開せず「展開結果を模擬する」でサンプル名を追加します。

最短の確認手順：

1. 「問題のあるサンプルを使う」→使用モデルを選択→「検証を試す」。
2. 左の「不足ファイル」を選び「サンプルの不足ファイルを補う」。
3. 「参照先の不一致」を選び、torso.stlを指定して「参照先を指定」。
4. 「再検証」するとダミー合格。模式図と初期姿勢を確認してチェック。
5. 「モデル単体として登録」。MEVA連携はその後に別途行います。

実ファイルを渡した場合も検証内容は同じダミーシナリオです。補完操作は実モデルの正しさを証明しません。Python、MuJoCo、ZIP解析は未接続。未解決状態・再検証前・姿勢確認前は登録不可。入力モデル／ファイルを変えると検証結果をリセットします。関節操作は合格後の任意の詳細確認へ移しました。

状態遷移チェック：`node prototypes/robot-registration/import-flow.test.cjs`。実ブラウザのドロップ操作を自動検証するテストではありません。

## モーダル版（現在の確認入口）

`modal-demo.html` は開いた直後にモーダルを表示するサンプル入口です。背後にはB案のRetargeting下部が表示されます。×で閉じ、ROBOT LISTで再び開けます。

`management-placement.html` のB案にある **ROBOT LIST** を押してください。
一覧はモーダル内のコンパクトな行表示、詳細・新規登録・MEVA連携は同じモーダルを拡大して表示します。
下部の「一覧へ戻る」「新規登録」、右上の×、Escapeで操作できます。確認メッセージはモーダル内にインライン表示します。
閉じてもページを再読み込みするまでは入力状態を保持します。背後のRetargetingは静的な試作で、既存アプリは操作しません。
日英切替はモーダル右上にあります。試作内iframeを使って既存の登録フローを再利用していますが、正式実装でiframeを採用する決定ではありません。
Data Managementの配色は変更していません。

下部への入口配置の比較は `management-placement.html`。A（既存Data Managementの下に独立行）とB（1枠内に2行）を切替できます。最新の推奨はAで、以前のロボット選択欄横の入口案を置き換える検討です。この部分比較画面は日本語説明＋既存英語ラベルの静的レビュー用です。

入口の配置検討は `retarget.html` から開始してください。現行Retargetingのstage tabs／operation panel／Mapping構成を抜粋した静的試作です。ロボット選択の横の「ロボット登録・管理」から登録画面へ進みます。トップ画面への追加は行いません。実際のRetargetingのスクリプトは動かしません。

右上で日本語／Englishを切り替えられます。翻訳は試作内 `translations.js`、実行処理は `prototype-i18n.js`。既存と同じ `mevaCloud.language` 保存キー・`meva:language-changed` イベント・英語fallbackを使います。既存i18n.jsはHTTPで辞書を取得するため、file://で開ける本試作では専用アダプターを使います。既存辞書・既存アプリは変更しません。file://とHTTPでは保存領域が別になる場合があります。識別子・入力値は翻訳しません。正式統合時はこの試作アダプターではなく既存MevaI18nとキー参照に移します。

`index.html` をEdge／Chromeで開いてください。サーバ起動・依存パッケージ・ビルドは不要です。

## デザインの基準

現行MEVA Cloudの `app/index.html`（ライブラリ）と `app/retarget/index.html`（設定パネル）を基準にしています。共通の `app/assets/css/app-header.css`、`buttons.css`、`app/assets/images/meva-mark.png` を相対参照し、既存アプリのファイルは変更しません。単独で別フォルダにコピーするとこの参照は失われます。ヘッダーは独立した静的な試作で、現行アプリの認証・通信スクリプトは読み込みません。

独自サイドバー・大きな集計カードを廃し、共通ヘッダー、Standard／Personal／Workspaceタブ、青いボタン、既存画面の余白・パネル・表に合わせています。`meva-layout.css` は試作内の見た目を合わせるスタイルです。

## 確認できる流れ

1. 一覧の標準／個人／Workspace共有の切替、検索、詳細表示。
2. 「新しいロボット」→基本情報→サンプルファイル→模式図で関節操作→登録。
3. 登録後に終了するか、そのままMEVA連携へ進む。
4. Body対応・full/axis・重み→Offset生成の模擬→確認チェック→承認。
5. 個人ロボットの詳細からWorkspaceへ独立コピー。

状態はメモリのみ。再読み込みや「デモをリセット」で初期状態に戻ります。ネットワーク通信、ファイル内容の読み込み、モデル解析、FK、IK、Offset算出・ファイル生成、認証・アクセス制御は実装していません。ファイル選択では名前のみ表示します。G1/K1を含む一覧の連携状態は実環境と無関係のダミーです。

模式図は全モデル共通です。軸・足裏点画面は読み取り専用サンプル。MEVA対応画面は既存UIを将来再利用する位置を示す独立した模擬画面で、既存アプリには接続していません。標準ロボットの連携操作もデモ状態のみ更新します。

## レビューすること

- 登録先の選択時期、個人→共有コピーの流れ
- モデル登録完了とMEVA連携完了を分ける流れ
- 固定情報の確認と、対応付け・Offset承認を行う画面の配置

profile resolverおよび登録バックエンドは未実装です。
