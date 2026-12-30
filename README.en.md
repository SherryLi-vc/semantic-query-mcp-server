# Semantic Query MCP

[中文](README.md)　**English**　·　[**Search tickets](https://sherryli-vc.github.io/semantic-query-mcp-server/?lang=en)　·　[**Explore memory](https://sherryli-vc.github.io/semantic-query-mcp-server/?lang=en&scene=memory)

[![Python 3.11.11](docs/media/python.svg)](pyproject.toml) [![Apache 2.0](docs/media/license.svg)](LICENSE)

**An MCP server that lets AI assistants check records and quote the words behind each decision.**

Three tickets mention bearing wear. Which one confirms it, which rules it out, and which reports a suspicion?

<picture>
  <source media="(max-width: 640px)" srcset="docs/media/tickets.svg">
  <img src="docs/media/evidence.svg" alt="工单 A 确认磨损，B 排除磨损，C 只是怀疑 / A confirms wear, B rules it out, C only suspects it">
</picture>

Try “noise” and “bearing wear” in the [ticket search](https://sherryli-vc.github.io/semantic-query-mcp-server/?lang=en), or move the time sliders in [memory](https://sherryli-vc.github.io/semantic-query-mcp-server/?lang=en&scene=memory). The browser combines reviewed sample evidence and time rules locally. Other words use text matching. No queries are uploaded and no AI service is called. [Run offline](GUIDE.md#browser-demo).

- **Search by field**: Look for noise in the description and wear in the inspection notes. [Causation](examples/fields/requests/cause.json) needs a separate check.
- **Read the source**: Use a record ID to check the exact words the assistant quoted.
- **Check coverage**: See which records lack evidence and which still need review.
- **Look back**: Read [preferences known at the time](examples/fields/requests/memory.json) without applying later corrections.

## Quick start

From a fresh checkout on an Apple silicon Mac with [uv](https://docs.astral.sh/uv/) and macOS 14 or later, start an MCP server and search sample apple records by keyword. No model key is needed.

```sh
uv venv --python 3.11.11
uv pip sync --require-hashes --only-binary :all: requirements-macos-arm64.lock
uv pip check
export SQ_DATA_ROOT="$PWD/examples"
.venv/bin/python -B -m scripts.client apples.jsonl --terms Honeycrisp crisp juicy
```

Strict and expanded searches should both return `ridge` and `valley`. Full-text search returns only `valley`. The ticket workflow also needs local model files and a separate environment. See the [setup guide](GUIDE.md).

[Compare alternatives](COMPARISON.md)　·　[Agent Skill](skills/semantic-query/SKILL.md)　·　[Data safety](SECURITY.md)

## License and optional dependencies

The project is licensed under [Apache 2.0](LICENSE). [Third-party terms](THIRD_PARTY_NOTICES.md) apply separately. The base install excludes Pillow. Optional text retrieval pulls in Pillow 13.0.0, which has a [known ImageMath issue](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9). This source release includes no preinstalled environment or model weights.
