# pubmed_mcp

PubMed 检索和分析的 MCP server。按关键词搜文献、按 PMID 拉取、统计热点和发文量，结果存成本地 JSON。

## 准备

Python 3.10+。NCBI 要求提供联系邮箱，API key 可选，有 key 更不容易被限速。

```bash
export NCBI_USER_EMAIL="you@example.com"
export NCBI_USER_API_KEY="your_api_key"   # 可选
```

API key：登录 [PubMed](https://pubmed.ncbi.nlm.nih.gov/) → 头像 → Account Settings → API Keys。
调用时请遵守 [NCBI Entrez 使用政策](https://www.ncbi.nlm.nih.gov/books/NBK25497/#chapter2.Usage_Guidelines_and_Requiremen)。

## 安装

```bash
uv pip install -e .
uv run pubmed_mcp
```

结果写在进程工作目录下的 `results/`，不会写进包里。

开发依赖和测试：

```bash
uv pip install -e ".[dev]"
uv run pytest -q
```

## MCP 配置

把下面这段合并进 MCP host 的配置，路径和邮箱换成自己的：

```json
{
  "mcpServers": {
    "pubmed_mcp": {
      "command": "uv",
      "args": [
        "run",
        "--directory",
        "/path/to/pubmed_mcp",
        "pubmed_mcp"
      ],
      "env": {
        "NCBI_USER_EMAIL": "you@example.com",
        "NCBI_USER_API_KEY": "your_api_key"
      }
    }
  }
}
```

Windows 可以把 `command` 改成 `cmd`，`args` 前面加 `/c`。

## 怎么用

检索或按 PMID 拉取会在 `results/` 下生成 JSON。分析工具只读这些 JSON。需要给文献管理软件时，再用 `export_articles` 导出 BibTeX 或 CSV。

检索尽量用 PubMed 高级语法，例如：

```
((prostat*[Title/Abstract]) AND (cancer[Title/Abstract])) AND (immu*[Title/Abstract])
```

## 工具

| 工具 | 作用 |
|---|---|
| `search_pubmed` | 按查询检索，保存为 JSON。日期 `YYYY/MM/DD`，起止都可以省略。`max_results` 默认 1000。`deduplicate=true` 时按 PMID / DOI / 标题去重后再保存。`publication_type` 限定文献类型（如 `Review`、`Randomized Controlled Trial`），`free_fulltext_only=true` 只保留有免费全文的。 |
| `fetch_by_pmid` | 按 PMID 拉取（逗号 / 分号分隔，或列表）。 |
| `get_summaries` | 按 PMID 取题录摘要（标题、期刊、日期、前三位作者、DOI），不落盘。 |
| `find_related` | 用 ELink 找相关文献。`link_type`：`neighbor`（相似，默认）、`citedin`（被引）、`refs`（参考文献）。`max_related` 默认 20。 |
| `fetch_related_details` | `find_related` 的完整版：找相关文献并直接拉全文记录存 JSON。 |
| `check_spelling` | 检索词的拼写建议（ESpell）。 |
| `list_search_fields` | 列出 PubMed 可检索字段（EInfo），写高级检索式时参考。 |
| `match_citations` | 按引文字符串反查 PMID（ECitMatch）。每条格式 `期刊\|年\|卷\|起始页\|作者\|自定义key\|`，返回 `{key: pmid}`，查不到为 null。 |
| `list_result_files` | 列出 `results/` 里的 JSON。 |
| `analyze_research_keywords` | 关键词频次和按月趋势。`top_n` 默认 20。 |
| `analyze_publication_count` | 按时间段统计发文量。`months_per_period` 默认 3。 |
| `generate_comprehensive_analysis` | 上面两项合在一起。 |
| `stats_overview` | 篇数、日期跨度、主要期刊和关键词。 |
| `mesh_category_stats` | 按关键词前缀粗分到疾病 / 药物 / 术式等类别，不是完整 MeSH 树。`major_only=true` 只统计标为主要主题的 MeSH 词。 |
| `deduplicate_articles` | 对已有 JSON 按 PMID > DOI > 标题去重，另存一份。 |
| `export_articles` | 从 JSON 导出 `bibtex` 或 `csv`。 |

`output_filename` 只当文件名前缀，实际文件名会再拼上时间戳。

## License

[MIT](LICENSE)
