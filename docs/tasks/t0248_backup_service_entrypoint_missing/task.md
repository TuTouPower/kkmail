# Task spec

## 背景

- 现象：2026-12-13 t0242/t0243 合入 main 后执行 `scripts/deploy_embedded.sh`，在密封备份容器创建阶段失败：`exec: "-c": executable file not found in $PATH`（日志 `.scratch/deploy_t0243b.log`）。现网旧容器未切换、仍 healthy。
- 影响：唯一单容器部署脚本的密封备份门禁不可达，任何升级部署在此步中断（后续构建/切换/验证均不执行）；全新空库部署跳过备份不触发，但存量库升级必现。
- 根因：`docker-compose.embedded.yml` 的 `backup` 服务 `command` 为 `["-c", "<python 代码>"]`，意图由镜像入口 `python3 -c` 执行；但 `Dockerfile.mail-core` 无 ENTRYPOINT（仅 `CMD ["uvicorn", ...]`），compose `command` 覆盖镜像 CMD 后容器直接 exec 名为 `-c` 的可执行文件。同类扫描：compose 内仅 backup 服务以 `-c` 开头（app 用镜像 CMD、postgres 为镜像入口自带命令），无其他同类。
- 测试缺口：`tests/scripts/test_deploy_embedded.py` 以桩 `docker` 驱动部署脚本，拓扑测试未断言 backup 服务的有效入口点；真实备份演练用显式 `--entrypoint` 覆盖调用，掩盖默认 command 缺陷。应补拓扑层断言：渲染后 backup 服务 entrypoint 为 `python3`。
- 线索：`.scratch/deploy_t0243b.log`（部署失败日志）；复现：`docker compose -f docker-compose.embedded.yml config` 查看 backup 的 entrypoint 缺失且 command 以 `-c` 开头。
