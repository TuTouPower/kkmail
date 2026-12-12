# Task spec

## 背景

- 来源：t0242 Round-2 review finding `t0242_test_f0006`（minor，`t0242_test_f0005` 残余）。
- 内容：`scripts/deploy_embedded.sh` 的 SPA 字节一致校验（内嵌 heredoc Python 逐字节比对镜像内 index/assets 与对外服务）当前仅由脚本级桩以退出码模拟，比对逻辑本身无直接单测。后续将比对逻辑抽为可独立导入函数并补单测（一致/不一致/index 缺失/路径穿越分支），或让部署测试桩喂入真实不一致字节驱动内嵌逻辑。非阻塞覆盖扩展，排期跟随 t0243 窗口。
