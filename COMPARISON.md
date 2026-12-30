# 产品定位与竞品分析 / Positioning and alternatives

**目标用户是需要逐条解释筛选结果的业务分析师与 Agent 集成团队。** 首选场景是售后工单复核。分析师能沿记录 ID 找回原文，集成团队能检查授权范围内还有多少条没有判完。第二个场景是按时间回溯个人偏好。

**Built for analysts and agent teams who need to explain record-level decisions.** Service ticket review is the first use case. Analysts can trace each decision to a record, and integrators can account for unfinished work across the authorized scope. Historical preference queries are a second application.

## 选型 / When to choose each project

下表按官方项目文档比较工作流。链接指向上游，未进行跨产品性能测试。<br>
This workflow comparison draws on the linked upstream documentation. No cross-product speed or accuracy tests were run.

| 项目 / Project | 优先选择它的场景 / Best fit | 与本项目的分工 / Where Semantic Query fits |
|---|---|---|
| [Qdrant MCP Server](https://github.com/qdrant/mcp-server-qdrant#tools) | Agent 通过 `qdrant-store` 和 `qdrant-find` 存取相关片段。 / Store and retrieve relevant passages through MCP. | 要列出所有授权工单并解释每项判定时，用分栏查询及覆盖统计。 / Use field queries and coverage counts when each authorized ticket needs an outcome. |
| [LOTUS](https://github.com/lotus-data/lotus) | 在 Python 数据分析流程中组合语义过滤、连接和聚合。 / Compose semantic filters, joins and aggregations in Python. | 最接近的分析替代方案。固定业务查询可以交给受控 MCP 接口执行，由宿主配置身份和字段。 / The closest analytics alternative. For repeatable reviews, expose a bounded MCP interface with host-defined identities and fields. |
| [Graphiti](https://github.com/getzep/graphiti) | 持续构建实体关系图，追踪事实的有效期及来源。 / Maintain a temporal graph of entities, relationships and source episodes. | 已有结构化记忆表、只需回答某时点已知信息时，可直接投影快照。复杂多跳关系更适合图。 / Query existing memory snapshots as of a cutoff. Prefer a graph for multi-hop relationships. |
| [pgvector](https://github.com/pgvector/pgvector#hybrid-search) | 在 PostgreSQL 里把向量近邻和全文搜索结合。 / Combine nearest neighbors with full-text search inside PostgreSQL. | 已有数据库可承担召回。本项目用本地 SQLite 快照追踪判定，尚无实时数据库同步。 / Existing databases can handle retrieval. This project tracks judgments on local SQLite snapshots and lacks continuous synchronization. |

## 如何检验差异 / How to test the distinction

以“异响且证实轴承磨损”为例，先冻结相同权限、日期范围和盲标工单。要求各方案返回 ID 和原文片段，分别统计误报、漏报、证据支持率、未知、未完成、耗时和模型调用。单独检查“排除磨损”和“怀疑磨损”。若业务只需要几条相关文章，优先评估轻量检索方案。

For “abnormal noise with confirmed bearing wear,” freeze permissions, dates and independently labeled tickets. Collect IDs and excerpts from every system. Measure false positives, misses, evidence support, unknowns, unfinished work, latency and model calls. Score ruled-out and suspected wear separately. If a few relevant documents suffice, evaluate simpler retrieval first.

**当前限制 / Current limits**　完整枚举需要更多工作，范围驻留内存。已见样例无法证明真实业务准确率。生产网关、最终镜像和现场回滚仍待验证。<br>
Full enumeration adds work and holds the scope in memory. Seen examples cannot establish business accuracy. The production gateway, final image and on-site rollback still await verification.
