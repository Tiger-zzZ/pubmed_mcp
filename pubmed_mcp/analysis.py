"""Pure analysis functions over Article lists. No file I/O."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import replace
from datetime import date, datetime

from pubmed_mcp.models import Article, parse_date_string


def _normalized_keywords(article: Article) -> list[str]:
    seen: list[str] = []
    for raw in article.keywords:
        keyword = raw.strip().lower()
        if keyword:
            seen.append(keyword)
    return seen


def _article_date(article: Article) -> date | None:
    return parse_date_string(article.publication_date)


def _article_stub(article: Article) -> dict:
    return {
        "title": article.title,
        "authors": article.authors,
        "journal": article.journal,
        "publication_date": article.publication_date,
        "pmid": article.pmid,
        "doi": article.doi,
    }


def keyword_analysis(
    articles: list[Article],
    top_n: int = 20,
    include_trends: bool = True,
) -> dict:
    counts: Counter[str] = Counter()
    for article in articles:
        counts.update(_normalized_keywords(article))

    top_keywords = counts.most_common(top_n)
    top_set = {keyword for keyword, _ in top_keywords}

    keyword_articles: dict[str, list[dict]] = defaultdict(list)
    for article in articles:
        for keyword in set(_normalized_keywords(article)):
            if keyword in top_set:
                keyword_articles[keyword].append(_article_stub(article))

    results: dict = {
        "top_keywords": [
            {"keyword": keyword, "count": count} for keyword, count in top_keywords
        ],
        "keyword_articles": dict(keyword_articles),
    }

    if not include_trends:
        return results

    monthly: dict[str, Counter[str]] = defaultdict(Counter)
    for article in articles:
        parsed = _article_date(article)
        if parsed is None:
            continue
        month_key = parsed.strftime("%Y-%m")
        for keyword in set(_normalized_keywords(article)):
            if keyword in top_set:
                monthly[month_key][keyword] += 1

    months = sorted(monthly)
    results["trends"] = {
        "months": months,
        "keywords": [keyword for keyword, _ in top_keywords],
        "counts": [
            {
                "keyword": keyword,
                "monthly_counts": [monthly[month][keyword] for month in months],
            }
            for keyword, _ in top_keywords
        ],
    }
    return results


def publication_counts(articles: list[Article], months_per_period: int = 3) -> dict:
    if months_per_period < 1:
        raise ValueError("months_per_period must be >= 1")

    period_counts: dict[str, int] = defaultdict(int)
    dated = 0
    for article in articles:
        parsed = _article_date(article)
        if parsed is None:
            continue
        dated += 1
        period = (parsed.month - 1) // months_per_period
        period_key = f"{parsed.year}-P{period + 1}"
        period_counts[period_key] += 1

    periods = sorted(period_counts)
    return {
        "periods": periods,
        "counts": [period_counts[period] for period in periods],
        "months_per_period": months_per_period,
        "total_publications": dated,
    }


def comprehensive(
    articles: list[Article],
    top_n: int = 20,
    months_per_period: int = 3,
) -> dict:
    return {
        "analysis_timestamp": datetime.now().isoformat(),
        "article_count": len(articles),
        "keyword_analysis": keyword_analysis(articles, top_n=top_n),
        "publication_counts": publication_counts(
            articles, months_per_period=months_per_period
        ),
    }


def stats_overview(articles: list[Article], top_n: int = 10) -> dict:
    dates = [d for article in articles if (d := _article_date(article))]
    journals = Counter(article.journal for article in articles if article.journal)
    keywords = Counter()
    for article in articles:
        keywords.update(_normalized_keywords(article))
    years = Counter(d.year for d in dates)

    return {
        "article_count": len(articles),
        "dated_count": len(dates),
        "date_span": {
            "start": min(dates).isoformat() if dates else None,
            "end": max(dates).isoformat() if dates else None,
        },
        "top_journals": [
            {"journal": name, "count": count} for name, count in journals.most_common(top_n)
        ],
        "top_keywords": [
            {"keyword": name, "count": count} for name, count in keywords.most_common(top_n)
        ],
        "publications_per_year": [
            {"year": year, "count": years[year]} for year in sorted(years)
        ],
    }


MESH_CATEGORY_MAP = {
    "Diseases": ["disease", "disorder", "syndrome", "infection", "cancer", "pathogen"],
    "Drugs": ["drug", "medication", "therapy", "chemical", "compound", "vaccine", "antibiotic"],
    "Procedures": ["surgery", "procedure", "intervention", "surgical", "treatment", "operation"],
    "Chemical": ["chemical", "compound", "molecule", "substance"],
    "Gene": ["gene", "genetic", "mutation", "allele", "polymorphism"],
    "Biological": ["biological", "organism", "bacteria", "virus", "cell", "tissue"],
    "Clinical": ["clinical", "trial", "patient", "case", "cohort", "epidemiology"],
    "Diagnostic": ["diagnostic", "test", "screening", "imaging", "laboratory"],
    "Environmental": ["environmental", "pollution", "exposure", "risk", "hazard"],
}


def mesh_category_stats(articles: list[Article], major_only: bool = False) -> dict:
    """Bucket keywords into coarse categories by prefix match.

    With major_only=True, only MeSH descriptors flagged as major topics count.
    """
    category_counts: Counter[str] = Counter()
    for article in articles:
        keywords = article.mesh_major_topics if major_only else article.keywords
        for keyword in keywords:
            kw_lower = keyword.lower()
            for category, prefixes in MESH_CATEGORY_MAP.items():
                if any(kw_lower.startswith(prefix) for prefix in prefixes):
                    category_counts[category] += 1
                    break

    by_category = dict(category_counts.most_common())
    return {
        "total": len(articles),
        "by_category": by_category,
        "top_categories": [
            {"category": category, "count": count}
            for category, count in by_category.items()
        ],
    }


def deduplicate_articles(articles: list[Article]) -> list[Article]:
    """Keep first article per PMID, else DOI, else normalized title."""
    seen: set[str] = set()
    deduped: list[Article] = []
    for article in articles:
        key = article.pmid or article.doi or article.title.lower().strip()
        if not key or key in seen:
            continue
        seen.add(key)
        deduped.append(article)
    return deduped


def merge_article_sets(
    sets: Iterable[tuple[str, list[Article], dict]],
) -> tuple[list[Article], dict]:
    """Keep the first record per PMID and track the contribution of each input."""
    merged: list[Article] = []
    by_pmid: dict[str, Article] = {}
    sources = []
    for filename, articles, metadata in sets:
        before = len(merged)
        for article in articles:
            origins = article.source_files or [filename]
            existing = by_pmid.get(article.pmid)
            if existing is not None:
                for name in origins:
                    if name not in existing.source_files:
                        existing.source_files.append(name)
                continue
            record = replace(article, source_files=origins.copy())
            merged.append(record)
            if article.pmid:
                by_pmid[article.pmid] = record

        added = len(merged) - before
        sources.append({
            "filename": filename,
            "article_count": len(articles),
            "added_count": added,
            "duplicate_count": len(articles) - added,
            "metadata": metadata,
        })

    def coverage_flag(key: str) -> bool | None:
        # Legacy files and direct PMID lookups may have no search limit data.
        values = [source["metadata"].get(key) for source in sources]
        if any(value is True for value in values):
            return True
        return False if all(value is False for value in values) else None

    input_count = sum(source["article_count"] for source in sources)
    return merged, {
        "operation": "merge_results",
        "input_count": input_count,
        "removed": input_count - len(merged),
        "deduplication": "First record per exact PMID, retain all records without a PMID",
        "partial": coverage_flag("partial"),
        "truncated": coverage_flag("truncated"),
        "sources": sources,
    }
