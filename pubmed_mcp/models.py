"""Article model and publication-date parsing."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any

_MONTHS = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}

_SEASONS = {"spring": 3, "summer": 6, "fall": 9, "autumn": 9, "winter": 12}

_YEAR_RE = re.compile(r"\b(19|20)\d{2}\b")
_MONTH_TOKEN_RE = re.compile(
    r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|"
    r"aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b",
    re.IGNORECASE,
)
_SEASON_RE = re.compile(r"\b(spring|summer|fall|autumn|winter)\b", re.IGNORECASE)
_NUMERIC_MONTH_RE = re.compile(r"\b(0?[1-9]|1[0-2])\b")
_DAY_RE = re.compile(r"\b(0?[1-9]|[12]\d|3[01])\b")


@dataclass
class Article:
    title: str = ""
    authors: list[str] = field(default_factory=list)
    journal: str = ""
    publication_date: str = ""
    abstract: str = ""
    keywords: list[str] = field(default_factory=list)
    mesh_major_topics: list[str] = field(default_factory=list)
    pmid: str = ""
    doi: str = ""
    volume: str = ""
    issue: str = ""
    pages: str = ""
    citation_authors: list[str] = field(default_factory=list)
    source_files: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Article:
        def strings(key: str) -> list[str]:
            values = data.get(key)
            if values is None:
                return []
            if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
                raise ValueError(f"Article field {key} must be a list of strings")
            return values.copy()

        return cls(
            title=str(data.get("title") or ""),
            authors=strings("authors"),
            journal=str(data.get("journal") or ""),
            publication_date=str(data.get("publication_date") or ""),
            abstract=str(data.get("abstract") or ""),
            keywords=strings("keywords"),
            mesh_major_topics=strings("mesh_major_topics"),
            pmid=str(data.get("pmid") or ""),
            doi=str(data.get("doi") or ""),
            volume=str(data.get("volume") or ""),
            issue=str(data.get("issue") or ""),
            pages=str(data.get("pages") or ""),
            citation_authors=strings("citation_authors"),
            source_files=strings("source_files"),
        )


def _month_name(month: int) -> str:
    return (
        "Jan",
        "Feb",
        "Mar",
        "Apr",
        "May",
        "Jun",
        "Jul",
        "Aug",
        "Sep",
        "Oct",
        "Nov",
        "Dec",
    )[month - 1]


def parse_pub_date(pub_date: dict[str, Any] | None) -> str:
    """Turn an Entrez PubDate dict into a compact 'YYYY[ Mon[ DD]]' string."""
    if not pub_date:
        return ""

    if "Year" in pub_date:
        parts = [str(pub_date["Year"])]
        month = pub_date.get("Month")
        if month:
            month_str = str(month)
            month_num = _MONTHS.get(month_str.lower())
            if month_num:
                parts.append(_month_name(month_num))
            elif month_str.isdigit() and 1 <= int(month_str) <= 12:
                parts.append(_month_name(int(month_str)))
            else:
                parts.append(month_str)
            day = pub_date.get("Day")
            if day:
                parts.append(str(int(str(day))) if str(day).isdigit() else str(day))
        return " ".join(parts)

    medline = pub_date.get("MedlineDate")
    if medline:
        text = str(medline).strip()
        year_match = _YEAR_RE.search(text)
        if not year_match:
            return text
        year = year_match.group(0)
        if _MONTH_TOKEN_RE.search(text) or _SEASON_RE.search(text) or _NUMERIC_MONTH_RE.search(text[year_match.end():]):
            parsed = parse_date_string(text)
            return _format_date(parsed) if parsed else year
        return year

    return ""


def parse_date_string(value: str) -> date | None:
    """Parse a stored publication_date string into a date, or None if unusable."""
    if not value:
        return None
    text = value.strip()
    year_match = _YEAR_RE.search(text)
    if not year_match:
        return None
    year = int(year_match.group(0))

    month_match = _MONTH_TOKEN_RE.search(text)
    if month_match:
        month = _MONTHS[month_match.group(1).lower()]
        remainder = text[month_match.end() :]
        # "2023 Jan-Feb" / "2023 Jan-February": use the first month, ignore the range.
        if remainder.startswith("-"):
            return date(year, month, 1)
        day_match = _DAY_RE.search(remainder)
        day = int(day_match.group(0)) if day_match else 1
        return _safe_date(year, month, day)

    season_match = _SEASON_RE.search(text)
    if season_match:
        month = _SEASONS[season_match.group(1).lower()]
        return date(year, month, 1)

    # "2023 01" / "2023-01-15" style numeric months after the year
    after_year = text[year_match.end() :]
    numeric_month = _NUMERIC_MONTH_RE.search(after_year)
    if numeric_month:
        month = int(numeric_month.group(1))
        remainder = after_year[numeric_month.end() :]
        day_match = _DAY_RE.search(remainder)
        day = int(day_match.group(0)) if day_match else 1
        return _safe_date(year, month, day)

    return date(year, 1, 1)


def _format_date(value: date) -> str:
    if value.day == 1:
        return f"{value.year} {_month_name(value.month)}"
    return f"{value.year} {_month_name(value.month)} {value.day}"


def _safe_date(year: int, month: int, day: int) -> date:
    try:
        return date(year, month, day)
    except ValueError:
        return date(year, month, 1)
