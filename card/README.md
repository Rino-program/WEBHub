# Rino-program | Digital Name Card

ネット上での活動用のデジタル名刺。既存の公式サイト `WEBHub` 配下の完全静的サイトとして動作します。

- 公開URL（予定）: <https://rino-program.github.io/WEBHub/card/>
- 既存の `index.html`・`script.js`・`styles.css`・既存ワークフローは変更していません。
- ブラウザから外部APIへ直接アクセスしません（AtCoderデータは事前取得）。

## 主な機能

- **プロフィールカード**: 名前・アイコン・タグライン・AtCoder ID・現在レートの色付きバッジ
- **表紙（横向き想定）**: スマートフォンを横向きにした短い画面では、名刺カード＋「QRを表示／共有」の2カラム表紙に切り替わります。`844×390` / `667×320` / `568×300` に加え、小型の `480×320` / `440×300` でも1画面に収まることを確認しています。縦向き表示もレスポンシブなフォールバックとしてそのまま1画面に収まります
- **AtCoder成績**: 現在／最高レート（公式8色）、直近パフォーマンス、SVGグラフ（直近20回はレート推移＋パフォーマンス棒、全期間はレート推移）、直近10回の成績表
- **会話のネタ**: 得意アルゴリズム、使用言語、お気に入りAtCoder問題、ひとこと
- **QRコードモーダル**: 事前生成SVGをHTMLに直接埋め込み。URLコピー・共有に対応。モバイル縦はボトムシート、横長画面は2カラムモーダル
- **オフライン対応（PWA）**: Service Workerがアプリシェルをキャッシュ。初回読み込み後はオフラインでも再読み込み・QR表示・グラフ表示が可能
- **外部通信ゼロ**: CSPで `connect-src 'none'` を指定。フォント・画像・OGP・QRはすべてローカル

## ファイル構成

```text
WEBHub/
├─ .github/workflows/update-card-atcoder.yml   # カード用の週次自動更新（新規）
└─ card/
   ├─ index.html                 # 生成物（コミット対象）
   ├─ sw.js                      # 生成物：Service Worker（キャッシュ版付き）
   ├─ manifest.webmanifest       # PWAマニフェスト
   ├─ content/
   │  ├─ card.json               # プロフィール・会話ネタ・リンク・URLの編集元
   │  ├─ template.html           # HTMLテンプレート
   │  └─ sw.template.js          # Service Workerテンプレート
   ├─ data/
   │  ├─ atcoder.json            # AtCoder履歴の取得スナップショット
   │  └─ atcoder.js              # 生成物：グラフ用ローカルデータ（window.RINO_CARD_ATCODER）
   ├─ assets/
   │  ├─ css/style.css
   │  ├─ js/app.js               # グラフ描画・ダイアログ・コピー／共有・SW登録
   │  ├─ qr/page-url.svg         # 事前生成QR（assets/qr/ に保存しHTMLへ直埋め込み）
   │  ├─ fonts/                  # Space Grotesk / JetBrains Mono（OFLライセンス同梱）
   │  ├─ img/avatar.webp         # AtCoder公開アイコンをローカル化
   │  ├─ icons/                  # favicon・PWAアイコン（SVG原本＋PNG）
   │  └─ og/ogp.png              # OGP画像 1200×630
   ├─ scripts/
   │  ├─ card_common.py          # 共通パス・評価色・検証ヘルパー
   │  ├─ update_atcoder.py       # AtCoder取得→検証→data更新→build
   │  ├─ build.py                # index.html / atcoder.js / sw.js を生成
   │  ├─ generate_qr.py          # QR SVG生成（URL変更時のみ／segnoが必要）
   │  └─ requirements.txt        # segno（QR再生成時のみ）
   ├─ tests/test_pipeline.py     # 標準ライブラリのみの単体・成果物テスト
   └─ README.md
```

## ローカルで確認する

`WEBHub` フォルダをルートにしてHTTPサーバーを起動します（Service Workerの確認には `localhost` が必要です）。

```powershell
cd C:\Rino-program\WEBHub
python -m http.server 8000 --bind 127.0.0.1
# ブラウザで http://localhost:8000/card/ を開く
```

オフライン動作は、初回読み込み後に開発者ツールの Network で Offline に切り替えて再読み込みすると確認できます。

## 更新方法

必要環境: Python 3.10以上（通常の更新・ビルドは標準ライブラリのみ）。

### 1. プロフィールや会話ネタを編集する

`content/card.json` を編集してからビルドします。

```powershell
python card/scripts/build.py
python card/tests/test_pipeline.py
```

- リンクを増減する場合は `links` 配列を編集します。アイコンは `x` / `github` / `atcoder` / `globe` に対応しています。
- `atcoder.userId` を変更する場合は、`profileUrl` と `historyUrl` も同じIDに合わせてください。
- `index.html` / `data/atcoder.js` / `sw.js` は生成物なので直接編集しません。

### 2. AtCoderデータを更新する

```powershell
python card/scripts/update_atcoder.py
```

- `https://atcoder.jp/users/yakiringo/history/json` を取得し、検証後に `data/atcoder.json` を更新してカードを再ビルドします。
- 成績に変化がなければ `fetchedAt` を書き換えず、コミットも発生しません。
- 取得済みJSONからオフラインで更新する場合:

```powershell
python card/scripts/update_atcoder.py --input path\to\history.json
```

### 3. QRコードのURLを変更する

QRは事前生成SVGをHTMLに埋め込んでいるため、URL変更時はQRの再生成が必要です。

```powershell
python -m pip install -r card/scripts/requirements.txt
# content/card.json の canonicalUrl を新しいURL（末尾スラッシュ）に変更
python card/scripts/generate_qr.py
python card/scripts/build.py
python card/tests/test_pipeline.py
```

`build.py` は `canonicalUrl` とQR SVGの `data-url` が一致しない場合に失敗します。

### 4. アイコン・OGP画像

`assets/icons/*` と `assets/og/ogp.png` は確定済みの静的アセットです（自動生成対象外）。ブランドやコピーを変更した場合は手動で差し替えてください。

## 自動更新（GitHub Actions）

`.github/workflows/update-card-atcoder.yml` を追加しています。

- 毎週日曜 02:30 JST（土曜 17:30 UTC）と手動実行（`workflow_dispatch`）
- テスト → AtCoder取得 → 再ビルド → `card/` に差分があればコミット・プッシュ → 既存の `pages.yml` を `gh workflow run` で起動
- 既存の `update-atcoder.yml` / `pages.yml` は変更していません

このワークフローはリポジトリの `main` に反映されて初めて動作します。

## 設計メモ

- **表紙（横向き）**: `(orientation: landscape) and (max-width: 979px) and (max-height: 500px)` で、名刺カードとクイックアクションの2カラム表紙に切り替わります。表紙表示中は下部ドックを隠し、表紙をスクロールして抜けると `IntersectionObserver` でドックを表示します（`html.is-past-cover`）。540px以下・500px以下の横向き画面には、さらにコンパクトな2カラム用レイアウトを適用します。
- **オフライン**: Service Workerのスコープは `/WEBHub/card/` に限定。キャッシュ名はビルド内容のハッシュから自動生成されます。初回訪問時のみネットワークが必要です。
- **セキュリティ**: CSPは `default-src 'self'`、`connect-src 'none'`、`script-src 'self'` ＋ JSON-LDのSHA-256ハッシュ。外部リンクはすべて `rel="noopener noreferrer"` 付きの `<a>` 遷移のみです。
- **評価色**: AtCoder公式8色（gray / brown / green / cyan / blue / yellow / orange / red）。大きな数値バッジのみに色を使い、色以外の手掛かりとして「現在レート」「最高レート」ラベルとティア名を併記しています。
- **グラフ**: `data/atcoder.js` を読み込んでSVGを描画。タップ・マウス移動・左右キー／Home／Endで各コンテストを選択できます。グラフが使えない場合は成績表を参照できます。
- **テスト**: `python card/tests/test_pipeline.py` でデータ抽出、評価色境界、URL検証、生成物の同期、CSP、QRのURL一致、Service Workerのプリキャッシュ対象、画像サイズなどを確認します。
