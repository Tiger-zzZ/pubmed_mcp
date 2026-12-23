# PubMed MCP

Search PubMed, screen titles and abstracts, and export a bibliography from an MCP client or the command line. Both interfaces use the same tools and save records as JSON in `results/` under the process's working directory.

**[Try a review update offline](examples/review-update/)** · [Article CSV](examples/review-update/articles.csv) · [Search log](examples/review-update/search-log.csv) · [Agent skill](skills/pubmed-literature/SKILL.md)

Two sets of three PRISMA citations share one PMID. The example keeps five records for screening and shows which two came only from the update.

## Setup

Use Python 3.10 or later. From the repository root, create a virtual environment and install the package.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -e .
python -m pubmed_mcp.cli list
```

Run the example without an NCBI account or an MCP host. The command prints the paths to both CSV files in a fresh temporary directory.

```sh
python examples/review-update/run.py
```

For online searches, set `NCBI_USER_EMAIL` to your contact address in the environment that runs the tool. You can also set `NCBI_USER_API_KEY` for a higher request rate. See the [NCBI usage guidelines](https://www.ncbi.nlm.nih.gov/books/NBK25497/). Reading, analyzing and exporting saved files work offline.

## Search and screen

```sh
python -m pubmed_mcp.cli search_pubmed '{"advanced_search":"bibliometrics[Title/Abstract] AND open access[Title/Abstract]","max_results":25}'
python -m pubmed_mcp.cli list_result_files
```

Use the returned `json_file` in place of `set.json` below. File arguments are basenames within `results/`.

```sh
python -m pubmed_mcp.cli read_articles '{"filename":"set.json","limit":5,"include_abstract":true}'
python -m pubmed_mcp.cli stats_overview '{"filename":"set.json"}'
python -m pubmed_mcp.cli export_articles '{"filename":"set.json","format":"bibtex"}'
```

- Search dates use `YYYY/MM/DD`. Either bound is optional. Other filters include `publication_type` and `free_fulltext_only`. The latter filters by access. Saved records contain metadata and available abstracts.
- `max_results` defaults to 1,000 and accepts 1–10,000. Compare `total_count` (PubMed hits), `fetched_count` and `article_count` (saved after optional deduplication). `truncated` means the limit excluded hits. `partial` means fewer records came back than requested. The saved metadata includes the search term and any failed batch offsets.
- `read_articles` returns up to 50 records per call. Pass `next_offset` as the next zero-based `offset` until it is null. The page's `total_count` covers the local selection. Search counts are in `metadata`.
- For a shortlist, pass `pmids` to `read_articles` or `export_articles`, for example `["12345","67890"]`. The tools preserve request order and report missing IDs. Omit `pmids` for the whole file. Exports support `ris`, `bibtex` and `csv` and leave earlier files intact.

Run `python -m pubmed_mcp.cli schema TOOL` for a tool's inputs. Use `-` in place of the JSON argument to read from stdin. The CLI writes JSON to stdout and exits with a nonzero status on failure.

## Update a literature review

After running a search, compare the submitted `search_term` with PubMed's `query_translation`. Check `query_errors` and `query_warnings` for ignored terms or invalid fields. The saved run also records the original query, filters and UTC search time. A zero-hit search still returns a `json_file` for reporting, along with `success: false` and a nonzero CLI status.

To combine an earlier search and an update, put the earlier file first. Replace the example names with your own and use the returned `json_file` for the next two calls.

```sh
python -m pubmed_mcp.cli merge_results '{"filenames":["original.json","update.json"]}'
python -m pubmed_mcp.cli export_search_log '{"filename":"merged.json"}'
python -m pubmed_mcp.cli export_articles '{"filename":"merged.json","format":"csv"}'
```

The merge keeps the first record per exact PMID and retains every record without a PMID. Each input reports how many records it added and how many overlapped. The article CSV and `read_articles` show each record's `source_files`.

The search log CSV contains one row for the output and one for each input, linked by `parent_file`. It preserves earlier runs across successive merges. Use the per-search counts for retrieval and the final output count for screening. Unavailable details stay blank. The log covers search strategies, dates, limits, counts and deduplication from [PRISMA-S](https://pmc.ncbi.nlm.nih.gov/articles/PMC7839230/) and omits abstracts. See [PubMed Search Details](https://pubmed.ncbi.nlm.nih.gov/help/) for how PubMed translates queries.

## MCP client

Start the stdio server with `pubmed_mcp` or `python -m pubmed_mcp.server`. A client that uses `mcpServers` can launch it with the following configuration. Replace the executable path and example address. Set the client's working directory to the folder where you want to keep `results/`.

```json
{
  "mcpServers": {
    "pubmed_mcp": {
      "command": "/path/to/pubmed_mcp/.venv/bin/python",
      "args": ["-m", "pubmed_mcp.server"],
      "env": {"NCBI_USER_EMAIL": "you@example.com"}
    }
  }
}
```

The `pubmed://results/index` resource links to the first page of each saved file. The server also exposes two JSON resource templates.

| URI | Contents |
| --- | --- |
| `pubmed://results/{filename}/pages/{offset}` | Search metadata and ten citations starting at the given offset |
| `pubmed://results/{filename}/articles/{pmid}` | One saved record with its abstract |

Use the `plan_search(topic)` prompt to draft a query and `screen_results(filename, criteria)` to review a saved set.

## Agent skill

[PubMed Literature](skills/pubmed-literature/SKILL.md) works with the connected MCP tools or the local CLI. Copy the `skills/pubmed-literature` directory into your agent's skills directory, such as `~/.codex/skills/` for Codex. For CLI access, use the Python environment from setup. The skill directory can live outside the checkout.

## Tools

| Task | Tools |
| --- | --- |
| Search and retrieve | `search_pubmed`, `fetch_by_pmid`, `get_summaries` |
| Check query terms | `check_spelling`, `list_search_fields` |
| Match references | `match_citations` accepts `journal\|year\|volume\|first_page\|author\|unique_key\|` strings and maps each key to a PMID or null |
| Follow citation links | `find_related` returns IDs and `fetch_related_details` saves records. Use `neighbor`, `refs` or `citedin` for `link_type` |
| Manage saved sets | `list_result_files`, `read_articles`, `deduplicate_articles`, `export_articles` |
| Update a review | `merge_results`, `export_search_log` |
| Analyze a set | `stats_overview`, `analyze_research_keywords`, `analyze_publication_count`, `generate_comprehensive_analysis` |
| Group keywords | `mesh_category_stats` uses coarse prefix categories. Set `major_only` to count only major MeSH topics |

## Development

```sh
python -m pip install -e '.[dev]'
python -m pytest -q
```

The tests use local XML fixtures and an in-memory MCP client session.

[MIT license](LICENSE)
