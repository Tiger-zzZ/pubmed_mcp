"""PubMed Entrez client. Returns Article objects; does not write files."""

from __future__ import annotations

import logging
import time
from contextlib import closing
from datetime import datetime, timezone
from typing import Any
from urllib.error import HTTPError

from Bio import Entrez

from pubmed_mcp.models import Article, parse_pub_date

logger = logging.getLogger(__name__)

BATCH_SIZE = 100
BATCH_SLEEP_SECONDS = 1

_ELINK_NAMES = {
    "neighbor": "pubmed_pubmed",
    "citedin": "pubmed_pubmed_citedin",
    "refs": "pubmed_pubmed_refs",
}


class PubMedSearchError(Exception):
    """Raised when an Entrez search or fetch fails."""


def _failure_kind(error: Exception) -> str:
    # Entrez request URLs can contain the user's email, API key and search terms.
    if isinstance(error, HTTPError):
        return f"HTTP {error.code}"
    return type(error).__name__


def _read_xml(handle: Any) -> Any:
    with closing(handle):
        return Entrez.read(handle)


def build_search_term(
    query: str,
    start_date: str | None = None,
    end_date: str | None = None,
    publication_type: str | None = None,
    free_fulltext_only: bool = False,
) -> str:
    """Append optional date, publication-type, and free-full-text filters.

    Dates are YYYY/MM/DD. Common publication types: Review, Clinical Trial,
    Randomized Controlled Trial, Meta-Analysis, Systematic Review,
    Practice Guideline. Other values are passed through as-is.
    """
    term = query.strip()
    if not term:
        raise ValueError("A PubMed query is required")
    if start_date or end_date:
        lower = start_date or "1900/01/01"
        upper = end_date or "3000/01/01"
        term += f" AND ('{lower}'[Date - Publication] : '{upper}'[Date - Publication])"
    if publication_type and publication_type.strip():
        term += f' AND "{publication_type.strip()}"[pt]'
    if free_fulltext_only:
        term += " AND loattrfree full text[sb]"
    return term


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, dict):
        return str(value.get("content") or value.get("#text") or "").strip()
    return str(value).strip()


def _query_messages(group: dict | None) -> dict[str, list[str]]:
    # ESearch lists can include empty categories from the XML schema.
    return {
        name: [str(value) for value in values]
        for name, values in (group or {}).items()
        if values
    }


def _attr(value: Any, key: str) -> str:
    attrs = getattr(value, "attributes", None)
    if isinstance(attrs, dict):
        return str(attrs.get(key) or "")
    if isinstance(value, dict):
        return str(value.get(key) or "")
    return ""


def parse_pubmed_record(record: dict) -> Article:
    medline = record.get("MedlineCitation") or {}
    article = medline.get("Article") or {}
    journal = article.get("Journal") or {}
    journal_issue = journal.get("JournalIssue") or {}

    authors: list[str] = []
    citation_authors: list[str] = []
    for author in article.get("AuthorList") or []:
        if not isinstance(author, dict):
            continue
        family = _text(author.get("LastName"))
        given = _text(author.get("ForeName") or author.get("Initials"))
        if family:
            authors.append(f"{family} {given}" if given else family)
            citation_authors.append(f"{family}, {given}" if given else family)
        elif author.get("CollectiveName"):
            authors.append(_text(author["CollectiveName"]))
            citation_authors.append(_text(author["CollectiveName"]))

    abstract_parts = []
    abstract = article.get("Abstract") or {}
    raw_abstract = abstract.get("AbstractText", "")
    if isinstance(raw_abstract, list):
        for part in raw_abstract:
            label = _attr(part, "Label")
            text = _text(part)
            if not text:
                continue
            abstract_parts.append(f"{label}: {text}" if label else text)
    elif raw_abstract:
        abstract_parts.append(_text(raw_abstract))

    keywords: list[str] = []
    mesh_major_topics: list[str] = []
    for heading in medline.get("MeshHeadingList") or []:
        if isinstance(heading, dict) and heading.get("DescriptorName"):
            descriptor = heading["DescriptorName"]
            name = _text(descriptor)
            if name:
                keywords.append(name)
                if _attr(descriptor, "MajorTopicYN") == "Y":
                    mesh_major_topics.append(name)
    for keyword_list in medline.get("KeywordList") or []:
        items = keyword_list if isinstance(keyword_list, list) else [keyword_list]
        for keyword in items:
            name = _text(keyword)
            if name:
                keywords.append(name)

    doi = ""
    pubmed_data = record.get("PubmedData") or {}
    for article_id in pubmed_data.get("ArticleIdList") or []:
        if _attr(article_id, "IdType") == "doi":
            doi = _text(article_id)
            if doi:
                break

    return Article(
        title=_text(article.get("ArticleTitle")),
        authors=authors,
        journal=_text(journal.get("Title")),
        publication_date=parse_pub_date(journal_issue.get("PubDate") or {}),
        abstract=" ".join(abstract_parts).strip(),
        keywords=keywords,
        mesh_major_topics=mesh_major_topics,
        pmid=_text(medline.get("PMID")),
        doi=doi,
        volume=_text(journal_issue.get("Volume")),
        issue=_text(journal_issue.get("Issue")),
        pages=_text((article.get("Pagination") or {}).get("MedlinePgn")),
        citation_authors=citation_authors,
    )


def parse_summary_doc(doc: dict) -> dict:
    """Turn a parsed esummary DocSum into a flat dict of basic fields."""
    # Entrez.read promotes XML Item names to dictionary keys.
    authors = [_text(author) for author in doc.get("AuthorList") or [] if author]
    article_ids = doc.get("ArticleIds") or {}
    return {
        "pmid": _text(doc.get("Id")),
        "title": _text(doc.get("Title")),
        "journal": _text(doc.get("FullJournalName")) or _text(doc.get("Source")),
        "pubdate": _text(doc.get("PubDate")),
        "authors_first3": authors[:3],
        "doi": _text(doc.get("DOI")) or _text(article_ids.get("doi")),
    }


class PubMedSearcher:
    def __init__(self, email: str, api_key: str | None = None):
        if not email:
            raise ValueError("Email is required")
        self.email = email
        self.api_key = api_key
        Entrez.email = email
        Entrez.api_key = api_key

    def search(
        self,
        query: str,
        start_date: str | None = None,
        end_date: str | None = None,
        max_results: int = 1000,
        publication_type: str | None = None,
        free_fulltext_only: bool = False,
    ) -> list[Article]:
        articles, _ = self.search_with_details(
            query, start_date, end_date, max_results, publication_type, free_fulltext_only
        )
        return articles

    def search_with_details(
        self,
        query: str,
        start_date: str | None = None,
        end_date: str | None = None,
        max_results: int = 1000,
        publication_type: str | None = None,
        free_fulltext_only: bool = False,
    ) -> tuple[list[Article], dict[str, Any]]:
        """Return articles and distinguish a search limit from missing batches."""
        if not 1 <= max_results <= 10_000:
            raise ValueError("max_results must be between 1 and 10000")
        term = build_search_term(
            query,
            start_date,
            end_date,
            publication_type=publication_type,
            free_fulltext_only=free_fulltext_only,
        )
        searched_at = datetime.now(timezone.utc).isoformat()
        try:
            results = _read_xml(
                Entrez.esearch(db="pubmed", term=term, retmax=max_results, usehistory="y")
            )
            count = int(results["Count"])
            if count:
                webenv = results["WebEnv"]
                query_key = results["QueryKey"]
        except Exception as exc:
            raise PubMedSearchError(f"esearch failed: {_failure_kind(exc)}") from None

        articles: list[Article] = []
        failed_batches: list[dict[str, int]] = []
        limit = min(count, max_results)
        for start in range(0, limit, BATCH_SIZE):
            end = min(start + BATCH_SIZE, limit)
            try:
                articles.extend(
                    self._fetch_history_batch(webenv, query_key, start, end - start)
                )
            except Exception as exc:
                failed_batches.append({"offset": start, "size": end - start})
                logger.error("Error fetching batch %s to %s: %s", start + 1, end, _failure_kind(exc))
            if end < limit:
                time.sleep(BATCH_SLEEP_SECONDS)

        if count and not articles:
            if failed_batches:
                raise PubMedSearchError("All fetch batches failed")
            raise PubMedSearchError("PubMed matched records but returned no articles")
        return articles, {
            "database": "PubMed",
            "platform": "NCBI E-utilities",
            "searched_at": searched_at,
            "query": query,
            "search_term": term,
            "query_translation": _text(results.get("QueryTranslation")) or None,
            "query_warnings": _query_messages(results.get("WarningList")),
            "query_errors": _query_messages(results.get("ErrorList")),
            "start_date": start_date,
            "end_date": end_date,
            "publication_type": publication_type.strip() if publication_type else None,
            "free_fulltext_only": free_fulltext_only,
            "max_results": max_results,
            "total_count": count,
            "requested_count": limit,
            "fetched_count": len(articles),
            "truncated": limit < count,
            "partial": len(articles) < limit,
            "failed_batches": failed_batches,
        }

    def _fetch_history_batch(
        self,
        webenv: str,
        query_key: str,
        start: int,
        batch_size: int,
    ) -> list[Article]:
        records = _read_xml(
            Entrez.efetch(
                db="pubmed",
                retstart=start,
                retmax=batch_size,
                WebEnv=webenv,
                query_key=query_key,
                retmode="xml",
            )
        )
        return [parse_pubmed_record(record) for record in records.get("PubmedArticle") or []]

    def fetch_by_pmids(self, pmids: list[str]) -> list[Article]:
        ids = [pmid.strip() for pmid in pmids if pmid and str(pmid).strip()]
        if not ids:
            return []
        try:
            records = _read_xml(
                Entrez.efetch(db="pubmed", id=",".join(ids), retmode="xml")
            )
        except Exception as exc:
            raise PubMedSearchError(f"efetch failed: {_failure_kind(exc)}") from None
        return [parse_pubmed_record(record) for record in records.get("PubmedArticle") or []]

    def summarize(self, pmids: list[str]) -> list[dict]:
        """Fetch lightweight per-PMID summaries via esummary; nothing is saved."""
        ids = [str(pmid).strip() for pmid in pmids if str(pmid).strip()]
        if not ids:
            return []
        try:
            docs = _read_xml(
                Entrez.esummary(db="pubmed", id=",".join(ids), retmode="xml")
            )
        except Exception as exc:
            raise PubMedSearchError(f"esummary failed: {_failure_kind(exc)}") from None
        return [parse_summary_doc(doc) for doc in docs]

    def check_spelling(self, term: str) -> dict:
        """Return espell's corrected query for a search term."""
        try:
            result = _read_xml(Entrez.espell(db="pubmed", term=term))
        except Exception as exc:
            raise PubMedSearchError(f"espell failed: {_failure_kind(exc)}") from None
        corrected = _text(result.get("CorrectedQuery"))
        return {
            "query": _text(result.get("Query")) or term,
            "corrected_query": corrected,
            "has_suggestion": bool(corrected) and corrected != term,
        }

    def list_fields(self) -> list[dict]:
        """List PubMed's searchable fields via einfo."""
        try:
            result = _read_xml(Entrez.einfo(db="pubmed"))
        except Exception as exc:
            raise PubMedSearchError(f"einfo failed: {_failure_kind(exc)}") from None
        field_list = (result.get("DbInfo") or {}).get("FieldList") or []
        return [
            {
                "name": _text(field.get("Name")),
                "full_name": _text(field.get("FullName")),
                "description": _text(field.get("Description")),
            }
            for field in field_list
        ]

    def match_citations(self, citations: list[str]) -> dict:
        """Match raw citation strings to PMIDs via ecitmatch.

        Each citation uses the pipe format: journal|year|volume|page|author|key|
        Returns {key: pmid or None}.
        """
        rows = [str(c).strip() for c in citations if str(c).strip()]
        if not rows:
            return {}
        keys: set[str] = set()
        for row in rows:
            fields = row.removesuffix("|").split("|")
            if len(fields) != 6 or not fields[5].strip() or len(row.splitlines()) != 1:
                raise ValueError("Expected journal|year|volume|page|author|key|")
            key = fields[5].strip()
            if key in keys:
                raise ValueError("Each citation must have a unique key")
            keys.add(key)

        # Biopython expects one CR-delimited string or a list of dictionaries.
        try:
            with closing(Entrez.ecitmatch(db="pubmed", bdata="\r".join(rows))) as handle:
                raw = handle.read()
        except Exception as exc:
            raise PubMedSearchError(f"ecitmatch failed: {_failure_kind(exc)}") from None
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", errors="replace")

        matches: dict[str, str | None] = {}
        for line in str(raw).splitlines():
            fields = line.split("|")
            if len(fields) < 7:
                continue
            key = fields[5].strip()
            pmid = fields[6].strip()
            if key:
                matches[key] = pmid if pmid.isdigit() else None
        if matches.keys() != keys:
            raise PubMedSearchError("ECitMatch returned unexpected or missing citation keys")
        return matches

    def find_related(
        self,
        pmids: list[str],
        link_type: str = "neighbor",
        max_related: int = 20,
    ) -> dict:
        ids = [str(pmid).strip() for pmid in pmids if str(pmid).strip()]
        if not ids:
            return {
                "source_pmids": [],
                "related_pmids": [],
                "link_type": link_type,
                "count": 0,
            }
        if max_related < 1:
            raise ValueError("max_related must be positive")
        linkname = _ELINK_NAMES.get(link_type)
        if not linkname:
            raise PubMedSearchError(
                f"Unknown link_type: {link_type}. Use neighbor, citedin, or refs."
            )
        try:
            result = _read_xml(
                Entrez.elink(
                    dbfrom="pubmed", db="pubmed", id=",".join(ids), linkname=linkname
                )
            )
        except Exception as exc:
            raise PubMedSearchError(f"elink failed: {_failure_kind(exc)}") from None

        related: list[str] = []
        seen = set(ids)
        linksets = result if isinstance(result, list) else [result]
        for linkset in linksets:
            for linksetdb in (linkset or {}).get("LinkSetDb") or []:
                for link in (linksetdb or {}).get("Link") or []:
                    pmid = str((link or {}).get("Id") or "").strip()
                    if pmid and pmid not in seen:
                        seen.add(pmid)
                        related.append(pmid)
                        if len(related) >= max_related:
                            return {
                                "source_pmids": ids,
                                "related_pmids": related,
                                "link_type": link_type,
                                "count": len(related),
                            }

        return {
            "source_pmids": ids,
            "related_pmids": related,
            "link_type": link_type,
            "count": len(related),
        }
