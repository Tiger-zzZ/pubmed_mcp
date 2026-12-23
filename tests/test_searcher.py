from io import BytesIO
from urllib.parse import parse_qs, urlsplit
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from Bio import Entrez

from pubmed_mcp.searcher import (
    PubMedSearchError,
    PubMedSearcher,
    build_search_term,
    parse_pubmed_record,
)

FIXTURE = Path(__file__).parent / "fixtures" / "sample_efetch.xml"


def _read_fixture():
    with FIXTURE.open("rb") as handle:
        return Entrez.read(handle)


def test_build_search_term_date_filters():
    query = "cancer[Title]"
    assert build_search_term(query) == query
    assert (
        build_search_term(query, start_date="2023/01/01", end_date="2023/12/31")
        == "cancer[Title] AND ('2023/01/01'[Date - Publication] : '2023/12/31'[Date - Publication])"
    )
    assert (
        build_search_term(query, start_date="2023/01/01")
        == "cancer[Title] AND ('2023/01/01'[Date - Publication] : '3000/01/01'[Date - Publication])"
    )
    assert (
        build_search_term(query, end_date="2023/12/31")
        == "cancer[Title] AND ('1900/01/01'[Date - Publication] : '2023/12/31'[Date - Publication])"
    )


def test_build_search_term_publication_type_and_free_fulltext():
    query = "cancer[Title]"
    assert (
        build_search_term(query, publication_type="Review")
        == 'cancer[Title] AND "Review"[pt]'
    )
    assert (
        build_search_term(query, free_fulltext_only=True)
        == "cancer[Title] AND loattrfree full text[sb]"
    )
    assert (
        build_search_term(
            query,
            end_date="2023/12/31",
            publication_type="Randomized Controlled Trial",
            free_fulltext_only=True,
        )
        == "cancer[Title] AND "
        "('1900/01/01'[Date - Publication] : '2023/12/31'[Date - Publication]) AND "
        '"Randomized Controlled Trial"[pt] AND loattrfree full text[sb]'
    )
    assert build_search_term(query, publication_type="  ") == query


def test_parse_fixture_xml():
    parsed = _read_fixture()
    articles = [parse_pubmed_record(record) for record in parsed["PubmedArticle"]]
    assert len(articles) == 2

    first = articles[0]
    assert first.pmid == "11111111"
    assert first.title == "Immunotherapy for prostate cancer"
    assert first.authors == ["Doe Jane", "Example Consortium"]
    assert first.citation_authors == ["Doe, Jane", "Example Consortium"]
    assert first.pages == "1-10"
    assert first.journal == "Example Journal of Medicine"
    assert first.publication_date == "2023 Jan 15"
    assert "BACKGROUND: Background text." in first.abstract
    assert "METHODS: Methods text." in first.abstract
    assert "Prostatic Neoplasms" in first.keywords
    assert "immunotherapy" in first.keywords
    assert first.mesh_major_topics == ["Prostatic Neoplasms"]
    assert first.doi == "10.1000/example.doi"

    second = articles[1]
    assert second.pmid == "22222222"
    assert second.authors == ["Smith"]
    assert second.publication_date == "2022 Mar"
    assert second.abstract == "Plain abstract without labels."
    assert second.keywords == ["cancer"]
    assert second.mesh_major_topics == []
    assert second.doi == ""


def test_searcher_requires_email():
    with pytest.raises(ValueError, match="Email is required"):
        PubMedSearcher(email="")


def test_search_returns_articles_from_mocked_entrez():
    parsed = _read_fixture()
    searcher = PubMedSearcher(email="tester@example.com")

    search_handle = MagicMock()
    fetch_handle = MagicMock()
    with (
        patch("pubmed_mcp.searcher.Entrez.esearch", return_value=search_handle) as esearch,
        patch(
            "pubmed_mcp.searcher.Entrez.read",
            side_effect=[
                {"Count": "2", "WebEnv": "env", "QueryKey": "1"},
                parsed,
            ],
        ),
        patch("pubmed_mcp.searcher.Entrez.efetch", return_value=fetch_handle) as efetch,
        patch("pubmed_mcp.searcher.time.sleep") as sleep,
    ):
        articles = searcher.search("cancer", start_date="2023/01/01", max_results=10)

    esearch.assert_called_once()
    assert "2023/01/01" in esearch.call_args.kwargs["term"]
    efetch.assert_called_once()
    assert efetch.call_args.kwargs["WebEnv"] == "env"
    sleep.assert_not_called()
    search_handle.close.assert_called_once()
    fetch_handle.close.assert_called_once()
    assert [a.pmid for a in articles] == ["11111111", "22222222"]


def test_search_caps_fetch_retmax_at_remaining_results():
    parsed = _read_fixture()
    searcher = PubMedSearcher(email="tester@example.com")

    with (
        patch("pubmed_mcp.searcher.Entrez.esearch", return_value=MagicMock()),
        patch(
            "pubmed_mcp.searcher.Entrez.read",
            side_effect=[{"Count": "50", "WebEnv": "env", "QueryKey": "1"}, parsed],
        ),
        patch("pubmed_mcp.searcher.Entrez.efetch", return_value=MagicMock()) as efetch,
    ):
        searcher.search("cancer", max_results=50)
    efetch.assert_called_once()
    assert efetch.call_args.kwargs["retmax"] == 50

    with (
        patch("pubmed_mcp.searcher.Entrez.esearch", return_value=MagicMock()),
        patch(
            "pubmed_mcp.searcher.Entrez.read",
            side_effect=[{"Count": "150", "WebEnv": "env", "QueryKey": "1"}, parsed, parsed],
        ),
        patch("pubmed_mcp.searcher.Entrez.efetch", return_value=MagicMock()) as efetch,
        patch("pubmed_mcp.searcher.time.sleep"),
    ):
        searcher.search("cancer", max_results=150)
    assert [call.kwargs["retmax"] for call in efetch.call_args_list] == [100, 50]


def test_search_zero_results():
    searcher = PubMedSearcher(email="tester@example.com")
    with (
        patch("pubmed_mcp.searcher.Entrez.esearch", return_value=MagicMock()),
        patch("pubmed_mcp.searcher.Entrez.read", return_value={"Count": "0"}),
        patch("pubmed_mcp.searcher.Entrez.efetch") as efetch,
    ):
        assert searcher.search("nothing") == []
    efetch.assert_not_called()


def test_search_esearch_error_is_not_empty_list():
    searcher = PubMedSearcher(email="tester@example.com")
    with (
        patch("pubmed_mcp.searcher.Entrez.esearch", side_effect=OSError("URL with private query")),
        pytest.raises(PubMedSearchError, match="^esearch failed: OSError$"),
    ):
        searcher.search("cancer")


def test_search_all_batches_failed():
    searcher = PubMedSearcher(email="tester@example.com")
    with (
        patch("pubmed_mcp.searcher.Entrez.esearch", return_value=MagicMock()),
        patch(
            "pubmed_mcp.searcher.Entrez.read",
            return_value={"Count": "2", "WebEnv": "env", "QueryKey": "1"},
        ),
        patch("pubmed_mcp.searcher.Entrez.efetch", side_effect=OSError("timeout")),
        pytest.raises(PubMedSearchError, match="All fetch batches failed"),
    ):
        searcher.search("cancer")


def test_fetch_by_pmids():
    parsed = _read_fixture()
    searcher = PubMedSearcher(email="tester@example.com")
    with (
        patch("pubmed_mcp.searcher.Entrez.efetch", return_value=MagicMock()) as efetch,
        patch("pubmed_mcp.searcher.Entrez.read", return_value=parsed),
    ):
        articles = searcher.fetch_by_pmids(["11111111", "22222222"])
    assert efetch.call_args.kwargs["id"] == "11111111,22222222"
    assert [a.pmid for a in articles] == ["11111111", "22222222"]
    assert searcher.fetch_by_pmids([]) == []
    assert searcher.fetch_by_pmids(["  "]) == []


def test_summarize_returns_basic_fields():
    searcher = PubMedSearcher(email="tester@example.com")
    handle = BytesIO(b'''<?xml version="1.0"?>
<!DOCTYPE eSummaryResult SYSTEM "https://www.ncbi.nlm.nih.gov/entrez/query/DTD/esummary-v1.dtd">
<eSummaryResult>
  <DocSum>
    <Id>12345678</Id>
    <Item Name="Title" Type="String">Some title</Item>
    <Item Name="PubDate" Type="Date">2023 Jan 15</Item>
    <Item Name="FullJournalName" Type="String">Example Journal of Medicine</Item>
    <Item Name="Source" Type="String">Ex J Med</Item>
    <Item Name="AuthorList" Type="List">
      <Item Name="Author" Type="String">Doe Jane</Item>
      <Item Name="Author" Type="String">Smith J</Item>
      <Item Name="Author" Type="String">Lee K</Item>
      <Item Name="Author" Type="String">Park M</Item>
    </Item>
    <Item Name="DOI" Type="String">10.1000/example</Item>
  </DocSum>
  <DocSum>
    <Id>87654321</Id>
    <Item Name="Title" Type="String">Another title</Item>
    <Item Name="PubDate" Type="Date">2022 Mar</Item>
    <Item Name="Source" Type="String">Ex J Med</Item>
    <Item Name="ArticleIds" Type="List">
      <Item Name="doi" Type="String">10.2000/other</Item>
    </Item>
  </DocSum>
</eSummaryResult>''')
    with patch.object(Entrez, "esummary", return_value=handle) as esummary:
        result = searcher.summarize(["12345678", " 87654321 ", ""])

    esummary.assert_called_once()
    assert esummary.call_args.kwargs["id"] == "12345678,87654321"
    assert handle.closed
    assert result == [
        {
            "pmid": "12345678",
            "title": "Some title",
            "journal": "Example Journal of Medicine",
            "pubdate": "2023 Jan 15",
            "authors_first3": ["Doe Jane", "Smith J", "Lee K"],
            "doi": "10.1000/example",
        },
        {
            "pmid": "87654321",
            "title": "Another title",
            "journal": "Ex J Med",
            "pubdate": "2022 Mar",
            "authors_first3": [],
            "doi": "10.2000/other",
        },
    ]
    assert searcher.summarize([]) == []


def test_check_spelling():
    searcher = PubMedSearcher(email="tester@example.com")
    handle = MagicMock()
    with (
        patch("pubmed_mcp.searcher.Entrez.espell", return_value=handle) as espell,
        patch(
            "pubmed_mcp.searcher.Entrez.read",
            return_value={
                "Database": "pubmed",
                "Query": "breast cnacer",
                "CorrectedQuery": "breast cancer",
            },
        ),
    ):
        result = searcher.check_spelling("breast cnacer")

    assert espell.call_args.kwargs["term"] == "breast cnacer"
    handle.close.assert_called_once()
    assert result == {
        "query": "breast cnacer",
        "corrected_query": "breast cancer",
        "has_suggestion": True,
    }


def test_check_spelling_no_correction():
    searcher = PubMedSearcher(email="tester@example.com")
    with (
        patch("pubmed_mcp.searcher.Entrez.espell", return_value=MagicMock()),
        patch(
            "pubmed_mcp.searcher.Entrez.read",
            return_value={"Database": "pubmed", "Query": "cancer", "CorrectedQuery": ""},
        ),
    ):
        result = searcher.check_spelling("cancer")
    assert result["has_suggestion"] is False
    assert result["corrected_query"] == ""


def test_list_fields():
    searcher = PubMedSearcher(email="tester@example.com")
    einfo_result = {
        "DbInfo": {
            "FieldList": [
                {"Name": "ALL", "FullName": "All Fields", "Description": "All terms"},
                {"Name": "TIAB", "FullName": "Title/Abstract", "Description": "Words in title or abstract"},
            ]
        }
    }
    with (
        patch("pubmed_mcp.searcher.Entrez.einfo", return_value=MagicMock()) as einfo,
        patch("pubmed_mcp.searcher.Entrez.read", return_value=einfo_result),
    ):
        fields = searcher.list_fields()

    assert einfo.call_args.kwargs["db"] == "pubmed"
    assert fields == [
        {"name": "ALL", "full_name": "All Fields", "description": "All terms"},
        {"name": "TIAB", "full_name": "Title/Abstract", "description": "Words in title or abstract"},
    ]


def test_match_citations_parses_text_response():
    searcher = PubMedSearcher(email="tester@example.com")
    handle = MagicMock()
    handle.read.return_value = (
        "j chem phys|2009|130|7|conte|citation1|19209965\n"
        "j fake|2009|1|1|nobody|citation2|NOT_FOUND\n"
    )
    rows = [
        "j chem phys|2009|130|7|conte|citation1|",
        "j fake|2009|1|1|nobody|citation2|",
    ]
    with patch.object(Entrez, "_open", return_value=handle) as send:
        result = searcher.match_citations(rows)

    request = send.call_args.args[0]
    assert parse_qs(urlsplit(request.full_url).query)["bdata"] == ["\r".join(rows)]
    handle.close.assert_called_once()
    assert result == {"citation1": "19209965", "citation2": None}
    assert searcher.match_citations([]) == {}
    assert searcher.match_citations(["  "]) == {}


def test_find_related_parses_elink_linksets():
    searcher = PubMedSearcher(email="tester@example.com")
    elink_result = [
        {
            "LinkSetDb": [
                {
                    "LinkName": "pubmed_pubmed",
                    "Link": [{"Id": "11111111"}, {"Id": "12345678"}, {"Id": "87654321"}],
                }
            ]
        }
    ]
    handle = MagicMock()
    with (
        patch("pubmed_mcp.searcher.Entrez.elink", return_value=handle) as elink,
        patch("pubmed_mcp.searcher.Entrez.read", return_value=elink_result),
    ):
        result = searcher.find_related(["11111111"], max_related=2)

    elink.assert_called_once()
    assert elink.call_args.kwargs["linkname"] == "pubmed_pubmed"
    handle.close.assert_called_once()
    assert result["related_pmids"] == ["12345678", "87654321"]
    assert result["count"] == 2
    assert result["link_type"] == "neighbor"
    assert result["source_pmids"] == ["11111111"]


def test_find_related_empty_and_unknown_link_type():
    searcher = PubMedSearcher(email="tester@example.com")
    assert searcher.find_related([]) == {
        "source_pmids": [],
        "related_pmids": [],
        "link_type": "neighbor",
        "count": 0,
    }
    with pytest.raises(PubMedSearchError, match="Unknown link_type"):
        searcher.find_related(["11111111"], link_type="not-a-link")


def test_partial_search_distinguishes_limit_from_fetch_failure(caplog):
    searcher = PubMedSearcher(email="tester@example.com")
    with (
        patch.object(Entrez, "esearch", return_value=MagicMock()),
        patch.object(Entrez, "read", return_value={"Count": "222", "WebEnv": "e", "QueryKey": "1"}),
        patch.object(
            searcher, "_fetch_history_batch",
            side_effect=[OSError("URL with private query"), [parse_pubmed_record({})]],
        ),
        patch("pubmed_mcp.searcher.time.sleep"),
    ):
        articles, details = searcher.search_with_details("example", max_results=101)

    assert "private query" not in caplog.text
    assert len(articles) == 1
    assert details["searched_at"].endswith("+00:00")
    assert details["database"] == "PubMed"
    assert details["query_translation"] is None
    assert details["max_results"] == 101
    expected = {
        "search_term": "example",
        "total_count": 222,
        "requested_count": 101,
        "fetched_count": 1,
        "partial": True,
        "truncated": True,
        "failed_batches": [{"offset": 0, "size": 100}],
    }
    assert {key: details[key] for key in expected} == expected


def test_invalid_search_and_citation_inputs_are_local():
    searcher = PubMedSearcher(email="tester@example.com")
    with patch.object(Entrez, "_open") as send:
        for query, limit in [("   ", 1), ("example", 0), ("example", 10001)]:
            with pytest.raises(ValueError):
                searcher.search(query, max_results=limit)
        row = "j fake|2009|1|1|nobody|key|"
        with pytest.raises(ValueError, match="unique"):
            searcher.match_citations([row, row])
        with pytest.raises(ValueError, match="Expected"):
            searcher.match_citations(["malformed"])
    send.assert_not_called()
