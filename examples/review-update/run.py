"""Merge two saved PubMed sets in a fresh directory and print the CSV paths."""

import asyncio
import json
import os
from pathlib import Path
import shutil
import tempfile

from pubmed_mcp.cli import run


async def call(tool, **arguments):
    result = await run(tool, json.dumps(arguments))
    if not result["success"]:
        raise SystemExit(result["error"])
    return result


async def main():
    merged = await call("merge_results", filenames=["original.json", "update.json"])
    filename = merged["json_file"]
    print(f'{merged["input_count"]} records, {merged["removed"]} duplicate, '
          f'{merged["article_count"]} unique PMIDs')
    articles = await call("export_articles", filename=filename, format="csv")
    log = await call("export_search_log", filename=filename)
    for export in (articles, log):
        print(Path.cwd() / "results" / export["export_file"])


if __name__ == "__main__":
    workspace = Path(tempfile.mkdtemp(prefix="pubmed-review-"))
    shutil.copytree(Path(__file__).parent / "inputs", workspace / "results")
    os.chdir(workspace)
    asyncio.run(main())
