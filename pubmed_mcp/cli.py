"""Run registered PubMed tools directly without starting an MCP transport."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from mcp.server.fastmcp.exceptions import ToolError

from pubmed_mcp.server import mcp


async def run(command: str, argument: str | None) -> dict:
    tools = {tool.name: tool for tool in await mcp.list_tools()}
    if command == "list":
        if argument is not None:
            raise ValueError("list takes no arguments")
        return {"success": True, "tools": list(tools)}
    if command == "schema":
        if argument not in tools:
            raise ValueError("Supply a registered tool name after schema")
        tool = tools[argument]
        return {"success": True, "description": tool.description, "input": tool.inputSchema}
    if command not in tools:
        raise ValueError(f"Unknown tool: {command}")

    if argument == "-":
        argument = sys.stdin.read()
    params = json.loads(argument) if argument is not None else {}
    if not isinstance(params, dict):
        raise ValueError("Tool arguments must be a JSON object")
    unknown = params.keys() - tools[command].inputSchema["properties"].keys()
    if unknown:
        raise ValueError(f"Unknown arguments: {', '.join(sorted(unknown))}")

    result = await mcp.call_tool(command, params)
    if isinstance(result, tuple):
        return result[1]
    if isinstance(result, dict):
        return result
    # Older MCP 1.x releases encode dictionary results as text.
    return json.loads(result[0].text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", help="list, schema, or a registered tool name")
    parser.add_argument("argument", nargs="?", help="tool name for schema, JSON object, or - for stdin")
    args = parser.parse_args(argv)
    try:
        result = asyncio.run(run(args.command, args.argument))
    except (ValueError, ToolError) as exc:
        result = {"success": False, "error": str(exc)}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
