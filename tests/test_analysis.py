from pubmed_mcp.analysis import (
    comprehensive,
    deduplicate_articles,
    keyword_analysis,
    mesh_category_stats,
    publication_counts,
    stats_overview,
)
from pubmed_mcp.models import Article


def _article(**kwargs) -> Article:
    defaults = {
        "title": "Untitled",
        "pmid": "1",
        "publication_date": "2023 Jan",
    }
    defaults.update(kwargs)
    return Article(**defaults)


def test_keyword_analysis_merges_case_and_skips_blank():
    articles = [
        _article(pmid="1", keywords=["Cancer", "Immunotherapy"]),
        _article(pmid="2", keywords=["cancer", " ", ""]),
        _article(pmid="3", keywords=["RNA"]),
    ]
    result = keyword_analysis(articles, top_n=10, include_trends=False)
    counts = {item["keyword"]: item["count"] for item in result["top_keywords"]}
    assert counts["cancer"] == 2
    assert counts["immunotherapy"] == 1
    assert counts["rna"] == 1
    assert "" not in counts
    assert [stub["pmid"] for stub in result["keyword_articles"]["cancer"]] == ["1", "2"]


def test_keyword_analysis_top_n_and_trends_use_pmid_not_title():
    articles = [
        _article(
            title="Same title",
            pmid="1",
            publication_date="2023 Jan",
            keywords=["cancer"],
        ),
        _article(
            title="Same title",
            pmid="2",
            publication_date="2023 Feb",
            keywords=["cancer"],
        ),
        _article(
            pmid="3",
            publication_date="2023 Feb",
            keywords=["rna"],
        ),
    ]
    result = keyword_analysis(articles, top_n=1, include_trends=True)
    assert [item["keyword"] for item in result["top_keywords"]] == ["cancer"]
    assert result["trends"]["months"] == ["2023-01", "2023-02"]
    assert result["trends"]["counts"][0]["monthly_counts"] == [1, 1]


def test_publication_counts_quarter_boundaries_and_undated():
    articles = [
        _article(pmid="1", publication_date="2023 Jan"),
        _article(pmid="2", publication_date="2023 Mar"),
        _article(pmid="3", publication_date="2023 Apr"),
        _article(pmid="4", publication_date="not a date"),
    ]
    result = publication_counts(articles, months_per_period=3)
    assert result["periods"] == ["2023-P1", "2023-P2"]
    assert result["counts"] == [2, 1]
    assert result["total_publications"] == 3


def test_publication_counts_empty():
    result = publication_counts([])
    assert result["periods"] == []
    assert result["counts"] == []
    assert result["total_publications"] == 0


def test_comprehensive_and_stats_overview():
    articles = [
        _article(
            pmid="1",
            journal="Nature",
            publication_date="2022 Dec",
            keywords=["cancer"],
        ),
        _article(
            pmid="2",
            journal="Nature",
            publication_date="2023 Jan",
            keywords=["cancer", "rna"],
        ),
    ]
    report = comprehensive(articles, top_n=5, months_per_period=3)
    assert report["article_count"] == 2
    assert "keyword_analysis" in report
    assert "publication_counts" in report

    overview = stats_overview(articles, top_n=5)
    assert overview["article_count"] == 2
    assert overview["dated_count"] == 2
    assert overview["top_journals"][0] == {"journal": "Nature", "count": 2}
    assert overview["publications_per_year"] == [
        {"year": 2022, "count": 1},
        {"year": 2023, "count": 1},
    ]


def test_mesh_category_stats_prefix_buckets():
    articles = [
        _article(pmid="1", keywords=["cancer", "drug", "surgery"]),
        _article(pmid="2", keywords=["genetic", "unknown-term"]),
    ]
    stats = mesh_category_stats(articles)
    assert stats["total"] == 2
    assert stats["by_category"]["Diseases"] == 1
    assert stats["by_category"]["Drugs"] == 1
    assert stats["by_category"]["Procedures"] == 1
    assert stats["by_category"]["Gene"] == 1
    assert "Other" not in stats["by_category"]
    assert stats["top_categories"][0]["count"] >= 1


def test_mesh_category_stats_empty():
    stats = mesh_category_stats([])
    assert stats == {"total": 0, "by_category": {}, "top_categories": []}


def test_mesh_category_stats_major_only():
    articles = [
        _article(
            pmid="1",
            keywords=["cancer", "surgery"],
            mesh_major_topics=["cancer"],
        ),
        _article(pmid="2", keywords=["genetic"], mesh_major_topics=[]),
    ]
    stats = mesh_category_stats(articles, major_only=True)
    assert stats["total"] == 2
    assert stats["by_category"] == {"Diseases": 1}


def test_deduplicate_articles_pmid_doi_title():
    articles = [
        _article(pmid="1", doi="10.1/a", title="Same Title"),
        _article(pmid="1", doi="10.1/b", title="Other"),
        _article(pmid="", doi="10.1/c", title="DOI paper"),
        _article(pmid="", doi="10.1/c", title="DOI paper copy"),
        _article(pmid="", doi="", title="  Title Case  "),
        _article(pmid="", doi="", title="title case"),
        _article(pmid="", doi="", title=""),
    ]
    deduped = deduplicate_articles(articles)
    assert [a.pmid or a.doi or a.title for a in deduped] == [
        "1",
        "10.1/c",
        "  Title Case  ",
    ]
