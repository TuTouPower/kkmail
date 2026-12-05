# docs/reviews 索引与布局约定

本文件是 `docs/reviews/` 的索引：新审阅会话按下方最小布局约定落盘，历史会话不回改、在本页注明其布局差异。

## 最小布局约定（新会话起适用）

- 会话目录：`docs/reviews/review_<YYYYMMDD>_<HHMMSS>/`，名称只含起始时间，不带主题后缀。
- 元数据：统一放会话目录下的 `_meta/` 子目录，必备 `_meta/_meta.json`（只保留 target/sha/phase/计数等可复核字段，运行时字段入库前剥离，时间戳统一 +08:00）；`units.json`、`progress.log` 同置于 `_meta/`。注：`.gitignore` 已忽略 `docs/reviews/review_*/_meta/`，新会话的 `_meta/` 默认不入库；个别历史会话的 `_meta/` 系早期强制入库，保留原样。
- 必备文件：`review_intensive.md`（聚合报告，finding 全文的单一权威）、`review_summary.md`（只保留计数、Verdict 与指向 `review_intensive.md` 对应节的链接，不复写 finding 全文）、`bundle_*.md`（每输入单元一份）；`bundles` 计数指输入单元数，即 `bundle_*.md` 的文件数（交叉验证、回归等中央探针文件不计入单元数时须在 `_meta` 或 summary 中注明口径）。
- 可选文件：`adoption_decision.md`（采纳处置，处置以此为准）、`validation.md`、`regression.md`。
- bundle 命名：`bundle_<unit>.md`，`<unit>` 用单元主题或序号，全会话内保持一种风格。

## 当前在库审阅会话（按模板规则保留最近 5 个）

按 `AGENTS.md` 与 `repo_sync.py` 规则，`docs/reviews/` 仅保留最近 5 个 `review_*` 会话目录，更早的历史会话已从工作树移除并保留在 Git 历史中（不另设 `docs/archive/reviews/`）。当前在库 5 个会话及其布局说明如下：

|会话|在库状态与布局说明|
|---|---|
|`review_20261027_021416`|按序号命名 `bundle_unit01.md`…`bundle_unit13.md`，含 `review_intensive.md`、`review_summary.md`、`adoption_decision.md`、`validation.md`、`regression.md` 与 `bundle_cross_validation_regression.md`；`_meta/` 按 `.gitignore` 未入库|
|`review_20261030_103516`|仅保留 `adoption.md` 采纳处置单文件，无 `bundle_*.md` 与聚合报告|
|`review_20261030_205738`|标准最小布局（`bundle_*.md`、`review_intensive.md`、`review_summary.md`、`adoption_decision.md` 等）|
|`review_20261107_142548`|标准最小布局（`bundle_*.md`、`review_intensive.md`、`review_summary.md`、`adoption_decision.md`）|
|`review_20261110_135843`|含 `bundle_*.md`、`review_intensive.md`、`review_summary.md`、`adoption_decision.md` 及门禁复跑证据 `a13_gate_rerun.md`|

> 更早期的 `review_20261021_*`、`review_20261022_*`、`review_20261025_*`、`review_20261026_*` 会话已随 5 个保留上限规则清理出当前目录树，如需追溯其原始产物请查阅 Git 历史。
