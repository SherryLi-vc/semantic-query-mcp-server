# 本地使用与复验 / Local setup and checks

在 Apple 芯片 Mac（macOS 14 或更高版本）上使用 CPython 3.11.11 和 uv。从新解压的项目根目录开始。安装需要互联网或备齐的本机缓存。锁文件固定了 macOS arm64 安装包，请勿直接用于其他平台。

Use CPython 3.11.11 and uv on Apple silicon with macOS 14 or later. Start at the extracted project root. Installation needs internet or a populated local cache. The wheel hashes are specific to this platform.

## 1. 先查样例 / Try the sample

按照 [README](README.md) 或 [English](README.en.md) 安装后，在同一目录运行以下命令。第一条只打印 MCP 配置，第二条执行自动测试。部分测试会在本机临时开启模拟服务，不需要外部模型。

After following the README, print the MCP configuration and run the tests. Some tests use temporary loopback servers. No external model is needed.

```sh
.venv/bin/python -B -m scripts.host_config examples
.venv/bin/python -B -m unittest discover -s tests
```

把打印结果中的服务配置合并到支持 mcpServers 的客户端。保持同一会话，先用 ingest_dataset 导入 apples.jsonl，再用 inspect_dataset 查看数量，keyword_search 查词，get_record 查原文。目录移动后重新生成配置。

Add the printed service to an MCP host that supports mcpServers. In the same session, import apples.jsonl with ingest_dataset, count records with inspect_dataset, then use keyword_search and get_record. Regenerate the config after moving the checkout.

可选的自然语言判断需要自行提供本机模型服务。在宿主设置 SQ_MODEL 与 SQ_ENDPOINT，地址格式为 http://127.0.0.1:PORT/v1/chat/completions。先用虚构数据确认模型能按约定返回结构化结果。参考 [.env.example](.env.example)，程序不会自动加载它。不要把密钥写进仓库。

Optional free-text judgments require a compatible local model. Set SQ_MODEL and SQ_ENDPOINT in the host using the loopback URL format above. Test structured replies with synthetic data first. The example environment file is not auto-loaded. Keep keys out of the repository.

## 2. 复验多字段查询 / Check field queries

以下是可选安装，会引入有[已知图片运算问题](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9)的 Pillow 13.0.0。只需要基础查询时可跳过。请先阅读[依赖和模型说明](THIRD_PARTY_NOTICES.md)。命令在项目外创建一个独立临时目录。模型下载需要 curl，已备好模型时可直接指定 SQ_HYBRID_ROOT 并跳过下载。所有命令在同一个终端中运行。

Skip this step for base queries. The optional dependencies include Pillow 13.0.0 with a [known ImageMath issue](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9). This setup uses a new temporary directory outside the checkout. Read the dependency and model notes first. Use curl for the initial asset download, or point SQ_HYBRID_ROOT at existing verified assets and skip the download. Keep the same shell.

```sh
work="$(mktemp -d)"
work="$(cd "$work" && pwd -P)"
uv venv --python 3.11.11 "$work/venv"
py="$work/venv/bin/python"
uv pip sync --python "$py" --require-hashes --only-binary :all: requirements-macos-arm64.lock retrieval-macos-arm64.lock
uv pip check --python "$py"
export SQ_HYBRID_ROOT="$work/assets"
"$py" -B -m scripts.fetch_retrieval_assets "$SQ_HYBRID_ROOT"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 SQ_QDRANT_MODE=memory
"$py" -B -m scripts.field_stdio_check --pinned --archive-check
```

复验会创建临时索引，加载示例中写好的复核意见，启动本地 MCP 子进程，核对翻页、权限、撤回和归档。它使用真实的本地检索模型，结果只说明样例可以复现。<br>
The check builds disposable indexes, applies sample reviews, runs the local MCP transport and verifies pagination, permissions, withdrawal and archive integrity. It exercises real local retrieval on known examples. It does not measure accuracy on unseen data.

| 样例 / Sample | 页 / Pages | 匹配 / Match | 冲突 / Conflict | 不确定 / Unknown | 待判 / Pending | 错误 / Error |
|---|---:|---:|---:|---:|---:|---:|
| [售后 / Service](examples/fields/requests/service.json) |4|3|1|4|0|0|
| [记忆 / Memory](examples/fields/requests/memory.json) |3|1|0|4|0|0|

## 3. 看懂结果 / Read the results

按字段查时，服务端指定身份、表和字段。只有宿主提供 field_search 和 field_page 时才使用这两个工具。complete 会列出范围内所有授权记录，fast 可能留下待判记录。请沿游标读取所有页。错误和过期结果要单独处理，不能当作零匹配。

Field queries use server-selected identities, tables and fields. Use field_search and field_page only when advertised. Follow every cursor. Complete mode lists every authorized ID in scope. Fast mode may leave pending work. Handle errors and stale results separately from zero matches.

[更多查询例子 / Query examples](skills/semantic-query/references/queries.md) · [数据安全 / Data safety](SECURITY.md)

## 4. 自己查一张表 / Query a table yourself

完成第 2 步后，在同一终端里运行。下面只操作虚构工单。它会新建索引、核对所有文字片段，导入 15 条样例复核意见，再按地区、型号、日期和两个字段查询。最后一条命令只打印宿主配置。重复试跑请换一个新的索引目录。

Continue in the same shell after step 2. This builds a new index, checks text chunks, applies 15 sample review entries and queries the synthetic tickets by region, model, date and two text fields. The final command prints the host configuration. Use a fresh index directory on each run.

```sh
export SQ_PROFILES="$PWD/examples/fields/profiles"
export SQ_TABLES="$PWD/examples/fields/data"
export SQ_FIELD_PROFILE=service SQ_PRINCIPAL=sample
export SQ_INDEX_HOME="$work/index" SQ_FIELD_ASSETS="$SQ_HYBRID_ROOT"
mkdir -m 700 "$SQ_INDEX_HOME"
"$py" -I -B scripts/field_admin.py backfill --profile service > "$work/index-job.json"
"$py" -I -B scripts/field_admin.py promote --profile service --index-version v1 --all-vectors
snap=$("$py" -c 'import json,sys; print(json.load(open(sys.argv[1]))["snap"])' "$work/index-job.json")
"$py" -I -B scripts/field_admin.py amend --profile service --snapshot "$snap" < examples/fields/requests/service-review.json
"$py" -I -B scripts/field_admin.py query --profile service --export < examples/fields/requests/service.json > "$work/results.json"
"$py" -c 'import json,sys; print(json.load(open(sys.argv[1]))["counts"])' "$work/results.json"
"$py" -B -m scripts.host_config --fields
```

完整结果在 `$work/results.json`。检查最上面的 counts，预期 3 条匹配、1 条冲突、4 条不确定。更换数据时不要沿用样例复核意见。不要把临时目录当长期存储，删除目录后对应的宿主配置会失效。

Inspect counts in `$work/results.json`. Expect three matches, one conflict and four uncertain outcomes. Never apply these sample reviews to other records. The printed configuration refers to temporary paths and stops working when they are removed.

<a id="browser-demo"></a>
## 浏览器演示 / Browser demo

从当前 main 分支下载源码，解压后打开 `docs/index.html`。保留旁边的三个 JS 文件。v0.1.0 压缩包里是旧的三张工单演示。

Download the current main branch, extract it and open `docs/index.html` with the three adjacent JS files in place. The v0.1.0 archive contains the earlier three-ticket walkthrough.

- [工单 / Tickets](https://sherryli-vc.github.io/semantic-query-mcp-server/?lang=zh) · [English](https://sherryli-vc.github.io/semantic-query-mcp-server/?lang=en)<br>
  描述栏支持异响和杂音，分析栏支持轴承磨损、磨损导致异响。两栏同时填写时需同时满足。其他词查原文和译文，可用空格分隔关键词。只找字词时，“已排除”也可能搜到。<br>
  Use “noise” in the problem field and “bearing wear” or “noise caused by bearing wear” in the notes. Both fields must match when filled. Other terms search source text and translations, including space-separated words. Text hits can include denials.
- [记忆 / Memory](https://sherryli-vc.github.io/semantic-query-mcp-server/?lang=zh&scene=memory) · [English](https://sherryli-vc.github.io/semantic-query-mcp-server/?lang=en&scene=memory)<br>
  时间是样例里的序号。关掉同步，回到 45，把记录截止时间从 40 调到 41。那杯拿铁在 40 时已经选了，41 时才记下来。先按时间确定偏好，再按人和原话筛选记录。<br>
  Times are sample ticks. Unlink the sliders, set event time to 45 and move the recording cutoff from 40 to 41. The latte choice took effect at 40 but was recorded at 41. The preference reflects the timeline before filtering records by subject and words.

演示范围是华东 MX 的 8 张样例工单和 5 条饮品记录。浏览器只查这些公开样例，不连接 MCP 服务，不做开放式模型推理。修改样例后可在基础环境运行 `python -m scripts.demo_index`，用项目的证据判断、条件组合与时间规则重新生成 `docs/samples.js`。

The browser searches eight sample MX tickets from East China and five drink records. It does not connect to an MCP server or run an open-ended language model. After fixture changes, run `python -m scripts.demo_index` in the base environment to rebuild the browser index with the project's evidence, logic and time rules.
