"""JSON result files and citation exports."""

from __future__ import annotations

import csv
import json
import re
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path

from pubmed_mcp.models import Article

RESULTS_DIR_NAME = "results"


def results_dir(base: str | Path | None = None) -> Path:
    path = Path(base) if base else Path.cwd() / RESULTS_DIR_NAME
    if path.is_symlink():
        raise ValueError("The results directory cannot be a symbolic link")
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write_new(filepath: Path, content: str) -> Path:
    filepath.parent.mkdir(parents=True, exist_ok=True)
    with filepath.open("x", encoding="utf-8", newline="") as handle:
        handle.write(content)
    return filepath


def save_json(
    articles: list[Article], path: str | Path, *, metadata: dict | None = None
) -> Path:
    payload = {
        "metadata": {
            **(metadata or {}),
            "export_time": datetime.now(timezone.utc).isoformat(),
            "article_count": len(articles),
        },
        "articles": [article.to_dict() for article in articles],
    }
    return _write_new(Path(path), json.dumps(payload, ensure_ascii=False, indent=2))


def load_result(path: str | Path) -> tuple[list[Article], dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        raw_articles = data.get("articles")
        metadata = data.get("metadata", {})
    else:
        raw_articles = data
        metadata = {}
    if not isinstance(raw_articles, list) or not isinstance(metadata, dict):
        raise ValueError("Expected a JSON article list or an object with an articles list")
    if not all(isinstance(item, dict) for item in raw_articles):
        raise ValueError("Each article must be a JSON object")
    return [Article.from_dict(item) for item in raw_articles], metadata


def load_json(path: str | Path) -> list[Article]:
    return load_result(path)[0]


def export_txt(articles: list[Article], path: str | Path) -> Path:
    filepath = Path(path)
    filepath.parent.mkdir(parents=True, exist_ok=True)
    blocks = []
    for index, article in enumerate(articles, 1):
        doi_line = f"DOI: https://doi.org/{article.doi}" if article.doi else "DOI:"
        blocks.append(
            "\n".join(
                [
                    f"Article {index}",
                    "-" * 80,
                    f"Title: {article.title}",
                    f"Authors: {', '.join(article.authors)}",
                    f"Journal: {article.journal}",
                    f"Publication Date: {article.publication_date}",
                    f"Abstract:\n{article.abstract}",
                    f"Keywords: {', '.join(article.keywords)}",
                    f"PMID: {article.pmid}",
                    doi_line,
                    "=" * 80,
                    "",
                ]
            )
        )
    filepath.write_text("".join(blocks), encoding="utf-8")
    return filepath


def _bibtex_key(article: Article, index: int) -> str:
    if article.pmid:
        return f"pmid{article.pmid}"
    return f"article{index}"


def _bibtex_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


def _year(article: Article) -> str:
    match = re.search(r"\b\d{4}\b", article.publication_date)
    return match.group(0) if match else ""


def export_bibtex(articles: list[Article], path: str | Path) -> Path:
    entries = []
    for index, article in enumerate(articles, 1):
        authors = article.citation_authors or article.authors
        fields = [
            f"  title = {{{_bibtex_escape(article.title)}}}",
            f"  author = {{{_bibtex_escape(' and '.join(authors))}}}",
            f"  journal = {{{_bibtex_escape(article.journal)}}}",
        ]
        for name, value in [
            ("year", _year(article)),
            ("volume", article.volume),
            ("number", article.issue),
            ("pages", article.pages),
            ("pmid", article.pmid),
            ("doi", article.doi),
        ]:
            if value:
                fields.append(f"  {name} = {{{_bibtex_escape(value)}}}")
        entries.append(
            "@article{" + _bibtex_key(article, index) + ",\n" + ",\n".join(fields) + "\n}\n"
        )
    return _write_new(Path(path), "\n".join(entries))


def export_csv(articles: list[Article], path: str | Path) -> Path:
    buffer = StringIO()
    writer = csv.DictWriter(
        buffer,
        fieldnames=[
            "pmid",
            "title",
            "authors",
            "journal",
            "publication_date",
            "doi",
            "keywords",
            "abstract",
            "source_files",
        ],
    )
    writer.writeheader()
    for article in articles:
        writer.writerow(
            {
                "pmid": article.pmid,
                "title": article.title,
                "authors": "; ".join(article.authors),
                "journal": article.journal,
                "publication_date": article.publication_date,
                "doi": article.doi,
                "keywords": "; ".join(article.keywords),
                "abstract": article.abstract,
                "source_files": "; ".join(article.source_files),
            }
        )
    return _write_new(Path(path), buffer.getvalue())


def export_search_log(filename: str, metadata: dict, path: Path) -> Path:
    """Write a run and its input files as rows, without article text."""
    fields = [
        "filename", "parent_file", "operation", "database", "platform", "searched_at",
        "query", "search_term", "query_translation", "query_errors", "query_warnings",
        "start_date", "end_date", "publication_type", "free_fulltext_only", "max_results",
        "source_pmids", "link_type", "max_related", "total_count", "requested_count",
        "fetched_count", "truncated", "partial", "failed_batches", "missing_pmids",
        "input_count", "deduplication", "removed", "article_count", "added_count",
        "duplicate_count", "export_time",
    ]
    buffer = StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fields)
    writer.writeheader()

    def write_run(name: str, details: dict, parent: str = "") -> None:
        row = {"filename": name, "parent_file": parent}
        for field in fields[2:]:
            value = details.get(field)
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False)
            row[field] = value
        writer.writerow(row)
        sources = details.get("sources", [])
        if not isinstance(sources, list):
            raise ValueError("Expected a list of source files")
        for source in sources:
            if (
                not isinstance(source, dict)
                or not isinstance(source.get("filename"), str)
                or not isinstance(source.get("metadata"), dict)
            ):
                raise ValueError("Invalid source metadata in saved result")
            write_run(source["filename"], {**source["metadata"], **source}, name)

    write_run(filename, metadata)
    return _write_new(path, buffer.getvalue())


def export_ris(articles: list[Article], path: str | Path) -> Path:
    lines = []
    for article in articles:
        start, _, end = article.pages.partition("-")
        fields = [
            ("TY", "JOUR"),
            ("TI", article.title),
            *(("AU", author) for author in article.citation_authors or article.authors),
            ("JO", article.journal),
            ("PY", _year(article)),
            ("VL", article.volume),
            ("IS", article.issue),
            ("SP", start),
            ("EP", end),
            ("DO", article.doi),
            ("AN", article.pmid),
            ("UR", f"https://pubmed.ncbi.nlm.nih.gov/{article.pmid}/" if article.pmid else ""),
            ("AB", article.abstract),
            *(("KW", keyword) for keyword in article.keywords),
        ]
        for tag, value in fields:
            if value:
                lines.append(f"{tag}  - {' '.join(value.splitlines())}")
        lines.extend(["ER  -", ""])
    return _write_new(Path(path), "\r\n".join(lines))


def list_json_files(directory: str | Path) -> list[str]:
    path = Path(directory)
    if not path.exists():
        return []
    return sorted(
        item.name for item in path.iterdir()
        if item.suffix == ".json" and not item.is_symlink() and item.is_file()
    )
