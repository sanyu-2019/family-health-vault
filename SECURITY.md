# Security policy

This alpha is not certified for real patient data. Do not send real health records, access credentials, or exploitable private data in public issues. Report vulnerabilities through GitHub private vulnerability reporting if enabled; otherwise request a private contact channel without disclosing sensitive details. See [security model](docs/SECURITY_MODEL.md).

## v0.2 本机使用边界

- 仅在可信本机启动服务。令牌可访问整个库，成员代号仅用于筛选。不要在共享电脑、公网、反向代理或含不可信扩展的浏览器中使用。锁定清空页面，不撤销已发请求或其他会话。结束服务使令牌失效。
- 仅从可信源码目录指定 Vision 脚本。该选项会执行本机 Swift 代码。仅导入可信文件，扩展名检查无法验证二进制内容。网页会在预览和 OCR 前校验索引路径及原件哈希。下载原件会产生额外副本。
- 报告及指标在已解锁库中为明文。同一系统账户下的进程仍可读取或修改资料。文件权限与路径检查无法抵御恶意同账户进程的并发替换。请使用独立账户和加密卷。
- 不自动调用云服务。Google Drive 演练仅传输本地加密的合成快照，文件大小与时间等元数据仍可能可见。不得提交日志、令牌、密钥、真实资料或云盘路径。
