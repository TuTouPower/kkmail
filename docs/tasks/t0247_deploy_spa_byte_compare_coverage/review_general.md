# Task review t0247（reviewer_focus: 通用）

- task：`t0247_deploy_spa_byte_compare_coverage`
- spec：`docs/tasks/t0247_deploy_spa_byte_compare_coverage/task.md`
- diff_anchor：`c912fbbdac7bae391a27ab0a364f84c053551511`
- target：`git diff c912fbbdac7bae391a27ab0a364f84c053551511`
- round：1
- reviewed_at：2026-12-13T10:11:40+08:00

reviewed_scope: 6c78906888459a2a

## Findings

### t0247_gen_f0001 - AC-0002 的「绝对路径 / 非 /assets/ 前缀」子句在实现里不可达，对应判断为死分支

- 严重度：minor（处置方向：改 spec 措辞，非实现缺陷）
- 锚点：AC-0002 中「引用路径包含 `..`/绝对路径/非 `/assets/` 前缀时……失败」这一子句
- 位置：`scripts/spa_verify.py:19`（`ASSET_RE`）、`scripts/spa_verify.py:40-44`（`_asset_relative_path` 的 `startswith("/assets/")` 与 `is_absolute()`）
- 问题：抓取入口的正则只捕获 `src|href="/assets/…"`，因此进入 `_asset_relative_path` 的路径必然以 `/assets/` 开头；`startswith("/assets/")` 与 `is_absolute()`（前缀 `lstrip("/")` 之后）两个判断在当前调用链上永不成立。可复现：构造含 `<script src="/assets/app.js">` 与 `<script src="/static/extra.js">` 的 index（镜像与服务 `/static/extra.js` 字节故意不同），`verify_served_spa` 仍返回 `['assets/app.js']` 并判通过，`/static/extra.js` 的漂移完全不被审计。该行为本身是合理的：真实产物 `src/frontend/index.html:5` 的 `/favicon.svg`、`src/frontend/index.html:8` 的 `/theme_bootstrap.js` 都在 `/assets/` 之外，若按 AC 字面拒绝非 `/assets/` 引用，任何真实部署都会失败。
- 建议：把 AC-0002（及范围区同句）限定为「被 `/assets/` 正则捕获的引用路径」，明确非 `/assets/` 引用不入审计；同时删除 `scripts/spa_verify.py:40-44` 中不可达分支，或保留并在注释中标注为纵深防御且补一条直接调用 `_asset_relative_path` 的用例，避免死代码掩盖真实约束。

### t0247_gen_f0002 - `test_rejects_non_assets_reference_as_unsafe` 用交替断言，实际未触达 unsafe 分支

- 严重度：minor
- 锚点：测试可信与覆盖（AC-0002 的「非 `/assets/` 前缀」子句）
- 位置：`tests/scripts/test_spa_verify.py:130`
- 问题：用例名声称验证「非 `/assets/` 引用按不安全拒绝」，但 `match="no static asset|unsafe asset"` 两个互斥分支任一命中即通过。实际执行时 index 只含 `/static/app.js`，正则会捕获 0 条 `/assets/` 路径，抛出的是 `served index has no static asset references`（`scripts/spa_verify.py:68`），`unsafe asset reference`（`:41`）从未被命中。该断言无法区分「非 `/assets/` 引用被显式判不安全」与「没有任何 assets 引用」两种完全不同的行为，后续若有人把非 `/assets/` 引用也纳入捕获，用例仍会绿。
- 建议：断言收紧为实际预期分支的唯一消息；若确实需要覆盖「非 `/assets/` 引用」语义，直接对 `_asset_relative_path(b"/static/app.js")` 断言 `unsafe asset reference`，或另建一个同时含合法 assets 与非法引用的用例并明确期望（此时还需先落实 f0001 的 spec 裁决）。

### t0247_gen_f0003 - 生产侧 IO 包装 `read_image_file` / `fetch_served` 未被任何测试触达

- 严重度：minor
- 锚点：AC-0002「`index.html` 缺失……失败」（生产路径）
- 位置：`scripts/spa_verify.py:26-35`；`tests/scripts/test_spa_verify.py:24-46`
- 问题：测试注入的 `fake_reader`/`fake_fetch` 直接构造 `SpaVerificationError`，因此「镜像内文件不存在 → `docker exec cat` 非零 → 包装为 `SpaVerificationError`」以及 urlopen 超时/HTTP 错误这两个真实失败源从未被执行；AC-0002 的「缺失」子句只验证了异常在 `verify_served_spa` 内的传播，未验证唯一的生产检测点。
- 建议：补一条以 `subprocess.run/check_output` 或 `urlopen` 打桩的用例，断言镜像读取失败被转成含路径信息的 `SpaVerificationError` 且 `main()` 返回 1。

## 结论

- 前轮 finding 复核：本轮为首轮，无前轮 finding。
- 本轮新发现：3 条（全部 minor）。
- 未进表的提示：
    - `deploy_embedded.sh` 的替换语义正确：`scripts/deploy_embedded.sh:242` 用 `"$python_bin" "$repo_root/scripts/spa_verify.py"` 调用，脚本 `set -Eeuo pipefail` 下非零退出仍即时中止；端口 37281、容器名 `kkmail-mail-core-app`、`/app/frontend/dist` 与原有失败消息文本均保留，失败输出从 stderr（原 `SystemExit`）改到 stdout（`scripts/spa_verify.py:89`），语义未变，仅流不同，不构成问题。
    - `tests/scripts/test_deploy_embedded.py:166-169` 仅把原来匹配 heredoc（`python3 -`）的桩分支改为匹配 `*/scripts/spa_verify.py`，编排断言（preflight→backup→build→switch 顺序、失败保留 sealed backup）一条未改，符合非范围「不改变脚本级编排断言」。
    - 复跑 `.venv/bin/python -m pytest tests/scripts/test_spa_verify.py tests/scripts/test_deploy_embedded.py -q --no-cov` → `17 passed`，与 `progress.md` 自述一致。
    - 文档闭环：`docs/guides/deployment.md:9` 描述仍与「`/ready`、`/health`、SPA 同镜像一致」一致；本 task 声明 `specs_index: not_applicable`，`docs/blueprint/testing.md` 无需登记新测试文件。
- 总体判断：抽出模块与部署脚本改调用均忠实保留原行为，7 条模块级用例真实驱动比对/越界分支，未发现 critical / important；仅有 3 条 minor（1 条为 spec 措辞需修正）。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`tests/scripts/test_spa_verify.py:62` 断言返回值 `["assets/app.js", "assets/app.css"]` 且 `report` 逐文件收到 `verified app.js: 18 bytes` / `verified app.css: 15 bytes`；复跑该文件 7 passed。
- AC-0002：TICK-VALID，re_verified。index 漂移、asset 漂移（并报文件名）、index 缺失、无 assets 引用、`..` 穿越（并断言 `calls == [INDEX_PATH]`，未读取 dist 外路径）各有独立用例并全部通过；「绝对路径 / 非 `/assets/` 前缀」字面子句在当前捕获规则下不可达，按 spec 措辞缺陷处置（见 t0247_gen_f0001），不影响该 AC 可发生分支的实现与验证。

coverage = 2 / 2

verdict: PASS

## Round 2 (2026-12-13T10:14:47+08:00)

reviewed_scope: 57dc220372ace317

### Findings

#### t0247_gen_f0004 - AC-0002 正文未随契约区审计范围收紧同步，同一契约区出现两套口径

- 严重度：minor（处置方向：改 spec 文本，非实现缺陷）
- 锚点：AC-0002 中「引用路径包含 `..`/绝对路径/非 `/assets/` 前缀时……失败」与范围区新增审计范围声明互斥
- 位置：`docs/tasks/t0247_deploy_spa_byte_compare_coverage/task.md:41`（AC-0002 正文）对照 `task.md:17`、`task.md:20`（已收紧的范围与新增审计范围声明）
- 问题：范围区已声明「审计范围是被 `src|href="/assets/…"` 正则捕获的引用；`/favicon.svg`、`/theme_bootstrap.js` 等非 `/assets/` 引用不在本校验范围」，实现也按此工作（`scripts/spa_verify.py:38-44` 只保留 `..` 判断，不可达的 `startswith("/assets/")` 与 `is_absolute()` 已删除）。但 AC-0002 正文仍保留「绝对路径/非 `/assets/` 前缀时……失败」子句；在 `ASSET_RE` 只捕获 `/assets/` 的约束下该子句不可发生、字面不可满足。可验证：本轮 diff 中 `task.md:41` 除勾选框外文本未变，而 `progress.md` 处置表把 f0001 的 fix_ref 记为「task.md AC-0002」，与 diff 不符（处置表是 claim，不作证据）。
- 建议：把 AC-0002 改写为与范围一致的表述，例如「……或正则捕获的引用路径包含 `..` 时，校验以非零退出或抛出明确错误失败，且不会读取镜像 `dist` 目录之外的路径」，消除同一契约区内的两套口径。

### 结论

- 前轮 finding 复核：
    - t0247_gen_f0001：修不彻底。实现侧已消除：`scripts/spa_verify.py:38-44` 删除不可达的 `startswith("/assets/")` 与 `is_absolute()`，仅保留 `..` 防御并加注释；范围区新增审计范围声明（`task.md:20`）。但 AC-0002 正文未同步，残留子句见本轮 f0004。
    - t0247_gen_f0002：已消除。用例改名为 `test_ignores_non_assets_references_and_requires_captured_assets`（`tests/scripts/test_spa_verify.py:127`），断言收紧为唯一消息 `match="no static asset references"`（`:133-135`），交替断言已不存在。
    - t0247_gen_f0003：已消除。新增 `test_image_read_failure_is_wrapped_with_path`（`tests/scripts/test_spa_verify.py:143`，对 `subprocess.check_output` 打桩，断言包装异常含 `/app/frontend/dist/index.html`）与 `test_cli_returns_non_zero_when_verification_fails`（`:152`，断言 `main([]) == 1`），满足建议中「subprocess 或 urlopen 打桩」一途。
- 本轮新发现：1 条（minor）。
- 未进表的提示：
    - `fetch_served`（`scripts/spa_verify.py:33`）的 urlopen/超时路径仍无直接用例，属「可再补 case」，不阻断。
    - 复跑 `.venv/bin/python -m pytest tests/scripts/test_spa_verify.py tests/scripts/test_deploy_embedded.py -q --no-cov` → `19 passed`，与 `progress.md` 自述一致。
    - 契约区 drift 仅为范围区收紧与新增审计范围声明（落 Round 1 f0001 建议），AC 编号与文本未新增/删减，不属于未经确认的新 AC；AC 正文与范围区不同步已在 f0004 指出。
    - 部署侧未变：`scripts/deploy_embedded.sh:242` 调用点、`set -Eeuo pipefail` 下的非零退出中止、端口 37281、容器名 `kkmail-mail-core-app`、`/app/frontend/dist` 及原有失败消息文本均保持；`tests/scripts/test_deploy_embedded.py` 的编排断言本路未改动。
- 总体判断：Round 1 三条 minor 中 f0002、f0003 已消除，f0001 实现侧已修、AC 正文残留转 f0004（minor，处置改 spec）；无 critical / important。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`tests/scripts/test_spa_verify.py:62` 断言返回 `["assets/app.js", "assets/app.css"]` 且 `report` 逐文件收到 `verified app.js: 18 bytes` / `verified app.css: 15 bytes`；本轮复跑该文件与部署脚本测试 19 passed。
- AC-0002：TICK-VALID，re_verified。失败路径共 8 条用例：index 漂移、asset 漂移（报文件名）、index 缺失、无捕获 assets 引用、`..` 穿越（断言 `calls == [INDEX_PATH]`，未读取 dist 外路径）、读取失败包装、CLI 返回 1、非 `/assets/` 引用不入审计；全部通过。AC 正文残留的「绝对路径/非 `/assets/` 前缀」子句按 spec 文本缺陷处置（f0004），不影响可发生分支的实现与验证。

coverage = 2 / 2

verdict: PASS

## Round 3 (2026-12-13T10:17:29+08:00)

reviewed_scope: 844eedee7c75572c

### Findings

本轮无新增 finding（0 条）。

### 结论

- 前轮 finding 复核：
    - t0247_gen_f0004：已消除。`docs/tasks/t0247_deploy_spa_byte_compare_coverage/task.md:41` 的 AC-0002 已改为「任一被捕获 `/assets/*` asset 字节不一致、`index.html` 缺失/无可捕获 assets 引用，或引用路径包含 `..` 时……失败」，与 `task.md:17`（范围）、`task.md:20`（审计范围声明）以及实现 `scripts/spa_verify.py:38-47`（只保留 `..` 判断）、`:66-68`（无可捕获引用即失败）、`:76-79`（逐 asset 比对并报文件名）逐项对齐，同一契约区内不再有两套口径。
    - t0247_gen_f0001：已随 f0004 闭合。不可达的 `startswith("/assets/")` 与 `is_absolute()` 已删除，审计范围由范围区声明界定，AC 正文同步完成；`scripts/spa_verify.py` blob 与 Round 2 一致（`73c7775`），本轮无实现变动。
    - t0247_gen_f0002 / t0247_gen_f0003：维持已消除。`tests/scripts/test_spa_verify.py` blob 与 Round 2 一致（`17269c1`），仍为 9 条用例，交替断言未回退、`read_image_file` 包装与 `main()` 退码用例仍在。
- 本轮新发现：0 条。
- 未进表的提示：
    - 契约区 drift：本轮 AC-0002 文本收紧正是 Round 2 f0004 的处置内容，且为本轮派审指令指定复核项，属已确认的 spec 修正而非未经确认的新需求；变更只删除不可发生子句，未削减实现能力。
    - `scripts/deploy_embedded.sh`、`tests/scripts/test_deploy_embedded.py`、`scripts/spa_verify.py`、`tests/scripts/test_spa_verify.py` 四个文件的 blob 与 Round 2 完全相同（`aab9cb7` / `ca01f20` / `73c7775` / `17269c1`），本轮唯一交付变动是 `task.md` 的 AC 文本，未引入新行为面。
    - `fetch_served`（`scripts/spa_verify.py:33`）的 urlopen/超时路径仍无直接用例，属「可再补 case」，不阻断。
    - 复跑 `.venv/bin/python -m pytest tests/scripts/test_spa_verify.py tests/scripts/test_deploy_embedded.py -q --no-cov` → `19 passed`。
- 总体判断：契约区已自洽，全部前轮 minor 已消除，未发现新的 critical / important。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`tests/scripts/test_spa_verify.py:62` 断言返回 `["assets/app.js", "assets/app.css"]` 且 `report` 逐文件收到 `verified app.js: 18 bytes` / `verified app.css: 15 bytes`；本轮复跑 19 passed。
- AC-0002：TICK-VALID，re_verified。与更新后的正文逐项对应：index 漂移（`test_rejects_divergent_index_bytes`）、被捕获 asset 漂移（`test_rejects_divergent_asset_bytes_and_names_the_file`）、index 缺失（`test_rejects_missing_image_index`）、无可捕获 assets 引用（`test_rejects_index_without_asset_references`、`test_ignores_non_assets_references_and_requires_captured_assets`）、`..` 越界且不读 dist 外路径（`test_rejects_path_traversal_without_reading_outside_dist`，断言 `calls == [INDEX_PATH]`）、非零退出（`test_cli_returns_non_zero_when_verification_fails`）；本轮全部通过。

coverage = 2 / 2

verdict: PASS
