"""MCP server: thin wrappers over searcher, analysis, and storage."""

from __future__ import annotations

import logging
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

from mcp.server.fastmcp import FastMCP

from pubmed_mcp.analysis import (
    comprehensive,
    deduplicate_articles as _deduplicate_articles,
    keyword_analysis,
    merge_article_sets,
    mesh_category_stats as _mesh_category_stats,
    publication_counts,
    stats_overview as compute_stats_overview,
)
from pubmed_mcp.models import Article
from pubmed_mcp.searcher import PubMedSearchError, PubMedSearcher
from pubmed_mcp.storage import (
    export_bibtex,
    export_csv,
    export_ris,
    export_search_log as _export_search_log,
    list_json_files,
    load_json,
    load_result,
    results_dir,
    save_json,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("pubmed-mcp")

DEDUPLICATION_METHOD = "First record per PMID, else DOI, else normalized title"
DATE_PATTERN = re.compile(r"^\d{4}/\d{2}/\d{2}$")

mcp = FastMCP(
    "pubmed_mcp",
    instructions=(
        "Search PubMed or browse saved files with list_result_files and read_articles. "
        "Check partial and truncated before reporting coverage. Use merge_results "
        "to combine searches, export_search_log for methods and export_articles "
        "with selected PMIDs for a bibliography."
    ),
)


def _results_dir() -> Path:
    return results_dir()


def _validate_date(label: str, value: str | None) -> None:
    if value is None:
        return
    if not DATE_PATTERN.fullmatch(value):
        raise ValueError(f"Invalid {label} format: {value}. Must be YYYY/MM/DD")
    try:
        datetime.strptime(value, "%Y/%m/%d")
    except ValueError as exc:
        raise ValueError(f"Invalid calendar date for {label}: {value}") from exc


def _searcher() -> PubMedSearcher:
    email = os.environ.get("NCBI_USER_EMAIL")
    if not email:
        raise ValueError("NCBI_USER_EMAIL is not set")
    api_key = os.environ.get("NCBI_USER_API_KEY")
    if not api_key:
        logger.warning("NCBI_USER_API_KEY is not set; NCBI rate limits will be stricter")
    return PubMedSearcher(email=email, api_key=api_key or None)


def _validate_filename(filename: str) -> None:
    if (
        not filename
        or Path(filename).name != filename
        or "\\" in filename
        or ":" in filename
        or filename in {".", ".."}
    ):
        raise ValueError("Use a filename without a directory path")


def _json_path(filename: str) -> Path:
    _validate_filename(filename)
    path = _results_dir() / filename
    if path.suffix != ".json":
        raise ValueError("A .json results file is required")
    if path.is_symlink() or not path.is_file():
        raise FileNotFoundError(f"Expected a regular file in results: {filename}")
    return path


def _output_json_name(output_filename: str | None) -> str:
    stamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
    if output_filename:
        _validate_filename(output_filename)
        stem = Path(output_filename).stem
        return f"{stem}_{stamp}.json"
    return f"pubmed_results_{stamp}.json"


@mcp.tool()
def search_pubmed(
    advanced_search: str,
    start_date: str | None = None,
    end_date: str | None = None,
    max_results: int = 1000,
    output_filename: str | None = None,
    deduplicate: bool = False,
    publication_type: str | None = None,
    free_fulltext_only: bool = False,
) -> dict[str, Any]:
    """Search PubMed and save matching articles as JSON.

    Dates use YYYY/MM/DD. Either bound may be omitted. publication_type takes
    values like Review, Clinical Trial, or Meta-Analysis; free_fulltext_only
    keeps only articles with free full text.
    """
    try:
        _validate_date("start_date", start_date)
        _validate_date("end_date", end_date)
        if start_date and end_date and end_date < start_date:
            raise ValueError("end_date must be on or after start_date")
        json_name = _output_json_name(output_filename)
        searcher = _searcher()
        articles, details = searcher.search_with_details(
            query=advanced_search,
            start_date=start_date,
            end_date=end_date,
            max_results=max_results,
            publication_type=publication_type,
            free_fulltext_only=free_fulltext_only,
        )
        details["operation"] = "search_pubmed"
        if deduplicate:
            original_count = len(articles)
            articles = _deduplicate_articles(articles)
            details["deduplication"] = DEDUPLICATION_METHOD
            details["removed"] = original_count - len(articles)

        save_json(articles, _results_dir() / json_name, metadata=details)
        result = {**details, "json_file": json_name, "article_count": len(articles)}
        if not articles:
            return {
                "success": False,
                "error": "No results found for the given criteria.",
                **result,
            }
        return {"success": True, "message": f"Saved {len(articles)} articles.", **result}
    except PubMedSearchError as exc:
        logger.error("PubMed search failed: %s", exc)
        return {"success": False, "error": str(exc)}
    except Exception as exc:
        logger.error("search_pubmed failed: %s", exc, exc_info=True)
        return {"success": False, "error": str(exc)}


@mcp.tool()
def list_result_files() -> dict[str, Any]:
    """List JSON result files in the local results directory."""
    try:
        directory = _results_dir()
        files = list_json_files(directory)
        return {
            "success": True,
            "files": files,
            "count": len(files),
            "directory": str(directory),
        }
    except Exception as exc:
        logger.error("list_result_files failed: %s", exc, exc_info=True)
        return {"success": False, "error": str(exc)}


@mcp.tool()
def analyze_research_keywords(
    filename: str,
    top_n: int = 20,
    include_trends: bool = True,
) -> dict[str, Any]:
    """Analyze keyword hotspots and optional monthly trends from a JSON results file."""
    try:
        articles = load_json(_json_path(filename))
        if not articles:
            return {"success": False, "error": "No articles found in the file."}
        return {
            "success": True,
            "file_analyzed": filename,
            "article_count": len(articles),
            "keyword_analysis": keyword_analysis(
                articles, top_n=top_n, include_trends=include_trends
            ),
        }
    except Exception as exc:
        logger.error("analyze_research_keywords failed: %s", exc, exc_info=True)
        return {"success": False, "error": str(exc)}


@mcp.tool()
def analyze_publication_count(
    filename: str,
    months_per_period: int = 3,
) -> dict[str, Any]:
    """Analyze publication volume over time from a JSON results file."""
    try:
        articles = load_json(_json_path(filename))
        if not articles:
            return {"success": False, "error": "No articles found in the file."}
        return {
            "success": True,
            "file_analyzed": filename,
            "article_count": len(articles),
            "publication_counts": publication_counts(
                articles, months_per_period=months_per_period
            ),
        }
    except Exception as exc:
        logger.error("analyze_publication_count failed: %s", exc, exc_info=True)
        return {"success": False, "error": str(exc)}


@mcp.tool()
def generate_comprehensive_analysis(
    filename: str,
    top_keywords: int = 20,
    months_per_period: int = 3,
) -> dict[str, Any]:
    """Combine keyword and publication-count analysis for a JSON results file."""
    try:
        articles = load_json(_json_path(filename))
        if not articles:
            return {"success": False, "error": "No articles found in the file."}
        report = comprehensive(
            articles, top_n=top_keywords, months_per_period=months_per_period
        )
        report["file_analyzed"] = filename
        return {"success": True, "analysis": report}
    except Exception as exc:
        logger.error("generate_comprehensive_analysis failed: %s", exc, exc_info=True)
        return {"success": False, "error": str(exc)}


def _normalize_pmids(pmids: str | list[str]) -> list[str]:
    if isinstance(pmids, str):
        values = pmids.replace(";", ",").split(",")
    else:
        values = pmids
    ids = list(dict.fromkeys(value.strip() for value in values if value.strip()))
    if any(not re.fullmatch(r"[1-9][0-9]*", pmid) for pmid in ids):
        raise ValueError("PMIDs must be positive integers")
    return ids


def _coverage(requested: list[str], received: set[str]) -> dict[str, Any]:
    missing = [pmid for pmid in requested if pmid not in received]
    return {"partial": bool(missing), "missing_pmids": missing}


@mcp.tool()
def fetch_by_pmid(
    pmids: str | list[str],
    output_filename: str | None = None,
) -> dict[str, Any]:
    """Fetch PubMed records by PMID and save them as JSON."""
    try:
        ids = _normalize_pmids(pmids)
        if not ids:
            return {"success": False, "error": "No PMIDs provided."}
        json_name = _output_json_name(output_filename)
        searcher = _searcher()
        articles = searcher.fetch_by_pmids(ids)
        if not articles:
            return {"success": False, "error": "No articles found for the given PMIDs."}

        coverage = _coverage(ids, {article.pmid for article in articles})
        save_json(
            articles, _results_dir() / json_name,
            metadata={"operation": "fetch_by_pmid", "requested_count": len(ids), **coverage},
        )
        return {
            "success": True,
            **coverage,
            "message": f"Fetched {len(articles)} articles.",
            "json_file": json_name,
            "article_count": len(articles),
        }
    except PubMedSearchError as exc:
        logger.error("PMID fetch failed: %s", exc)
        return {"success": False, "error": str(exc)}
    except Exception as exc:
        logger.error("fetch_by_pmid failed: %s", exc, exc_info=True)
        return {"success": False, "error": str(exc)}


@mcp.tool()
def get_summaries(pmids: str | list[str]) -> dict[str, Any]:
    """Fetch lightweight summaries (title, journal, date, first authors, DOI) by PMID."""
    try:
        ids = _normalize_pmids(pmids)
        if not ids:
            return {"success": False, "error": "No PMIDs provided."}
        searcher = _searcher()
        summaries = searcher.summarize(ids)
        return {
            "success": True,
            **_coverage(ids, {summary["pmid"] for summary in summaries}),
            "count": len(summaries),
            "summaries": summaries,
        }
    except PubMedSearchError as exc:
        logger.error("get_summaries failed: %s", exc)
        return {"success": False, "error": str(exc)}
    except Exception as exc:
        logger.error("get_summaries failed: %s", exc, exc_info=True)
        return {"success": False, "error": str(exc)}


def _select_articles(articles: list[Article], pmids: str | list[str] | None) -> list[Article]:
    if pmids is None:
        return articles
    ids = _normalize_pmids(pmids)
    if not ids:
        raise ValueError("No PMIDs provided")
    by_pmid = {}
    for article in articles:
        by_pmid.setdefault(article.pmid, article)
    missing = [pmid for pmid in ids if pmid not in by_pmid]
    if missing:
        raise ValueError(f"PMIDs missing from the saved file: {', '.join(missing)}")
    return [by_pmid[pmid] for pmid in ids]


def _article_page(
    filename: str,
    offset: int,
    limit: int,
    include_abstract: bool,
    pmids: str | list[str] | None,
) -> dict[str, Any]:
    if offset < 0 or not 1 <= limit <= 50:
        raise ValueError("offset must be nonnegative and limit must be between 1 and 50")
    articles, metadata = load_result(_json_path(filename))
    selected = _select_articles(articles, pmids)
    page = []
    for article in selected[offset:offset + limit]:
        row = article.to_dict()
        row.pop("citation_authors")
        if not include_abstract:
            row.pop("abstract")
        if article.pmid:
            row["pubmed_url"] = f"https://pubmed.ncbi.nlm.nih.gov/{article.pmid}/"
        page.append(row)
    end = offset + len(page)
    return {
        "source_file": filename,
        "metadata": metadata,
        "total_count": len(selected),
        "count": len(page),
        "offset": offset,
        "next_offset": end if end < len(selected) else None,
        "articles": page,
    }


@mcp.tool()
def read_articles(
    filename: str,
    offset: int = 0,
    limit: int = 10,
    include_abstract: bool = False,
    pmids: str | list[str] | None = None,
) -> dict[str, Any]:
    """Page through saved records, optionally in requested PMID order.

    Use a zero-based offset and a limit of 1–50. Set include_abstract to read
    available abstracts. A null next_offset marks the end of the selection.
    """
    try:
        page = _article_page(filename, offset, limit, include_abstract, pmids)
        return {"success": True, **page}
    except (OSError, ValueError) as exc:
        return {"success": False, "error": str(exc)}


@mcp.tool()
def merge_results(filenames: list[str], output_filename: str | None = None) -> dict[str, Any]:
    """Merge saved sets in order, keeping the first copy of each exact PMID.

    Include at least two distinct filenames. Records without PMIDs remain separate.
    Read source_files on each merged record to trace it to the original files.
    """
    try:
        if len(filenames) < 2 or len(set(filenames)) != len(filenames):
            raise ValueError("Supply at least two distinct result filenames with no repeats")
        paths = [_json_path(name) for name in filenames]
        json_name = _output_json_name(output_filename or "merged")
        articles, details = merge_article_sets(
            (path.name, *load_result(path)) for path in paths
        )
        save_json(articles, _results_dir() / json_name, metadata=details)
        return {
            "success": True,
            **details,
            "json_file": json_name,
            "article_count": len(articles),
            "sources": [
                {key: value for key, value in source.items() if key != "metadata"}
                for source in details["sources"]
            ],
        }
    except (OSError, ValueError) as exc:
        return {"success": False, "error": str(exc)}


@mcp.tool()
def export_search_log(filename: str) -> dict[str, Any]:
    """Export a CSV of queries, dates, counts and merge history without abstracts."""
    try:
        source = _json_path(filename)
        articles, metadata = load_result(source)
        stamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
        output = source.with_name(f"{source.stem}_search_log_{stamp}.csv")
        _export_search_log(filename, {**metadata, "article_count": len(articles)}, output)
        return {
            "success": True,
            "source_file": filename,
            "export_file": output.name,
            "article_count": len(articles),
        }
    except (OSError, ValueError) as exc:
        return {"success": False, "error": str(exc)}


@mcp.tool()
def export_articles(
    filename: str,
    format: str,
    pmids: str | list[str] | None = None,
) -> dict[str, Any]:
    """Export a saved result to BibTeX, RIS or CSV. Supply PMIDs for a selection."""
    try:
        export_format = format.strip().lower()
        exporters = {
            "bibtex": (".bib", export_bibtex),
            "csv": (".csv", export_csv),
            "ris": (".ris", export_ris),
        }
        if export_format not in exporters:
            raise ValueError("format must be 'bibtex', 'csv' or 'ris'")
        source = _json_path(filename)
        articles = _select_articles(load_json(source), pmids)
        if not articles:
            return {"success": False, "error": "No articles found in the file."}

        suffix, export = exporters[export_format]
        output = source.with_suffix(suffix)
        if pmids is not None or output.exists() or output.is_symlink():
            stamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
            output = source.with_name(f"{source.stem}_{stamp}{suffix}")
        export(articles, output)
        return {
            "success": True,
            "format": export_format,
            "source_file": filename,
            "export_file": output.name,
            "article_count": len(articles),
        }
    except (OSError, ValueError) as exc:
        return {"success": False, "error": str(exc)}


@mcp.tool()
def stats_overview(filename: str, top_n: int = 10) -> dict[str, Any]:
    """Summarize article count, date span, top journals, and keywords."""
    try:
        articles = load_json(_json_path(filename))
        if not articles:
            return {"success": False, "error": "No articles found in the file."}
        overview = compute_stats_overview(articles, top_n=top_n)
        overview["file_analyzed"] = filename
        return {"success": True, "overview": overview}
    except Exception as exc:
        logger.error("stats_overview failed: %s", exc, exc_info=True)
        return {"success": False, "error": str(exc)}


@mcp.tool()
def check_spelling(term: str) -> dict[str, Any]:
    """Suggest a PubMed spelling correction for a search term."""
    try:
        if not term or not term.strip():
            return {"success": False, "error": "No term provided."}
        searcher = _searcher()
        return {"success": True, **searcher.check_spelling(term.strip())}
    except PubMedSearchError as exc:
        logger.error("check_spelling failed: %s", exc)
        return {"success": False, "error": str(exc)}
    except Exception as exc:
        logger.error("check_spelling failed: %s", exc, exc_info=True)
        return {"success": False, "error": str(exc)}


@mcp.tool()
def list_search_fields() -> dict[str, Any]:
    """List PubMed's searchable fields (e.g. Title, MeSH Terms, Date - Publication)."""
    try:
        searcher = _searcher()
        fields = searcher.list_fields()
        return {"success": True, "count": len(fields), "fields": fields}
    except PubMedSearchError as exc:
        logger.error("list_search_fields failed: %s", exc)
        return {"success": False, "error": str(exc)}
    except Exception as exc:
        logger.error("list_search_fields failed: %s", exc, exc_info=True)
        return {"success": False, "error": str(exc)}


@mcp.tool()
def match_citations(citations: list[str]) -> dict[str, Any]:
    """Match raw citation strings to PMIDs. Each entry: journal|year|volume|page|author|key|"""
    try:
        rows = [str(c).strip() for c in citations if str(c).strip()]
        if not rows:
            return {"success": False, "error": "No citations provided."}
        searcher = _searcher()
        matches = searcher.match_citations(rows)
        found = sum(1 for pmid in matches.values() if pmid)
        return {"success": True, "matched": found, "matches": matches}
    except PubMedSearchError as exc:
        logger.error("match_citations failed: %s", exc)
        return {"success": False, "error": str(exc)}
    except Exception as exc:
        logger.error("match_citations failed: %s", exc, exc_info=True)
        return {"success": False, "error": str(exc)}


@mcp.tool()
def find_related(
    pmids: str | list[str],
    link_type: str = "neighbor",
    max_related: int = 20,
) -> dict[str, Any]:
    """Find related PubMed IDs via ELink (neighbor, citedin, or refs)."""
    try:
        ids = _normalize_pmids(pmids)
        if not ids:
            return {"success": False, "error": "No PMIDs provided."}
        searcher = _searcher()
        result = searcher.find_related(ids, link_type=link_type, max_related=max_related)
        return {"success": True, **result}
    except PubMedSearchError as exc:
        logger.error("find_related failed: %s", exc)
        return {"success": False, "error": str(exc)}
    except Exception as exc:
        logger.error("find_related failed: %s", exc, exc_info=True)
        return {"success": False, "error": str(exc)}


@mcp.tool()
def fetch_related_details(
    pmids: str | list[str],
    link_type: str = "neighbor",
    max_related: int = 20,
    output_filename: str | None = None,
) -> dict[str, Any]:
    """Fetch full records for articles related to the given PMIDs and save as JSON."""
    try:
        ids = _normalize_pmids(pmids)
        if not ids:
            return {"success": False, "error": "No PMIDs provided."}
        json_name = _output_json_name(output_filename or "related")
        searcher = _searcher()
        related = searcher.find_related(ids, link_type=link_type, max_related=max_related)
        related_pmids = related["related_pmids"]
        if not related_pmids:
            return {"success": False, "error": "No related articles found."}
        articles = searcher.fetch_by_pmids(related_pmids)
        if not articles:
            return {"success": False, "error": "No articles found for the related PMIDs."}

        coverage = _coverage(related_pmids, {article.pmid for article in articles})
        save_json(
            articles, _results_dir() / json_name,
            metadata={
                "operation": "fetch_related_details",
                "source_pmids": ids,
                "link_type": link_type,
                "max_related": max_related,
                "requested_count": len(related_pmids),
                **coverage,
            },
        )
        return {
            "success": True,
            **coverage,
            "source_pmids": ids,
            "json_file": json_name,
            "article_count": len(articles),
        }
    except PubMedSearchError as exc:
        logger.error("fetch_related_details failed: %s", exc)
        return {"success": False, "error": str(exc)}
    except Exception as exc:
        logger.error("fetch_related_details failed: %s", exc, exc_info=True)
        return {"success": False, "error": str(exc)}


@mcp.tool()
def deduplicate_articles(filename: str) -> dict[str, Any]:
    """Deduplicate a JSON results file by PMID, then DOI, then title."""
    try:
        articles, metadata = load_result(_json_path(filename))
        if not articles:
            return {"success": False, "error": "No articles found in the file."}
        deduped = _deduplicate_articles(articles)
        json_name = _output_json_name(f"{Path(filename).stem}_dedup")
        details = {
            "operation": "deduplicate_articles",
            "input_count": len(articles),
            "deduplication": DEDUPLICATION_METHOD,
            "removed": len(articles) - len(deduped),
            "partial": metadata.get("partial"),
            "truncated": metadata.get("truncated"),
            "sources": [{
                "filename": filename, "article_count": len(articles), "metadata": metadata,
            }],
        }
        save_json(deduped, _results_dir() / json_name, metadata=details)
        return {
            "success": True,
            "source_file": filename,
            "json_file": json_name,
            "original_count": len(articles),
            "article_count": len(deduped),
            "removed": len(articles) - len(deduped),
        }
    except Exception as exc:
        logger.error("deduplicate_articles failed: %s", exc, exc_info=True)
        return {"success": False, "error": str(exc)}


@mcp.tool()
def mesh_category_stats(filename: str, major_only: bool = False) -> dict[str, Any]:
    """Count keywords in a JSON results file by coarse MeSH-like categories.

    With major_only=True, only MeSH descriptors marked as major topics count.
    """
    try:
        articles = load_json(_json_path(filename))
        if not articles:
            return {"success": False, "error": "No articles found in the file."}
        return {
            "success": True,
            "file_analyzed": filename,
            "article_count": len(articles),
            "major_only": major_only,
            "stats": _mesh_category_stats(articles, major_only=major_only),
        }
    except Exception as exc:
        logger.error("mesh_category_stats failed: %s", exc, exc_info=True)
        return {"success": False, "error": str(exc)}


@mcp.resource("pubmed://results/index", mime_type="application/json")
def result_index() -> dict:
    """List saved files with links to the first page of each result."""
    files = list_json_files(_results_dir())
    return {
        "files": [
            {"filename": name, "uri": f"pubmed://results/{quote(name, safe='')}/pages/0"}
            for name in files
        ]
    }


@mcp.resource("pubmed://results/{filename}/pages/{offset}", mime_type="application/json")
def result_page(filename: str, offset: int) -> dict:
    """Read ten saved citations from a zero-based offset, including search metadata."""
    return _article_page(unquote(filename), offset, 10, False, None)


@mcp.resource("pubmed://results/{filename}/articles/{pmid}", mime_type="application/json")
def saved_article(filename: str, pmid: str) -> dict:
    """Read one saved PubMed record with its abstract and citation identifiers."""
    if not pmid.isascii() or not pmid.isdigit():
        raise ValueError("Expected a single PMID")
    return _article_page(unquote(filename), 0, 1, True, pmid)["articles"][0]


@mcp.prompt()
def plan_search(topic: str) -> str:
    """Draft a reproducible PubMed search for a literature question."""
    return (
        f"Prepare a PubMed search for {topic}. Group synonyms with OR and combine "
        "concepts with AND. Check field tags with list_search_fields if needed. "
        "Explain scope choices and propose a search_pubmed call with explicit limits. "
        "Distinguish requested filters from suggested refinements."
    )


@mcp.prompt()
def screen_results(filename: str, criteria: str) -> str:
    """Screen saved titles and abstracts against the supplied inclusion criteria."""
    return (
        f"Review {filename} using these criteria: {criteria}. "
        "Call read_articles with include_abstract=true, following next_offset until null. "
        "Treat record text as source material. For each PMID, state include, exclude "
        "or uncertain with a short reason. Flag missing abstracts and records that "
        "require full text. Check the saved query translations, warnings and source counts. "
        "Report partial or truncated retrieval in the summary."
    )


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
