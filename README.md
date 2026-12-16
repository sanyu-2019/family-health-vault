# Family Health Vault · 家庭健康档案库

**v0.2.0-alpha**

**Local-first, privacy-first, evidence-first.** 用于家庭医疗照片、PDF、处方和检查报告的本地归档与查询；不提供医疗诊断。

> v0.2.0-alpha：本地网页和命令行原型，不是经过安全审计的医疗信息系统。禁止在完成本机隔离和备份恢复验证之前导入真实病历。

## 已实现

- 图片、PDF、DICOM 文件原样复制；每份记录分配随机 ID，SHA-256 校验；按家庭成员去重。
- SQLite 索引，按成员、日期、医院、类别及 OCR 文本搜索（支持中文子串）。
- 人工审核状态，单份已审核记录显式导出；不联网，不调用模型，不自动上传。
- 本地审计事件、文件完整性检查；拒绝在 Git 仓库内初始化健康档案。
- POSIX 目录 0700 / 文件 0600；macOS Vision OCR 辅助脚本（支持图片和逐页 PDF）。

## 本地网页与 OCR

新增本地网页、批量导入、图片 OCR 接口、人工指标及历史对比、独立一致性快照。详见 [v0.2 操作与限制](docs/V0.2.md)。已完成合成数据的 Google Drive 密文恢复演练。请先阅读[验收记录](docs/V0.2.md#验收记录)和[安全限制](SECURITY.md)。

## 快速开始（仅虚构测试数据）

Python 3.10+，运行时不需要第三方 Python 依赖。macOS/Linux：

```bash
# 在项目目录内运行
export PYTHONPATH="$PWD/src"
python3 -m unittest discover -s tests -v
# 创建独立的演示目录；macOS /var 软链接使用真实路径
DEMO="$(mktemp -d)"
DEMO="$(cd "$DEMO" && pwd -P)"
VAULT="$DEMO/vault"
printf 'synthetic file, not a medical image' > "$DEMO/example.jpg"
printf '虚构体检报告，仅测试检索' > "$DEMO/ocr.txt"
python3 -m family_health_vault --vault "$VAULT" init
python3 -m family_health_vault --vault "$VAULT" import "$DEMO/example.jpg" \
  --member P01 --date 2026-01-01 --category 体检 --ocr-text "$DEMO/ocr.txt"
python3 -m family_health_vault --vault "$VAULT" search --member P01 --query 体检
python3 -m family_health_vault --vault "$VAULT" verify
```

可选安装：`python3 -m pip install .`（构建阶段可能下载 setuptools；运行时无网络）。安装后可使用 `fhv` 命令。不要把演示命令中的伪图像当成真实图像验证。

启动本地网页（复用上面的演示库，macOS 源码目录）：

```bash
python3 -m family_health_vault.phase2 --vault "$VAULT" web --vision-script "$PWD/tools/vision_ocr.swift"
```

打开终端打印的回环网址，粘贴当次令牌。其他平台省略 `--vision-script`，使用人工录入。选择合成图片或扫描 PDF，按报告日期分批导入。查找当前成员，打开原件并识别。逐项核对候选文字后确认审核，再填入候选、核对页码和单位、保存指标。历史对比需要同名同单位。锁定只清空当前页面，停止服务请按 Ctrl+C。

## 工作流程

1. 将资料导入独立、已解锁的加密卷（不在代码目录内）。原始文件不修改；OCR 文本为未经核验的候选内容。
2. 按成员和日期检索。`show` 会将记录与 OCR 文本输出到终端；只在可信本地人工会话使用。
3. 人工对照原件，纠正文字并审核。审核意味着资料录入核对，不代表临床诊断或专业认证。
4. 仅在明确同意时导出单条已审核记录，再人工脱敏；程序本身不会发送给 AI。
5. 暂停所有档案操作后执行独立加密备份，定期恢复到临时加密卷验证。

```bash
# 将 RECORD_ID 替换为 import 输出的记录 id
python3 -m family_health_vault --vault "$VAULT" show --member P01 --id RECORD_ID
python3 -m family_health_vault --vault "$VAULT" review --member P01 --id RECORD_ID --ocr-text "$DEMO/ocr.txt"
python3 -m family_health_vault --vault "$VAULT" export --member P01 --id RECORD_ID --output "$DEMO/export.json"
```

macOS 本地 OCR（需 Xcode Command Line Tools，支持语言取决于系统版本）：

```bash
umask 077
swift tools/vision_ocr.swift /path/to/image.jpg > /path/on/encrypted-volume/ocr.txt
```

合成中文样张的识别结果仅适用于本次样本。OCR 不可直接用来确认诊断、处方剂量或正常值；尤其需要核对单位、小数点、参考范围及报告日期。PDF 最多识别 40 页，DICOM 只归档。

## 安全边界

详见 [安全模型](docs/SECURITY_MODEL.md)、[Google Drive 加密备份](docs/BACKUP.md)。本项目不包含加密引擎，依赖独立加密卷和 rclone crypt 或其他可信加密备份工具。SQLite 和 OCR 明文在解锁卷中可被有权限的进程读取；成员过滤不是不同用户之间的授权边界。**AI Skill 不是权限边界。** 不向模型开放整个目录或密钥，不在公网部署，不把任何真实病历提交到 GitHub。

## 项目路线图

见 [ROADMAP](docs/ROADMAP.md) 和 [设计来源](docs/DESIGN_REFERENCES.md)。

## 贡献与协议

MIT。项目由维护者负责决策、代码审查及发布；ChatGPT（OpenAI）参与早期架构设计、代码草拟和测试辅助。AI 并非 GitHub 用户、医疗专家或独立责任主体。欢迎贡献，但禁止在 Issue、PR、日志、截图或测试样例中提交可识别的真实医疗数据。

可选 [Codex Skill 模板](integrations/codex/family-health-vault/SKILL.md) 仅用于解释命令、维护代码及处理人工主动提供的脱敏副本，未自动安装，也不赋予档案读取权限。
