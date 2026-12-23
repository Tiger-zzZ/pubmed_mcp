from pathlib import Path

from pubmed_mcp.models import Article
from pubmed_mcp.storage import (
    export_bibtex,
    export_csv,
    export_ris,
    export_txt,
    list_json_files,
    load_json,
    save_json,
)


def _article() -> Article:
    return Article(
        title="Immunotherapy for prostate cancer",
        authors=["Doe Jane", "Example Consortium"],
        journal="Example Journal of Medicine",
        publication_date="2023 Jan 15",
        abstract="Background text.",
        keywords=["cancer", "immunotherapy"],
        pmid="11111111",
        doi="10.1000/example.doi",
    )


def test_json_round_trip(tmp_path: Path):
    path = tmp_path / "results.json"
    original = [_article(), Article(title="No doi", pmid="2")]
    save_json(original, path)
    restored = load_json(path)
    assert restored == original


def test_txt_doi_only_when_present(tmp_path: Path):
    path = tmp_path / "results.txt"
    export_txt([_article(), Article(title="No doi", pmid="2")], path)
    text = path.read_text(encoding="utf-8")
    assert "DOI: https://doi.org/10.1000/example.doi" in text
    assert "https://doi.org/\n" not in text
    assert "PMID: 2\nDOI:\n" in text


def test_export_bibtex_and_csv(tmp_path: Path):
    articles = [_article()]
    bib_path = tmp_path / "out.bib"
    csv_path = tmp_path / "out.csv"
    export_bibtex(articles, bib_path)
    export_csv(articles, csv_path)

    bib = bib_path.read_text(encoding="utf-8")
    assert "@article{pmid11111111" in bib
    assert "year = {2023}" in bib
    assert "doi = {10.1000/example.doi}" in bib

    csv_text = csv_path.read_text(encoding="utf-8")
    assert "pmid,title,authors" in csv_text
    assert "11111111" in csv_text
    assert "Doe Jane; Example Consortium" in csv_text


def test_list_json_files(tmp_path: Path):
    (tmp_path / "a.json").write_text("{}", encoding="utf-8")
    (tmp_path / "b.txt").write_text("x", encoding="utf-8")
    (tmp_path / "c.json").write_text("{}", encoding="utf-8")
    assert list_json_files(tmp_path) == ["a.json", "c.json"]
    assert list_json_files(tmp_path / "missing") == []


def test_ris_and_bibtex_include_citation_fields(tmp_path: Path):
    article = _article()
    article.citation_authors = ["Doe, Jane", "Example Consortium"]
    article.volume, article.issue, article.pages = "12", "4", "22-35"
    article.abstract = "First line.\r\nSecond line."
    text = export_ris([article], tmp_path / "paper.ris").read_text(encoding="utf-8")
    assert text.startswith("TY  - JOUR\n") and text.endswith("ER  -\n")
    assert "AU  - Doe, Jane\nAU  - Example Consortium" in text
    assert "PY  - 2023\nVL  - 12\nIS  - 4\nSP  - 22\nEP  - 35" in text
    assert "DO  - 10.1000/example.doi" in text
    assert "UR  - https://pubmed.ncbi.nlm.nih.gov/11111111/" in text
    assert "AB  - First line. Second line." in text
    assert "KW  - cancer\nKW  - immunotherapy" in text
    bib = export_bibtex([article], tmp_path / "paper.bib").read_text(encoding="utf-8")
    assert "Doe, Jane and Example Consortium" in bib
    assert "volume = {12}" in bib and "pages = {22-35}" in bib
