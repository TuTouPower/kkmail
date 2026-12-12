# Task spec

## 背景

- 来源：t0242 Round-1 review finding `t0242_test_f0004`（minor）。
- 内容：t0242 已验证主镜像内 `pg_dump` 备份与宿主代理跨库恢复，但「主镜像内 `pg_restore` 完成跨库恢复」无直接用例。后续在 `tests/mail_core/test_backup_container_permissions.py` 增补一次镜像内恢复断言（容器内 `restore_backup_package` 或 `pg_restore` 至隔离目标库并解密核验），或在 drill 中切换 PATH 至镜像内客户端。非阻塞项，排期跟随 T0243 数据库重塑窗口一并收口。
