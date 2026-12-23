"""JSON result files plus write-only TXT / BibTeX / CSV export."""

from __future__ import annotations

import csv
import json
import re
from datetime import datetime
from io import StringIO
from pathlib import Path

from pubmed_mcp.models import Article

RESULTS_DIR_NAME = "results"


def results_dir(base: str | Path | None = None) -> Path:
    path = Path(base) if base else Path.cwd() / RESULTS_DIR_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def save_json(
    articles: list[Article], path: str | Path, *, metadata: dict | None = None
) -> Path:
    filepath = Path(path)
    filepath.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "metadata": {
            **(metadata or {}),
            "export_time": datetime.now().isoformat(),
            "article_count": len(articles),
        },
        "articles": [article.to_dict() for article in articles],
    }
    filepath.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return filepath


def load_json(path: str | Path) -> list[Article]:
    filepath = Path(path)
    data = json.loads(filepath.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        raw_articles = data.get("articles") or []
    elif isinstance(data, list):
        raw_articles = data
    else:
        raise ValueError(f"Unrecognized JSON structure in {filepath}")
    return [Article.from_dict(item) for item in raw_articles]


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


def export_bibtex(articles: list[Article], path: str | Path) -> Path:
    filepath = Path(path)
    filepath.parent.mkdir(parents=True, exist_ok=True)
    entries = []
    for index, article in enumerate(articles, 1):
        year_match = re.search(r"\b(19|20)\d{2}\b", article.publication_date)
        fields = [
            f"  title = {{{_bibtex_escape(article.title)}}}",
            f"  author = {{{_bibtex_escape(' and '.join(article.authors))}}}",
            f"  journal = {{{_bibtex_escape(article.journal)}}}",
        ]
        if year_match:
            fields.append(f"  year = {{{year_match.group(0)}}}")
        if article.pmid:
            fields.append(f"  pmid = {{{article.pmid}}}")
        if article.doi:
            fields.append(f"  doi = {{{article.doi}}}")
        entries.append(
            "@article{" + _bibtex_key(article, index) + ",\n" + ",\n".join(fields) + "\n}\n"
        )
    filepath.write_text("\n".join(entries), encoding="utf-8")
    return filepath


def export_csv(articles: list[Article], path: str | Path) -> Path:
    filepath = Path(path)
    filepath.parent.mkdir(parents=True, exist_ok=True)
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
            }
        )
    filepath.write_text(buffer.getvalue(), encoding="utf-8")
    return filepath


def list_json_files(directory: str | Path) -> list[str]:
    path = Path(directory)
    if not path.exists():
        return []
    return sorted(item.name for item in path.iterdir() if item.suffix == ".json")
