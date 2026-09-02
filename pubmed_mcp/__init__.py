"""pubmed_mcp: PubMed search and analysis as an MCP server."""

from pubmed_mcp.models import Article
from pubmed_mcp.searcher import PubMedSearchError, PubMedSearcher
from pubmed_mcp.analysis import (
    comprehensive,
    deduplicate_articles,
    keyword_analysis,
    mesh_category_stats,
    publication_counts,
    stats_overview,
)

__version__ = "0.1.0"

__all__ = [
    "Article",
    "PubMedSearchError",
    "PubMedSearcher",
    "comprehensive",
    "deduplicate_articles",
    "keyword_analysis",
    "mesh_category_stats",
    "publication_counts",
    "stats_overview",
]
