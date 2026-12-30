# 第三方代码与依赖 / Third-party code and dependencies

本清单只适用于这份源码。安装包、解释器、数据库运行库、镜像和模型文件均未随附。若要把它们打包提供给他人，请按实际内容重新核对许可、署名、源码提供要求和安全公告。

This inventory covers the source tree. Python, SQLite binaries, wheels, images and model files are not bundled. Review licenses, attribution, source obligations and advisories again before packaging any of those artifacts.

## 随附源码 / Included source

[LOTUS](https://github.com/lotus-data/lotus) · lotus-ai 1.2.4 · Apache-2.0 · [许可原文 / License](src/semantic_query/_lotus_text/LICENSE) · [来源与修改 / Origin and changes](src/semantic_query/_lotus_text/ORIGIN.md)

仅提取文字处理所需的部分，保留默认映射功能。调整了导入、提示格式和类型标注，移除原始调试日志，拒绝未支持的模式。源码中保留修改标记。用于复核的 [上游安装包](https://pypi.org/project/lotus-ai/1.2.4/#files) 内没有单独的 NOTICE 文件。可用[提取脚本](scripts/prepare_lotus.py)在临时副本中重建，脚本会覆盖该子目录的输出。

Only text mapping definitions are included. Imports, prompt formatting and annotations were adapted, raw debug logs removed and unsupported modes rejected. The source carries change notices. The upstream wheel contains no separate NOTICE. Rebuild with the linked script in a disposable copy because it writes the extracted files.

## 安装时下载 / Installed separately

[依赖清单 / Dependency inventory](DEPENDENCIES.csv) 列出 29 个基础包和 29 个可选增量包的版本、声明许可、安装包名称、SHA-256 和出处。最后一列通常相对于安装环境的 site-packages。tokenizers 0.23.3 的安装包未附独立许可文件，已列出[上游原文](https://github.com/huggingface/tokenizers/blob/301277072263fb3830eb66eec7e47adadf76f1dc/LICENSE)。NumPy 由[独立构建仓库](https://github.com/numpy/numpy-release)发布。

The CSV covers 29 base packages and 29 additional retrieval packages. The last column refers to the installed site-packages directory or the upstream license. These package-level declarations do not clear embedded libraries for redistribution. Check certifi (MPL-2.0), tqdm (MPL-2.0 AND MIT), NumPy and native components when changing the distribution format.

## 已知限制 / Known limitations

[FastEmbed](https://pypi.org/project/fastembed/0.10.0/) 依赖 Pillow 13.0.0。[安全公告](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) 涉及图片计算。这里仅处理文字，项目源码没有调用 ImageMath。基础安装不含 Pillow。需要避免受影响软件包时，请只装基础版。待上游修复后更新锁文件并复验。

FastEmbed installs Pillow 13.0.0. The advisory above concerns ImageMath. The project's text workflow does not call ImageMath. Use the base install to avoid the affected dependency. Recheck the advisory and retest before updating the pin.

## 可选模型 / Optional models

[多语言 MiniLM / Multilingual MiniLM](https://huggingface.co/Qdrant/paraphrase-multilingual-MiniLM-L12-v2-onnx-Q/tree/faf4aa4225822f3bc6376869cb1164e8e3feedd0) · [BM25](https://huggingface.co/Qdrant/bm25/tree/22b8d2af71a76161e18dd432d2cee0eefa66e412) · [文件指纹 / File hashes](scripts/retrieval-assets.json)

清单记录的上游标记为 Apache-2.0。请在下载前核对模型、分词文件和原始模型条款。模型不包含在本项目的许可中。<br>
The manifest records Apache-2.0 metadata. Review the model, tokenizer and original model terms before downloading. This project grants no rights to the model files.
