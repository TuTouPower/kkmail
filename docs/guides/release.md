# 发版说明

历史发版提交与标签记录通过 `git tag -l 'v*'` 与 `git log` 查阅。

## 分支与版本

- 稳定分支：`main`。版本号遵循 `MAJOR.MINOR.PATCH`，唯一同步位置为仓库根 `VERSION` 与 `src/desktop/package.json` 的 `"version"` 字段。
- 本仓库不启用 GitHub Actions 远程发布工作流；所有门禁校验、镜像构建与桌面打包均在本地受控环境完成后再推送标签。

## 产物清单

|产物|构建入口与说明|
|---|---|
|Docker 镜像|`Dockerfile.mail-core`（含 API、Worker 与前端生产 SPA；构建前须确保 `config/base_images.lock` 基础镜像已按 [deployment.md](deployment.md) 导入本地 daemon）|
|桌面安装包|在仓库根依次执行 `./scripts/build-sidecar.sh`（PyInstaller 构建后端 sidecar）、`./scripts/fetch-pg-binaries.sh`（准备匹配平台 PostgreSQL 16 二进制），再在 `src/desktop/` 执行 `npm run dist:<平台>`|

## 发版前检查（全部通过方可继续，任一失败立即停止）

在仓库根目录且工作区干净（`git status --short` 无输出）的前提下依次核验：

1. 本地全量门禁通过：
    - 模板契约：`pytest .repo_template/tests -q -m contract`
    - 敏感文档扫描：`python3 scripts/check_doc_sensitive.py docs --check`
    - 后端全量（需本地 Docker 与 `KKMAIL_TEST_PG_PASSWORD`）：`scripts/run-mail-core-tests.sh run`
    - 前端全量：`(cd src/frontend && npm run lint && npx tsc -b && npm test && npm run build)`
    - 桌面单测与打包冒烟：`(cd src/desktop && npm test && npm run test:packaged)`
    - 浏览器端到端：`npm --prefix src/frontend run test:e2e` 与 `python3 scripts/run_full_stack_e2e.py`
2. `VERSION` 与 `src/desktop/package.json` 版本号完全一致，且目标标签 `vX.Y.Z` 在本地与远端均尚未存在（`git tag -l vX.Y.Z` 为空）。
3. 架构、规格与运维指南变更已同步入库。

## 发版与打标步骤

以下命令会修改远端 `main` 分支与公开标签，执行前须获明确发版授权：

```bash
# 在仓库根目录执行；仅允许快进合并，遇到分叉立即停止排查
git checkout main && git pull --ff-only origin main
echo X.Y.Z > VERSION   # 同步修改 src/desktop/package.json 中的 "version": "X.Y.Z"
git add VERSION src/desktop/package.json
git commit -m "chore(release): vX.Y.Z"
git tag vX.Y.Z

# 再次确认产物构建与冒烟通过后再推送远端（禁止 --force）
git push origin main
git push origin vX.Y.Z
```

## 发版后核对与失败处置

- **发版后核对**：
    - Docker 部署：启动新镜像容器后 `GET /ready` 与 `GET /health` 均返回 HTTP `200`，响应头与静态首页正常返回。
    - 桌面安装包：在隔离测试用户目录首次启动，自动创建 `mail-core-data/secrets/` 与一次性初始登录密码弹窗，`/health` 就绪且可正常登录。
- **失败停止与恢复**：
    - 若在 `git push` **之前**发现门禁或构建失败：执行 `git tag -d vX.Y.Z` 并用 `git reset --soft HEAD~1` 撤回本地版本提交，修复并重跑全部门禁后再重新打标。
    - 若标签**已推送远端**后发现缺陷：不得强制改写已发布标签或 `force-push` `main`；应在 `main` 提交前向修复并按 `X.Y.(Z+1)` 发布补丁版本。
