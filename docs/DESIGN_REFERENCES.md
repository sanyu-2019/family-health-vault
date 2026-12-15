# Design references / 致谢

本项目独立编写，当前版本未复制下列项目源码或提示词，不捆绑其依赖；后续引入第三方代码前须核对许可证、署名和安全边界。以下是设计参考，不代表这些项目认可本项目。

| 项目 | 借鉴方向 |
|---|---|
| [AI Health Vault](https://github.com/runesleo/ai-health-vault) | 家庭档案、体检报告与就诊工作流 |
| [HealthTrace](https://github.com/ttsdj/HealthTrace) | 患者范围、候选事实审核、证据来源 |
| [Angelica-PHR](https://github.com/ChinaOMAHA/Angelica-PHR) | 原始附件、文件清单、长期迁移 |
| [Paperless-ngx](https://github.com/paperless-ngx/paperless-ngx) | 文档索引、去重、分类、原件保留 |
| [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) | 未来中文 OCR/表格适配器 |
| [OCRmyPDF](https://github.com/ocrmypdf/OCRmyPDF) | 未来可搜索 PDF 副本 |
| [Apple Vision](https://developer.apple.com/documentation/vision/) | 可选的本地 OCR 平台接口 |
| [rclone crypt](https://rclone.org/crypt/) | 客户端加密备份（外部工具） |
| [Restic](https://github.com/restic/restic) | 快照、恢复、独立备份设计 |
| [SQLite](https://sqlite.org/) | 本地事务和查询，当前 Python 标准库 sqlite3 |
| [HL7 FHIR](https://hl7.org/fhir/) | 后续医疗记录字段映射参考 |
| [Open Policy Agent](https://github.com/open-policy-agent/opa) | 后续默认拒绝、最小权限的设计参考 |
| [OwnChart](https://github.com/nickpdawson/OwnChart) | 时间轴和可溯源查询的参考候选 |
| [Asclepius](https://github.com/giovi321/asclepius) | 影像资料和检索工作流参考候选 |

## Acknowledgments
- 项目发起、需求、审查与维护：项目所有者及人类贡献者。
- AI-assisted architecture, implementation drafts and tests: ChatGPT (OpenAI).
