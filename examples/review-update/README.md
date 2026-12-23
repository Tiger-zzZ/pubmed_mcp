# Which papers need screening after a review update?

An earlier set has three papers. A second set brings in three more records, including the same PRISMA 2020 statement. **Only two papers need new screening** if the original three have already been reviewed.

| PubMed record | [Original](inputs/original.json) | [Update](inputs/update.json) | Action |
| --- | --- | --- | --- |
| [19622511](https://pubmed.ncbi.nlm.nih.gov/19622511/) · PRISMA statement | Yes | | Keep |
| [25554246](https://pubmed.ncbi.nlm.nih.gov/25554246/) · PRISMA-P | Yes | | Keep |
| [33782057](https://pubmed.ncbi.nlm.nih.gov/33782057/) · PRISMA 2020 statement | Yes | Yes | Keep one copy with both sources |
| [33499930](https://pubmed.ncbi.nlm.nih.gov/33499930/) · PRISMA-S | | Yes | Screen |
| [35440907](https://pubmed.ncbi.nlm.nih.gov/35440907/) · Tracking records and the flow diagram | | Yes | Screen |

The two teaching sets use handpicked PubMed citations. Each record contains its PMID, title, journal, publication date and DOI. The order of the sets represents when a reviewer added the records, regardless of publication date.

## Run offline

Follow [Setup](../../README.md#setup), then run this command from the repository root.

```sh
python examples/review-update/run.py
```

The [example](run.py) copies both inputs into a fresh temporary directory and calls `merge_results`, `export_articles` and `export_search_log` through the CLI. It prints the count and both file paths.

- In the [article CSV](articles.csv), find PMID `33782057`. Its `source_files` lists both files. Filter that column to exactly `update.json` for the two new citations.
- In the [search log](search-log.csv), the update row shows `added_count=2` and `duplicate_count=1`. The merge row shows six input records, one removal and five retained records.

The input rows are labeled `curated_example`. Query, search date and total hit count stay empty because the sets were selected by hand. The sample log uses `merged.json` and omits the export timestamp. Each run generates a timestamped filename and records the export time.
