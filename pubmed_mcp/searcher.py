"""PubMed Entrez client. Returns Article objects; does not write files."""

from __future__ import annotations

import logging
import time
from typing import Any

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
    term = query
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
    for author in article.get("AuthorList") or []:
        if not isinstance(author, dict):
            continue
        if author.get("LastName") and author.get("ForeName"):
            authors.append(f"{author['LastName']} {author['ForeName']}")
        elif author.get("LastName") and author.get("Initials"):
            authors.append(f"{author['LastName']} {author['Initials']}")
        elif author.get("LastName"):
            authors.append(str(author["LastName"]))
        elif author.get("CollectiveName"):
            authors.append(str(author["CollectiveName"]))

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
    )


def parse_summary_doc(doc: dict) -> dict:
    """Turn a parsed esummary DocSum into a flat dict of basic fields."""
    fields: dict[str, Any] = {}
    for item in doc.get("Item") or []:
        name = _attr(item, "Name")
        if name:
            fields[name] = item

    def _str(name: str) -> str:
        value = fields.get(name)
        if value is None or isinstance(value, list):
            return ""
        return _text(value)

    authors_raw = fields.get("AuthorList")
    authors = (
        [str(a).strip() for a in authors_raw if str(a).strip()]
        if isinstance(authors_raw, list)
        else []
    )

    doi = _str("DOI")
    if not doi:
        article_ids = fields.get("ArticleIds")
        if isinstance(article_ids, list):
            for entry in article_ids:
                if _attr(entry, "Name") == "doi":
                    doi = str(entry).strip()
                    break

    return {
        "pmid": _text(doc.get("Id")),
        "title": _str("Title"),
        "journal": _str("FullJournalName") or _str("Source"),
        "pubdate": _str("PubDate"),
        "authors_first3": authors[:3],
        "doi": doi,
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
        term = build_search_term(
            query,
            start_date,
            end_date,
            publication_type=publication_type,
            free_fulltext_only=free_fulltext_only,
        )
        logger.info("Searching PubMed with query: %s", term)
        try:
            handle = Entrez.esearch(
                db="pubmed",
                term=term,
                retmax=max_results,
                usehistory="y",
            )
            results = Entrez.read(handle)
            handle.close()
        except Exception as exc:
            raise PubMedSearchError(f"esearch failed: {exc}") from exc

        count = int(results.get("Count") or 0)
        if count == 0:
            return []

        webenv = results["WebEnv"]
        query_key = results["QueryKey"]
        articles: list[Article] = []
        failed_batches = 0
        limit = min(count, max_results)

        for start in range(0, limit, BATCH_SIZE):
            end = min(start + BATCH_SIZE, limit)
            try:
                articles.extend(
                    self._fetch_history_batch(webenv, query_key, start, end - start)
                )
            except Exception as exc:
                failed_batches += 1
                logger.error("Error fetching batch %s to %s: %s", start + 1, end, exc)
            if end < limit:
                time.sleep(BATCH_SLEEP_SECONDS)

        if not articles and failed_batches:
            raise PubMedSearchError("All fetch batches failed")
        return articles

    def _fetch_history_batch(
        self,
        webenv: str,
        query_key: str,
        start: int,
        batch_size: int,
    ) -> list[Article]:
        handle = Entrez.efetch(
            db="pubmed",
            retstart=start,
            retmax=batch_size,
            webenv=webenv,
            query_key=query_key,
            retmode="xml",
        )
        records = Entrez.read(handle)
        handle.close()
        return [parse_pubmed_record(record) for record in records.get("PubmedArticle") or []]

    def fetch_by_pmids(self, pmids: list[str]) -> list[Article]:
        ids = [pmid.strip() for pmid in pmids if pmid and str(pmid).strip()]
        if not ids:
            return []
        try:
            handle = Entrez.efetch(
                db="pubmed",
                id=",".join(ids),
                retmode="xml",
            )
            records = Entrez.read(handle)
            handle.close()
        except Exception as exc:
            raise PubMedSearchError(f"efetch failed: {exc}") from exc
        return [parse_pubmed_record(record) for record in records.get("PubmedArticle") or []]

    def summarize(self, pmids: list[str]) -> list[dict]:
        """Fetch lightweight per-PMID summaries via esummary; nothing is saved."""
        ids = [str(pmid).strip() for pmid in pmids if str(pmid).strip()]
        if not ids:
            return []
        try:
            handle = Entrez.esummary(
                db="pubmed",
                id=",".join(ids),
                retmode="xml",
            )
            docs = Entrez.read(handle)
            handle.close()
        except Exception as exc:
            raise PubMedSearchError(f"esummary failed: {exc}") from exc
        return [parse_summary_doc(doc) for doc in docs]

    def check_spelling(self, term: str) -> dict:
        """Return espell's corrected query for a search term."""
        try:
            handle = Entrez.espell(db="pubmed", term=term)
            result = Entrez.read(handle)
            handle.close()
        except Exception as exc:
            raise PubMedSearchError(f"espell failed: {exc}") from exc
        corrected = _text(result.get("CorrectedQuery"))
        return {
            "query": _text(result.get("Query")) or term,
            "corrected_query": corrected,
            "has_suggestion": bool(corrected) and corrected != term,
        }

    def list_fields(self) -> list[dict]:
        """List PubMed's searchable fields via einfo."""
        try:
            handle = Entrez.einfo(db="pubmed")
            result = Entrez.read(handle)
            handle.close()
        except Exception as exc:
            raise PubMedSearchError(f"einfo failed: {exc}") from exc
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
        try:
            handle = Entrez.ecitmatch(db="pubmed", bdata=rows, retmode="xml")
            raw = handle.read()
            handle.close()
        except Exception as exc:
            raise PubMedSearchError(f"ecitmatch failed: {exc}") from exc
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
        linkname = _ELINK_NAMES.get(link_type)
        if not linkname:
            raise PubMedSearchError(
                f"Unknown link_type: {link_type}. Use neighbor, citedin, or refs."
            )
        try:
            handle = Entrez.elink(
                dbfrom="pubmed",
                db="pubmed",
                id=",".join(ids),
                linkname=linkname,
            )
            result = Entrez.read(handle)
            handle.close()
        except Exception as exc:
            raise PubMedSearchError(f"elink failed: {exc}") from exc

        related: list[str] = []
        seen: set[str] = set()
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
