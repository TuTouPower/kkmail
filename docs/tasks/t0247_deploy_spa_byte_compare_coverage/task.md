# Task spec

## 背景

- 来源：`t0242` Round-2 review finding `t0242_test_f0006`（minor，`t0242_test_f0005` 残余）。
- 内容：`scripts/deploy_embedded.sh` 的 SPA 字节一致校验（内嵌 heredoc Python 逐字节比对镜像内 `index.html`/assets 与对外服务）当前仅由脚本级桩以退出码模拟，比对逻辑本身无直接单测。现有 `tests/scripts/test_deploy_embedded.py` 只替换 Python 段为固定退出码，未触达真实比对分支。

本 task 把比对逻辑抽为可独立导入的模块并补直接单测，部署脚本改为调用该模块，行为保持不变。

## 契约区

### 范围

- 新增 `scripts/spa_verify.py`（或等价可导入模块），提供：
    - 从对外服务抓取 `index.html` 与 `/assets/*` 字节；
    - 与镜像内 `/app/frontend/dist/` 文件逐字节比较；
    - index 缺失、无可捕获 `/assets/` 引用、asset 路径越界（`..`）时明确失败；
    - 任一字节不一致时输出具体文件并返回非零退出码。
- `scripts/deploy_embedded.sh` 的内嵌 heredoc 替换为调用该模块，保留原有端口、容器名与失败消息语义。
- 审计范围是被 `src|href="/assets/…"` 正则捕获的引用；`/favicon.svg`、`/theme_bootstrap.js` 等非 `/assets/` 引用不在本校验范围。
- 新增 `tests/scripts/test_spa_verify.py`，直接驱动模块的抓取/比较接口，覆盖：
    - index 与全部 assets 一致 → 通过；
    - index 不一致或 asset 不一致 → 失败；
    - index 缺失 / 无 asset 引用 / 路径穿越 → 失败且不读取越界路径。

### 非范围

- 不修改部署步骤、镜像构建、备份/切换顺序或端口。
- 不引入新运行时依赖；仅复用标准库。
- 不改变现有 `test_deploy_embedded.py` 的脚本级编排断言。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：部署 SPA 校验逻辑可由独立测试直接调用；当镜像内 `index.html` 与全部被引用 `/assets/*` 文件和对外服务返回字节完全一致时，校验通过并逐个报告已校验文件。
- [x] AC-0002：当 `index.html` 字节不一致、任一被捕获 `/assets/*` asset 字节不一致、`index.html` 缺失/无可捕获 assets 引用，或引用路径包含 `..` 时，校验以非零退出或抛出明确错误失败，且不会读取镜像 `dist` 目录之外的路径。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试：`tests/scripts/test_spa_verify.py` 以注入的镜像命令与 URL 抓取函数驱动一致/不一致/缺失/穿越分支；不需要真实容器。

## 上下文区

- 关联 spec：docs/specs/testing_quality.md
- 来源：`t0242` Round-2 review finding `t0242_test_f0006`

### 有意不测

- 不测真实容器内 `/app/frontend/dist` 与宿主机器的字节一致性：该路径依赖完整部署环境，部署脚本仍保留运行时校验。

### 测试策略

- 将抓取（`docker exec cat`、`urlopen`）通过参数注入，测试提供内存替身。
- 对 index/assets 构造一致、单字节差异、缺失、空引用与路径穿越场景，断言返回码/异常与错误消息。
- 部署脚本改为 `python3 scripts/spa_verify.py` 后，保留 `test_deploy_embedded.py` 的编排桩。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。当前脚本的容器名、端口、`/app/frontend/dist` 布局与 `/assets/` 引用格式均已核实。

### 风险与回退

- 风险：抽取后若 CLI 参数与脚本调用不一致，部署时校验可能被跳过；以脚本级测试和模块级测试双重覆盖。
- 回退：纯脚本重构，单次实现 commit 可整体 `git revert`。

### 依赖与约束

- 依赖：`t0242`（单容器部署脚本与 SPA 校验步骤）。
- 冲突：无。
- 约束：single review；零部署行为变化、零新增依赖。

### Finalization 时更新的 blueprint

- 无长期 spec 变更：`specs_index: not_applicable: 纯部署校验覆盖扩展，不改变对外契约`。
