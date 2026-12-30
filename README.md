# Semantic Query MCP

**中文**　[English](README.en.md)　·　[**在线体验**](https://sherryli-vc.github.io/semantic-query-mcp-server/?lang=zh)

[![Python 3.11.11](docs/media/python.svg)](pyproject.toml) [![Apache 2.0](docs/media/license.svg)](LICENSE)

**给 AI 助手用的 MCP 服务，能按条件查记录，并引用原话说明理由。**

三张工单都提到轴承磨损。哪张确认了磨损，哪张排除了磨损，哪张只是猜测？

<picture>
  <source media="(max-width: 640px)" srcset="docs/media/tickets.svg">
  <img src="docs/media/evidence.svg" alt="工单 A 确认磨损，B 排除磨损，C 只是怀疑 / A confirms wear, B rules it out, C only suspects it">
</picture>

在[互动演示](https://sherryli-vc.github.io/semantic-query-mcp-server/?lang=zh)里点选工单，看看哪几个字改变了判断。示例使用[前三张工单](examples/fields/data/service.jsonl)和[预设答案](examples/fields/requests/service-labels.json)。也可以[下载源码](https://github.com/SherryLi-vc/semantic-query-mcp-server/releases/latest)，解压后打开 `docs/demo.html` 离线体验。

- **分开查**：在故障描述里找异响，在检修结果里找磨损。[两者是否有关](examples/fields/requests/cause.json)要另查。
- **看原话**：按记录编号找回原文，核对 AI 引用的那句话。
- **看还差多少**：分清哪些记录证据不够，哪些还没查。
- **回到当时**：只看[当时已经知道的偏好](examples/fields/requests/memory.json)，避免把后来的更正算进去。

## 快速开始

在装有 [uv](https://docs.astral.sh/uv/) 的 Apple 芯片 Mac 上（macOS 14 或更高版本），进入刚下载的项目目录。下面的命令会启动 MCP 服务，用苹果样例试查关键词，无需模型密钥。

```sh
uv venv --python 3.11.11
uv pip sync --require-hashes --only-binary :all: requirements-macos-arm64.lock
uv pip check
export SQ_DATA_ROOT="$PWD/examples"
.venv/bin/python -B -m scripts.client apples.jsonl --terms Honeycrisp crisp juicy
```

严格匹配和扩展匹配都应找到 `ridge` 和 `valley`，全文搜索只找到 `valley`。要试上面的工单查询，还需按[接入指南](GUIDE.md)准备本地模型和检索环境。

[如何选用](COMPARISON.md)　·　[给 AI 的使用说明](skills/semantic-query/SKILL.md)　·　[数据安全](SECURITY.md)

## 许可与可选依赖

项目采用 [Apache 2.0 许可](LICENSE)。第三方代码和模型按[各自的条款](THIRD_PARTY_NOTICES.md)使用。基础版不安装 Pillow。可选文字检索会安装 Pillow 13.0.0，使用前请阅读[图片运算安全公告](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9)。本次只发布源码，不附带预装环境或模型权重。
