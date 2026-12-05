# 作品・実績ハブ

`works/index.html` は作品・実績の入口ページです。カードの内容は `data.json` から読み込まれます。

## 項目を追加する

`data.json` の `items` 配列に追加してください。

```json
{
  "id": "works-004",
  "category": "works",
  "date": "2026-12-05",
  "title": "ページタイトル",
  "summary": "カードに表示する短い説明。",
  "tags": ["HTML", "JavaScript"],
  "href": "works-004.html",
  "linkLabel": "ページを見る"
}
```

- `category`: `works` / `activities` / `achievements` / `certifications`
- `date`: `YYYY-MM` または `YYYY-MM-DD`。空欄でも可。
- `href`: 詳細ページの URL。空欄または `#` にすると「詳細ページ準備中」と表示されます。
- `linkLabel`: カード下部のリンク文言。省略時は「詳細を見る」。
- `tags`: 任意。空配列でも可。

## カテゴリを追加する

`categories` 配列に `{ "id": "...", "label": "...", "description": "..." }` を追加します。

カードのアクセントカラーは `works-style.css` の `[data-category="..."]` に追加すると変更できます。

## 各項目のページを分けて置く

`works/items/` に、各項目のフォルダと `index.html` の雛形を用意しています。

```text
works/
└─ items/
   ├─ _template/          … 新しい項目用の雛形
   ├─ works-001/          … Rino-program WEBHub
   ├─ works-002/          … お知らせページ
   ├─ works-003/          … 418 I'm a teapot
   ├─ activities-001/     … 日本情報オリンピック 25/26 二次予選出場
   ├─ achievements-001/   … AtCoder 緑レート達成
   ├─ achievements-002/   … AtCoder 最高レート 1031
   ├─ achievements-003/   … AJL2026 Summer 6位入賞
   ├─ certifications-003/ … ロボット検定2級
   └─ python-exams.vol1/  … Pythonの資格を中3・高1で2種類取得した話（資格カード）
```

- 各フォルダの `index.html` が、その項目の詳細ページです。
- 画像やコードなどの素材も同じフォルダに置けます。
- ハブから項目ページへ飛ばすには、`data.json` の `href` を `items/<フォルダ名>/` に変更します。
  - 例: `"href": "items/works-001/"`
- 新しい項目は `items/_template/` をコピーして追加できます。

詳しくは `items/README.md` を参照してください。
