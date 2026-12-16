# Google Drive 加密备份（人工配置）

**不要直接把明文 vault 或导出的 JSON 上传到 Google Drive。** 先使用本地加密卷，再使用 rclone 的 crypt remote 做客户端加密。不要将 rclone 配置、密码、第二密码或解密钥匙提供给 Codex 或其他 AI。

1. 以可信本地账户运行 `rclone config`，创建名为 `healthcrypt` 的 crypt remote，底层指向专用的 `gdrive:Family-Health-Vault-Encrypted`。选择标准文件名加密及目录名加密，独立生成密码和第二密码，并离线备份恢复信息。检查该 remote 确实为 crypt 类型，非 Google Drive 直连。
2. 备份前退出所有正在操作档案的进程；确保 SQLite 没有活跃事务。将 VAULT 指向已挂载的加密卷内的真实路径。
3. 每次创建独立快照目录，不使用 `sync` 删除历史。以下命令由人手动执行：

```bash
# VAULT 已设置为本地档案库路径
rclone listremotes
SNAPSHOT="$(date -u +%Y%m%dT%H%M%SZ)"
rclone copy "$VAULT" "healthcrypt:snapshots/$SNAPSHOT" --immutable -P
rclone cryptcheck "$VAULT" "healthcrypt:snapshots/$SNAPSHOT"
```

4. 通过 Google Drive 网页检查该目录仅有密文对象及加密名称，不显示原始照片/病历内容。文件数量、大小和时间等部分元数据仍可能泄露。
5. 恢复到**新建、空的、0700 权限的独立加密卷目录**，不能覆盖当前库。`rclone copy "healthcrypt:snapshots/$SNAPSHOT" "$RESTORE"`；检查权限后运行 `fhv --vault "$RESTORE" verify` 和 `search`。保留至少一份独立离线备份，避免账户丢失和远端误删除。

参考：https://rclone.org/crypt/ 与 https://rclone.org/commands/rclone_cryptcheck/ 。无自动备份任务。v0.2 已用临时密钥在本地加密合成快照，上传至 Google Drive 后下载恢复。上面的长期 crypt remote 与离线密钥恢复流程仍需独立验证。
