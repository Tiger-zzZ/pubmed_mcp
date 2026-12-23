import csv
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from pubmed_mcp.models import Article
from pubmed_mcp.searcher import PubMedSearchError
from pubmed_mcp.server import (
    analyze_publication_count,
    analyze_research_keywords,
    check_spelling,
    deduplicate_articles,
    export_articles,
    export_search_log,
    fetch_by_pmid,
    fetch_related_details,
    generate_comprehensive_analysis,
    get_summaries,
    list_result_files,
    list_search_fields,
    match_citations,
    merge_results,
    mesh_category_stats,
    read_articles,
    search_pubmed,
    stats_overview,
)
from pubmed_mcp.storage import save_json


def _article() -> Article:
    return Article(
        title="A",
        authors=["Doe"],
        journal="Nature",
        publication_date="2023 Jan",
        keywords=["cancer"],
        pmid="1",
        doi="10.1/x",
    )


def test_search_pubmed_saves_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NCBI_USER_EMAIL", "tester@example.com")
    monkeypatch.delenv("NCBI_USER_API_KEY", raising=False)

    with patch("pubmed_mcp.server.PubMedSearcher") as searcher_cls:
        searcher_cls.return_value.search_with_details.return_value = ([_article()], {"partial": False})
        result = search_pubmed("cancer[Title]", start_date="2023/01/01")

    assert result["success"] is True
    assert result["article_count"] == 1
    json_path = tmp_path / "results" / result["json_file"]
    assert json_path.exists()
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["articles"][0]["pmid"] == "1"
    assert payload["metadata"]["partial"] is result["partial"] is False
    searcher_cls.return_value.search_with_details.assert_called_once()
    kwargs = searcher_cls.return_value.search_with_details.call_args.kwargs
    assert kwargs["start_date"] == "2023/01/01"
    assert kwargs["end_date"] is None


def test_search_pubmed_passes_filters(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NCBI_USER_EMAIL", "tester@example.com")

    with patch("pubmed_mcp.server.PubMedSearcher") as searcher_cls:
        searcher_cls.return_value.search_with_details.return_value = ([_article()], {"partial": False})
        result = search_pubmed(
            "cancer",
            publication_type="Meta-Analysis",
            free_fulltext_only=True,
        )

    assert result["success"] is True
    kwargs = searcher_cls.return_value.search_with_details.call_args.kwargs
    assert kwargs["publication_type"] == "Meta-Analysis"
    assert kwargs["free_fulltext_only"] is True


def test_search_pubmed_missing_email(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("NCBI_USER_EMAIL", raising=False)
    result = search_pubmed("cancer")
    assert result["success"] is False
    assert "NCBI_USER_EMAIL" in result["error"]


def test_search_pubmed_propagates_search_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NCBI_USER_EMAIL", "tester@example.com")
    with patch("pubmed_mcp.server.PubMedSearcher") as searcher_cls:
        searcher_cls.return_value.search_with_details.side_effect = PubMedSearchError("esearch failed: boom")
        result = search_pubmed("cancer")
    assert result["success"] is False
    assert "boom" in result["error"]
    assert result["error"] != "No results found for the given criteria."


def test_search_pubmed_rejects_bad_date(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NCBI_USER_EMAIL", "tester@example.com")
    result = search_pubmed("cancer", start_date="2023-01-01")
    assert result["success"] is False
    assert "YYYY/MM/DD" in result["error"]
    assert "calendar" in search_pubmed("example", start_date="2023/02/29")["error"]
    assert "end_date" in search_pubmed("example", "2023/01/02", "2023/01/01")["error"]


def test_list_and_analyze_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    save_json([_article()], tmp_path / "results" / "sample.json")

    listed = list_result_files()
    assert listed["success"] is True
    assert listed["files"] == ["sample.json"]

    keywords = analyze_research_keywords("sample.json", top_n=5)
    assert keywords["success"] is True
    assert keywords["keyword_analysis"]["top_keywords"][0]["keyword"] == "cancer"

    counts = analyze_publication_count("sample.json", months_per_period=3)
    assert counts["publication_counts"]["total_publications"] == 1

    report = generate_comprehensive_analysis("sample.json")
    assert report["success"] is True
    assert report["analysis"]["file_analyzed"] == "sample.json"


def test_analyze_requires_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "results").mkdir()
    (tmp_path / "results" / "old.txt").write_text("x", encoding="utf-8")
    result = analyze_research_keywords("old.txt")
    assert result["success"] is False
    assert ".json" in result["error"]


def test_fetch_by_pmid_saves_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NCBI_USER_EMAIL", "tester@example.com")

    with patch("pubmed_mcp.server.PubMedSearcher") as searcher_cls:
        searcher_cls.return_value.fetch_by_pmids.return_value = [_article()]
        result = fetch_by_pmid("1, 2")

    assert result["success"] is True
    assert result["article_count"] == 1
    json_path = tmp_path / "results" / result["json_file"]
    assert json_path.exists()
    searcher_cls.return_value.fetch_by_pmids.assert_called_once_with(["1", "2"])


def test_fetch_by_pmid_empty_list(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NCBI_USER_EMAIL", "tester@example.com")
    assert "positive" in fetch_by_pmid("1, -2")["error"]
    result = fetch_by_pmid("  , ; ")
    assert result["success"] is False
    assert "No PMIDs" in result["error"]


def test_fetch_by_pmid_propagates_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NCBI_USER_EMAIL", "tester@example.com")
    with patch("pubmed_mcp.server.PubMedSearcher") as searcher_cls:
        searcher_cls.return_value.fetch_by_pmids.side_effect = PubMedSearchError(
            "efetch failed: boom"
        )
        result = fetch_by_pmid(["1"])
    assert result["success"] is False
    assert "boom" in result["error"]


def test_get_summaries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NCBI_USER_EMAIL", "tester@example.com")

    summary = {
        "pmid": "1",
        "title": "A",
        "journal": "Nature",
        "pubdate": "2023 Jan",
        "authors_first3": ["Doe"],
        "doi": "10.1/x",
    }
    with patch("pubmed_mcp.server.PubMedSearcher") as searcher_cls:
        searcher_cls.return_value.summarize.return_value = [summary]
        result = get_summaries("1, 2")

    assert result["success"] is True
    assert result["count"] == 1
    assert result["summaries"] == [summary]
    assert result["partial"] and result["missing_pmids"] == ["2"]
    searcher_cls.return_value.summarize.assert_called_once_with(["1", "2"])

    assert get_summaries("  , ")["success"] is False


def test_check_spelling_list_fields_match_citations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NCBI_USER_EMAIL", "tester@example.com")

    with patch("pubmed_mcp.server.PubMedSearcher") as searcher_cls:
        searcher = searcher_cls.return_value
        searcher.check_spelling.return_value = {
            "query": "cnacer",
            "corrected_query": "cancer",
            "has_suggestion": True,
        }
        searcher.list_fields.return_value = [
            {"name": "ALL", "full_name": "All Fields", "description": "All terms"}
        ]
        searcher.match_citations.return_value = {"c1": "19209965", "c2": None}

        spelling = check_spelling("cnacer")
        fields = list_search_fields()
        matches = match_citations(["j chem phys|2009|130|7|conte|c1|", "x|1|1|1|y|c2|"])

    assert spelling["success"] is True
    assert spelling["corrected_query"] == "cancer"
    assert fields["success"] is True
    assert fields["count"] == 1
    assert matches["success"] is True
    assert matches["matched"] == 1
    assert matches["matches"] == {"c1": "19209965", "c2": None}
    searcher.match_citations.assert_called_once_with(
        ["j chem phys|2009|130|7|conte|c1|", "x|1|1|1|y|c2|"]
    )

    assert check_spelling("  ")["success"] is False
    assert match_citations([])["success"] is False


def test_fetch_related_details_saves_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NCBI_USER_EMAIL", "tester@example.com")

    with patch("pubmed_mcp.server.PubMedSearcher") as searcher_cls:
        searcher = searcher_cls.return_value
        searcher.find_related.return_value = {
            "source_pmids": ["1"],
            "related_pmids": ["2"],
            "link_type": "neighbor",
            "count": 1,
        }
        searcher.fetch_by_pmids.return_value = [_article()]
        result = fetch_related_details(["1"], max_related=5)

    assert result["success"] is True
    assert result["source_pmids"] == ["1"]
    assert result["article_count"] == 1
    json_path = tmp_path / "results" / result["json_file"]
    assert json_path.exists()
    searcher.find_related.assert_called_once_with(
        ["1"], link_type="neighbor", max_related=5
    )
    searcher.fetch_by_pmids.assert_called_once_with(["2"])


def test_fetch_related_details_no_related(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NCBI_USER_EMAIL", "tester@example.com")
    with patch("pubmed_mcp.server.PubMedSearcher") as searcher_cls:
        searcher_cls.return_value.find_related.return_value = {
            "source_pmids": ["1"],
            "related_pmids": [],
            "link_type": "neighbor",
            "count": 0,
        }
        result = fetch_related_details("1")
    assert result["success"] is False
    assert "No related" in result["error"]


def test_export_articles_bibtex_and_csv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    save_json([_article()], tmp_path / "results" / "sample.json")

    bib = export_articles("sample.json", "bibtex")
    assert bib["success"] is True
    assert bib["export_file"] == "sample.bib"
    assert (tmp_path / "results" / "sample.bib").exists()

    csv_result = export_articles("sample.json", "CSV")
    assert csv_result["success"] is True
    assert csv_result["export_file"] == "sample.csv"
    assert (tmp_path / "results" / "sample.csv").exists()


def test_export_articles_rejects_unknown_format(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.chdir(tmp_path)
    save_json([_article()], tmp_path / "results" / "sample.json")
    result = export_articles("sample.json", "txt")
    assert result["success"] is False
    assert "bibtex" in result["error"]


def test_stats_overview_tool(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    save_json([_article()], tmp_path / "results" / "sample.json")
    result = stats_overview("sample.json")
    assert result["success"] is True
    assert result["overview"]["article_count"] == 1
    assert result["overview"]["top_keywords"][0]["keyword"] == "cancer"


def test_mesh_category_stats_major_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    article = Article(
        title="A",
        keywords=["cancer", "surgery"],
        mesh_major_topics=["cancer"],
        pmid="1",
    )
    save_json([article], tmp_path / "results" / "sample.json")

    result = mesh_category_stats("sample.json", major_only=True)
    assert result["success"] is True
    assert result["major_only"] is True
    assert result["stats"]["by_category"] == {"Diseases": 1}


def test_read_articles_pages_and_selects(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    articles = [_article(), Article(title="B", pmid="2", abstract="Second abstract")]
    save_json(articles, tmp_path / "results" / "a.json", metadata={"partial": True})

    first = read_articles("a.json", limit=1)
    assert first["count"] == 1 and first["total_count"] == 2
    assert first["metadata"]["partial"]
    assert "abstract" not in first["articles"][0]
    second = read_articles("a.json", offset=first["next_offset"], include_abstract=True)
    assert second["articles"][0]["abstract"] == "Second abstract"
    assert second["next_offset"] is None
    assert read_articles("a.json", offset=10)["articles"] == []
    selected = read_articles("a.json", pmids="2;1,2")
    assert [a["pmid"] for a in selected["articles"]] == ["2", "1"]
    for args in ({"offset": -1}, {"limit": 0}, {"limit": 51}, {"pmids": []}):
        assert read_articles("a.json", **args)["success"] is False


def test_selected_export_is_complete_or_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    directory = tmp_path / "results"
    save_json([_article(), Article(title="B", pmid="2")], directory / "a.json")
    for pmids in ([], ["1", "3"]):
        assert export_articles("a.json", "ris", pmids)["success"] is False
    assert not list(directory.glob("*.ris"))

    for fmt in ("ris", "bibtex", "csv"):
        result = export_articles("a.json", fmt, ["2", "2"])
        assert result["article_count"] == 1
        text = (directory / result["export_file"]).read_text(encoding="utf-8")
        assert "B" in text and "Nature" not in text
    assert len(read_articles("a.json")["articles"]) == 2


def test_result_file_boundaries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    directory = tmp_path / "results"
    save_json([_article()], directory / "sample.json")
    outside = save_json([Article(title="Outside")], tmp_path / "outside.json")
    (directory / "link.json").symlink_to(outside)
    (directory / "sub.json").mkdir()
    assert list_result_files()["files"] == ["sample.json"]
    for name in ("../outside.json", str(outside), "link.json", "sub.json", r"..\outside.json"):
        assert read_articles(name)["success"] is False
        assert export_articles(name, "csv")["success"] is False

    (directory / "sample.csv").symlink_to(outside)
    exported = export_articles("sample.json", "csv")
    assert exported["export_file"] != "sample.csv"
    assert json.loads(outside.read_text())["articles"][0]["title"] == "Outside"
    with patch("pubmed_mcp.server.PubMedSearcher") as searcher:
        assert not search_pubmed("example", output_filename="../escape")["success"]
        searcher.assert_not_called()


def test_result_directory_must_not_be_symlink(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    save_json([_article()], tmp_path / "other" / "a.json")
    (tmp_path / "results").symlink_to(tmp_path / "other", target_is_directory=True)
    assert not list_result_files()["success"]
    assert not read_articles("a.json")["success"]


def test_zero_hit_search_keeps_actual_search_details(tmp_path, monkeypatch):
    from io import BytesIO

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NCBI_USER_EMAIL", "tester@example.com")
    monkeypatch.delenv("NCBI_USER_API_KEY", raising=False)
    xml = BytesIO(b'''<?xml version="1.0"?>
<!DOCTYPE eSearchResult SYSTEM "https://eutils.ncbi.nlm.nih.gov/eutils/dtd/20060628/esearch.dtd">
<eSearchResult>
  <Count>0</Count><RetMax>0</RetMax><RetStart>0</RetStart>
  <QueryKey>1</QueryKey><WebEnv>temporary-session</WebEnv>
  <IdList/><TranslationSet/><QueryTranslation>"bibliometrics"[Title/Abstract]</QueryTranslation>
  <ErrorList><FieldNotFound>unknown_tag</FieldNotFound></ErrorList>
  <WarningList><OutputMessage>No items found.</OutputMessage></WarningList>
</eSearchResult>''')
    with patch("pubmed_mcp.searcher.Entrez.esearch", return_value=xml) as search:
        result = search_pubmed("bibliometrics[unknown_tag]", start_date="2024/01/01", max_results=10)

    assert not result["success"] and result["article_count"] == 0
    page = read_articles(result["json_file"])
    assert page["success"] and not page["articles"]
    metadata = page["metadata"]
    assert metadata["query"] == "bibliometrics[unknown_tag]"
    assert metadata["search_term"] == search.call_args.kwargs["term"]
    assert metadata["query_translation"] == '"bibliometrics"[Title/Abstract]'
    assert metadata["query_warnings"] == {"OutputMessage": ["No items found."]}
    assert metadata["query_errors"] == {"FieldNotFound": ["unknown_tag"]}
    assert metadata["start_date"] == "2024/01/01" and metadata["end_date"] is None
    assert metadata["total_count"] == 0
    assert "temporary-session" not in json.dumps(metadata)

    log = export_search_log(result["json_file"])
    with (tmp_path / "results" / log["export_file"]).open() as handle:
        row, = csv.DictReader(handle)
    assert row["total_count"] == "0" and row["query_translation"] == metadata["query_translation"]
    assert json.loads(row["query_errors"]) == metadata["query_errors"]


def test_merge_tracks_overlap_and_updates(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    directory = tmp_path / "results"
    save_json(
        [_article(), Article(title="No PMID", doi="10.1/other")],
        directory / "base.json",
        metadata={
            "query": "bibliometrics", "query_translation": '"bibliometrics"[MeSH Terms]',
            "total_count": 10, "partial": False, "truncated": True,
        },
    )
    save_json(
        [
            Article(pmid="1", title="Duplicate"),
            Article(pmid="2", title="A", doi="10.1/x"),
            Article(pmid="2", title="Repeated in this file"),
            Article(title="No PMID", doi="10.1/other"),
        ],
        directory / "second.json",
        metadata={"partial": True, "truncated": False},
    )
    merged = merge_results(["base.json", "second.json"])
    assert merged["input_count"] == 6 and merged["removed"] == 2
    assert merged["article_count"] == 4 and merged["partial"] and merged["truncated"]
    assert merged["sources"][1] == {
        "filename": "second.json", "article_count": 4, "added_count": 2, "duplicate_count": 2,
    }
    records = read_articles(merged["json_file"])["articles"]
    assert [a["pmid"] for a in records] == ["1", "", "2", ""]
    assert records[0]["title"] == "A"
    assert records[0]["source_files"] == ["base.json", "second.json"]
    assert records[2]["source_files"] == ["second.json"]
    assert read_articles("base.json")["articles"][0]["source_files"] == []

    (directory / "update.json").write_text('[{"pmid":"2"},{"pmid":"3"}]')
    update = merge_results([merged["json_file"], "update.json"])
    assert update["removed"] == 1 and update["article_count"] == 5
    selected = export_articles(update["json_file"], "csv", pmids=["2"])
    with (directory / selected["export_file"]).open() as handle:
        row, = csv.DictReader(handle)
    assert row["source_files"] == "second.json; update.json"

    log = export_search_log(update["json_file"])
    with (directory / log["export_file"]).open() as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 5 and "abstract" not in rows[0]
    assert rows[0]["operation"] == "merge_results"
    assert rows[1]["filename"] == merged["json_file"] and rows[1]["removed"] == "2"
    assert rows[2]["parent_file"] == merged["json_file"]
    assert rows[2]["query"] == "bibliometrics" and rows[2]["total_count"] == "10"
    assert rows[3]["added_count"] == "2" and rows[3]["duplicate_count"] == "2"
    assert rows[4]["searched_at"] == ""

    deduped = deduplicate_articles(merged["json_file"])
    saved = read_articles(deduped["json_file"])["metadata"]
    assert saved["operation"] == "deduplicate_articles" and saved["removed"] == 1
    assert saved["sources"][0]["metadata"]["removed"] == 2


def test_merge_requires_distinct_valid_files(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    directory = tmp_path / "results"
    save_json([_article()], directory / "one.json")
    save_json([], directory / "empty.json")
    for filenames in ([], ["one.json"], ["one.json", "one.json"], ["one.json", "../outside.json"]):
        assert not merge_results(filenames)["success"]
    assert not export_search_log("../outside.json")["success"]
    assert list_result_files()["files"] == ["empty.json", "one.json"]
    merged = merge_results(["one.json", "empty.json"])
    assert merged["article_count"] == 1 and merged["partial"] is None
    assert merged["truncated"] is None and merged["sources"][1]["article_count"] == 0
