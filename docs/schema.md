# 案件の構造化スキーマ

収集層がページから抽出し、選別層が判定に使う1案件分のデータ構造。
機械可読な定義は `schema/job.schema.json`。本書は各フィールドの意味と運用ルール。

## フィールド

| フィールド | 型 | 意味 |
|---|---|---|
| `id` | string | 案件の一意ID（例: `cw-13644347`、`td-98711`、`aicw-<uuid>`） |
| `source` | string | 取得元（`crowdworks` / `techdirect` / `ai-crowdworks` / `manual`） |
| `title` | string | 案件タイトル（原文のまま） |
| `url` | string | 案件ページURL |
| `pay.type` | string | `hourly`（時給）/ `monthly`（月額）/ `project`（案件総額）/ `negotiable`（応相談）/ `unknown` |
| `pay.min_jpy` / `pay.max_jpy` | integer \| null | 報酬レンジ（円）。不明は null |
| `pay.note` | string | 税込・税抜、周期の明示有無、一覧表示と本文の不一致など |
| `hours_per_month.min` / `.max` | number \| null | 月稼働時間のレンジ。不明は null |
| `hours_per_month.note` | string | 週日数・時間帯・平日夜/土日可否などの原文要約 |
| `remote.fully_remote` | boolean \| null | 全期間フルリモートか。本文で確認できない場合は null（推測しない） |
| `remote.evidence` | string | 判定根拠となった原文の引用 |
| `deadline` | string \| null | 応募期限（YYYY-MM-DD）。表示がなければ null |
| `applicants_snapshot.count` | integer \| null | 応募者数のスナップショット。「興味がある人数」は応募者数ではないので入れない |
| `applicants_snapshot.as_of` | string | 上記カウントの確認日 |
| `restrictions` | string[] | 国籍・居住地・言語レベル等の制限を原文のまま列挙 |
| `expected` | object | 評価集でのみ使う正解ラベル（`verdict` + `reasons`）。実運用データには含めない |
| `fetched_at` | string | 取得日時（ISO 8601）。実運用で付与する |

## 運用ルール

- 不明な項目は推測で埋めず、`null` または `unknown` と明記する。
- 報酬・工数は一覧表示より詳細ページ本文の数値を優先し、不一致は `pay.note` に残す。
- `remote.fully_remote` はタイトルではなく本文の記述で判定する。「リモート中心」「出社が出来ると尚可」「定期的に参加」は false。
- 制限条件は適合を勝手に判断せず、原文のまま提示する。
- 各フィールドには取得元ページと取得時刻を紐づけ、後から検証できるようにする。
