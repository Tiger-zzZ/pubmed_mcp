"""MCP server: thin wrappers over searcher, analysis, and storage."""

from __future__ import annotations

import logging
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from pubmed_mcp.analysis import (
    comprehensive,
    deduplicate_articles as _deduplicate_articles,
    keyword_analysis,
    mesh_category_stats as _mesh_category_stats,
    publication_counts,
    stats_overview as compute_stats_overview,
)
from pubmed_mcp.searcher import PubMedSearchError, PubMedSearcher
from pubmed_mcp.storage import (
    export_bibtex,
    export_csv,
    list_json_files,
    load_json,
    results_dir,
    save_json,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("pubmed-mcp")

DATE_PATTERN = re.compile(r"^\d{4}/\d{2}/\d{2}$")

mcp = FastMCP(
    "pubmed_mcp",
    instructions="MCP server for searching and analyzing PubMed literature",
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


def _json_path(filename: str) -> Path:
    path = _results_dir() / filename
    if path.suffix != ".json":
        raise ValueError("A .json results file is required")
    if not path.exists():
        raise FileNotFoundError(f"File not found: {filename}")
    return path


def _output_json_name(output_filename: str | None) -> str:
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    if output_filename:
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
        searcher = _searcher()
        articles, details = searcher.search_with_details(
            query=advanced_search,
            start_date=start_date,
            end_date=end_date,
            max_results=max_results,
            publication_type=publication_type,
            free_fulltext_only=free_fulltext_only,
        )
        if not articles:
            return {"success": False, "error": "No results found for the given criteria."}

        if deduplicate:
            articles = _deduplicate_articles(articles)

        json_name = _output_json_name(output_filename)
        save_json(articles, _results_dir() / json_name, metadata=details)
        return {
            "success": True,
            **details,
            "message": f"Saved {len(articles)} articles.",
            "json_file": json_name,
            "article_count": len(articles),
        }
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
        searcher = _searcher()
        articles = searcher.fetch_by_pmids(ids)
        if not articles:
            return {"success": False, "error": "No articles found for the given PMIDs."}

        json_name = _output_json_name(output_filename)
        coverage = _coverage(ids, {article.pmid for article in articles})
        save_json(articles, _results_dir() / json_name, metadata=coverage)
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


@mcp.tool()
def export_articles(filename: str, format: str) -> dict[str, Any]:
    """Export a JSON results file to BibTeX or CSV."""
    try:
        export_format = format.strip().lower()
        if export_format not in {"bibtex", "csv"}:
            raise ValueError("format must be 'bibtex' or 'csv'")
        articles = load_json(_json_path(filename))
        if not articles:
            return {"success": False, "error": "No articles found in the file."}

        stem = Path(filename).stem
        if export_format == "bibtex":
            out_name = f"{stem}.bib"
            export_bibtex(articles, _results_dir() / out_name)
        else:
            out_name = f"{stem}.csv"
            export_csv(articles, _results_dir() / out_name)
        return {
            "success": True,
            "format": export_format,
            "source_file": filename,
            "export_file": out_name,
            "article_count": len(articles),
        }
    except Exception as exc:
        logger.error("export_articles failed: %s", exc, exc_info=True)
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
        searcher = _searcher()
        related = searcher.find_related(ids, link_type=link_type, max_related=max_related)
        related_pmids = related["related_pmids"]
        if not related_pmids:
            return {"success": False, "error": "No related articles found."}
        articles = searcher.fetch_by_pmids(related_pmids)
        if not articles:
            return {"success": False, "error": "No articles found for the related PMIDs."}

        json_name = _output_json_name(output_filename or "related")
        coverage = _coverage(related_pmids, {article.pmid for article in articles})
        save_json(articles, _results_dir() / json_name, metadata=coverage)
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
        articles = load_json(_json_path(filename))
        if not articles:
            return {"success": False, "error": "No articles found in the file."}
        deduped = _deduplicate_articles(articles)
        json_name = _output_json_name(f"{Path(filename).stem}_dedup")
        save_json(deduped, _results_dir() / json_name)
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


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
