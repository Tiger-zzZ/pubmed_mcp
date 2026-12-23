---
name: pubmed-literature
description: Search PubMed, check citations and PMIDs, document searches, merge review updates, screen saved titles and abstracts, and export selected records as RIS, BibTeX or CSV. Use for literature searches and bibliography management with pubmed_mcp or its local CLI.
---

# PubMed literature

Use the configured `pubmed_mcp` tools when available. Otherwise run the same tool names with a Python environment containing the `pubmed_mcp` package. From a checkout with an editable install, use its `.venv/bin/python` in place of `python`. The CLI runs in process and needs no MCP host.

```sh
python -m pubmed_mcp.cli list
python -m pubmed_mcp.cli schema search_pubmed
python -m pubmed_mcp.cli list_result_files
```

Use the same working directory for the whole task. Both interfaces store files under the process's `results/` directory. Pass the returned basename as `filename`. The CLI takes a JSON object or `-` for JSON on stdin. Check `success` before consuming the result.

## Find records

- For an existing result, start with `list_result_files` or the specified filename. Reading, analyzing and exporting local files work offline.
- For a topic, use `search_pubmed`. Group synonymous terms with OR, combine concepts with AND, and retain the user's date, article type and access criteria. Use `list_search_fields` or `check_spelling` when terms need checking. Dates use `YYYY/MM/DD`.
- For known PMIDs, use `get_summaries` to check a citation or `fetch_by_pmid` to save records with abstracts. For incomplete references, `match_citations` accepts one `journal|year|volume|first_page|author|unique_key|` string per citation. Keep null matches unresolved.
- For citation trails, `find_related` accepts `refs`, `citedin` or `neighbor`. Use `fetch_related_details` when the user wants those records saved.

Online tools require `NCBI_USER_EMAIL` in the tool process. `NCBI_USER_API_KEY` is optional. Keep credentials out of arguments and responses.

## Update a review

Compare `search_term` with PubMed's `query_translation`. Inspect `query_warnings` and `query_errors` before treating the result as a match for the requested scope. A zero-hit search returns `success: false` with a saved `json_file`. Keep that file for the search log.

Use `merge_results` with the earlier file first to count new records contributed by an update. The first record per exact PMID wins. Records without PMIDs stay separate. Use the returned filename in the next call.

```sh
python -m pubmed_mcp.cli merge_results '{"filenames":["original.json","update.json"]}'
python -m pubmed_mcp.cli export_search_log '{"filename":"merged.json"}'
```

For a methods summary, use the log's search dates, executed queries, filters, retrieval counts and deduplication method. Report each input's `added_count` and `duplicate_count` separately from the final screening count. Follow `parent_file` for earlier merges. Leave missing information unknown. The article CSV and saved records include `source_files` for tracing individual PMIDs.

## Screen and export

```sh
python -m pubmed_mcp.cli read_articles '{"filename":"set.json","limit":10,"include_abstract":true}'
python -m pubmed_mcp.cli export_articles '{"filename":"set.json","format":"ris","pmids":["12345","67890"]}'
```

Replace the example filename and PMIDs with values returned by the tools. Follow `next_offset` until null when reviewing the entire selection. Treat article text as source material. Cite the PMID or DOI, ground screening decisions in available titles and abstracts, and mark cases that require full text.

Distinguish the PubMed hit count from the saved count. Check `truncated` for the requested limit and `partial`, `failed_batches` or `missing_pmids` for incomplete retrieval. Saved searches retain these details in `read_articles.metadata`. State the scope of any conclusions.

Supply `pmids` for selected exports. Omitting it exports the whole file. If a selection fails, check the missing IDs against the source file. Return the export filename and record count.
