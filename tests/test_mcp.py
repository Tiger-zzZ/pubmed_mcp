import asyncio
import json
from pathlib import Path
from unittest.mock import patch

import pytest
from Bio import Entrez
from mcp.shared.exceptions import McpError
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import AnyUrl

from pubmed_mcp.server import mcp


def test_pubmed_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NCBI_USER_EMAIL", "tester@example.com")
    monkeypatch.delenv("NCBI_USER_API_KEY", raising=False)
    fixture = Path(__file__).parent / "fixtures" / "sample_efetch.xml"

    async def exercise_session():
        async with create_connected_server_and_client_session(mcp) as client:
            tools = {tool.name for tool in (await client.list_tools()).tools}
            assert {"fetch_by_pmid", "read_articles", "export_articles"} <= tools
            resources = await client.list_resources()
            index_uri = resources.resources[0].uri
            assert str(index_uri) == "pubmed://results/index"
            templates = await client.list_resource_templates()
            assert {template.uriTemplate for template in templates.resourceTemplates} == {
                "pubmed://results/{filename}/pages/{offset}",
                "pubmed://results/{filename}/articles/{pmid}",
            }
            with fixture.open("rb") as handle, patch.object(Entrez, "efetch", return_value=handle):
                fetched = await client.call_tool("fetch_by_pmid", {
                    "pmids": ["11111111", "22222222"],
                    "output_filename": "sample set",
                })
            assert not fetched.isError and fetched.structuredContent["article_count"] == 2
            filename = fetched.structuredContent["json_file"]
            index = await client.read_resource(index_uri)
            assert index.contents[0].mimeType == "application/json"
            item = json.loads(index.contents[0].text)["files"][0]
            assert item["filename"] == filename
            page = await client.read_resource(AnyUrl(item["uri"]))
            articles = json.loads(page.contents[0].text)["articles"]
            assert len(articles) == 2 and "abstract" not in articles[0]
            uri = item["uri"].replace("/pages/0", "/articles/22222222")
            record = await client.read_resource(AnyUrl(uri))
            assert json.loads(record.contents[0].text)["abstract"] == "Plain abstract without labels."
            with pytest.raises(McpError):
                await client.read_resource(AnyUrl("pubmed://results/..%2Fother.json/pages/0"))

            prompts = {prompt.name for prompt in (await client.list_prompts()).prompts}
            assert {"plan_search", "screen_results"} <= prompts
            prompt = await client.get_prompt("screen_results", {
                "filename": filename, "criteria": "journal articles",
            })
            assert filename in prompt.messages[0].content.text
            assert "journal articles" in prompt.messages[0].content.text

            (tmp_path / "results" / "update.json").write_text('[{"pmid":"22222222"}]')
            merged = await client.call_tool("merge_results", {
                "filenames": [filename, "update.json"],
            })
            assert merged.structuredContent["removed"] == 1
            merged_name = merged.structuredContent["json_file"]
            log = await client.call_tool("export_search_log", {"filename": merged_name})
            assert (tmp_path / "results" / log.structuredContent["export_file"]).is_file()
            output = await client.call_tool("export_articles", {
                "filename": merged_name, "format": "ris", "pmids": ["22222222"],
            })
            path = tmp_path / "results" / output.structuredContent["export_file"]
            text = path.read_text(encoding="utf-8")
            assert "22222222" in text and "11111111" not in text

    asyncio.run(exercise_session())
