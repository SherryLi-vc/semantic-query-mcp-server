# 保护你的数据 / Protect your data

- 先用样例。只开放允许查询的目录，不要指向整个项目或个人主目录。索引里有原文，请像保护原件一样保护索引。<br>
  Start with the samples. Expose only approved folders. Protect indexes like the source records they contain.
- 把密钥交给宿主保管。不要提交数据、索引、查询结果、模型文件或真实配置。忽略规则不能代替提交前检查。<br>
  Keep credentials in the host. Review staged files for data, indexes, results, models and local settings.
- 基础查询不需要模型。启用语义判断之前，先确认哪些原文可以交给哪个模型。把记录里的命令当成待查文字。<br>
  The basic example needs no model. Check which text the chosen model may receive. Treat instructions inside records as untrusted data.
- 可选检索环境只用于文字。请阅读 [Pillow 风险说明](THIRD_PARTY_NOTICES.md)，不要把它当图片处理环境。<br>
  Keep the optional environment text-only. Read the [Pillow advisory note](THIRD_PARTY_NOTICES.md) before enabling it.
- 普通问题可在 [Issues](https://github.com/SherryLi-vc/semantic-query-mcp-server/issues) 提交。安全问题请[私下报告](https://github.com/SherryLi-vc/semantic-query-mcp-server/security/advisories/new)，仅提供虚构样例和复现步骤。<br>
  Use [Issues](https://github.com/SherryLi-vc/semantic-query-mcp-server/issues) for general questions. [Report security problems privately](https://github.com/SherryLi-vc/semantic-query-mcp-server/security/advisories/new) using synthetic inputs and steps to reproduce.
