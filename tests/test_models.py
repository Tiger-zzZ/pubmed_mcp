from datetime import date

from pubmed_mcp.models import Article, parse_date_string, parse_pub_date


def test_article_round_trip():
    article = Article(
        title="A study",
        authors=["Doe Jane"],
        journal="Nature",
        publication_date="2023 Jan 5",
        abstract="Hello",
        keywords=["Cancer", "Immunotherapy"],
        pmid="123",
        doi="10.1000/xyz",
    )
    restored = Article.from_dict(article.to_dict())
    assert restored == article


def test_article_from_partial_dict():
    article = Article.from_dict({"title": "Only title", "pmid": 42})
    assert article.title == "Only title"
    assert article.pmid == "42"
    assert article.authors == []
    assert article.doi == ""
    # JSON written before mesh_major_topics existed still loads
    assert article.mesh_major_topics == []


def test_parse_pub_date_year_month_day():
    assert parse_pub_date({"Year": "2023", "Month": "Jan", "Day": "05"}) == "2023 Jan 5"
    assert parse_pub_date({"Year": "2023", "Month": "1", "Day": "5"}) == "2023 Jan 5"
    assert parse_pub_date({"Year": "2023"}) == "2023"
    assert parse_pub_date({}) == ""
    assert parse_pub_date(None) == ""


def test_parse_pub_date_medline():
    assert parse_pub_date({"MedlineDate": "2023 Jan-Feb"}) == "2023 Jan"
    assert parse_pub_date({"MedlineDate": "2023 Spring"}) == "2023 Mar"
    assert parse_pub_date({"MedlineDate": "2023"}) == "2023"


def test_parse_date_string_matrix():
    assert parse_date_string("2023") == date(2023, 1, 1)
    assert parse_date_string("2023 Jan") == date(2023, 1, 1)
    assert parse_date_string("2023 Jan 15") == date(2023, 1, 15)
    assert parse_date_string("2023 Jan-Feb") == date(2023, 1, 1)
    assert parse_date_string("2023 Spring") == date(2023, 3, 1)
    assert parse_date_string("Winter 2022") == date(2022, 12, 1)
    assert parse_date_string("2024 01") == date(2024, 1, 1)
    assert parse_date_string("2024-03-09") == date(2024, 3, 9)
    assert parse_date_string("") is None
    assert parse_date_string("not a date") is None
