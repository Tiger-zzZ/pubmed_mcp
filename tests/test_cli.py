import csv
import json
import runpy
import tempfile
from io import StringIO
from pathlib import Path

import pytest

from pubmed_mcp.cli import main
from pubmed_mcp.models import Article
from pubmed_mcp.storage import save_json


def test_offline_review_example_matches_published_exports(tmp_path, monkeypatch, capsys):
    example = Path(__file__).resolve().parents[1] / "examples" / "review-update"
    monkeypatch.delenv("NCBI_USER_EMAIL", raising=False)
    monkeypatch.delenv("NCBI_USER_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    runpy.run_path(str(example / "run.py"), run_name="__main__")

    _, articles, log = capsys.readouterr().out.splitlines()
    assert Path(articles).read_text(encoding="utf-8") == (example / "articles.csv").read_text(encoding="utf-8")
    rows = Path(log).read_text(encoding="utf-8")
    merge = next(csv.DictReader(StringIO(rows)))
    normalized = rows.replace(merge["filename"], "merged.json").replace(merge["export_time"], "")
    assert normalized == (example / "search-log.csv").read_text(encoding="utf-8")


def test_cli_discovery_and_local_workflow(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("NCBI_USER_EMAIL", raising=False)
    directory = tmp_path / "results"
    save_json([Article(title="Résumé", pmid="7"), Article(pmid="8")], directory / "set.json")

    assert main(["list"]) == 0
    assert "read_articles" in json.loads(capsys.readouterr().out)["tools"]
    assert main(["schema", "read_articles"]) == 0
    assert "filename" in json.loads(capsys.readouterr().out)["input"]["required"]

    monkeypatch.setattr("sys.stdin", StringIO('{"filename":"set.json","limit":1}'))
    assert main(["read_articles", "-"]) == 0
    page = json.loads(capsys.readouterr().out)
    assert page["next_offset"] == 1 and page["articles"][0]["title"] == "Résumé"

    params = {"filename": "set.json", "pmids": ["7"], "format": "ris"}
    assert main(["export_articles", json.dumps(params)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["article_count"] == 1
    assert "TI  - Résumé" in (directory / result["export_file"]).read_text(encoding="utf-8")


@pytest.mark.parametrize("args", [
    ["_searcher"],
    ["read_articles", "[]"],
    ["read_articles", "{bad"],
    ["read_articles", "{}"],
    ["list_result_files", '{"unknown":true}'],
    ["read_articles", '{"filename":"missing.json"}'],
])
def test_cli_errors_return_nonzero(args, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(args) == 1
    result = json.loads(capsys.readouterr().out)
    assert not result["success"] and result["error"]
