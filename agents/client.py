"""Call both tools through real MCP stdio sessions, not direct imports."""
import asyncio
import json
import logging
import os
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
logger = logging.getLogger(__name__)
TOOLS = {"weather":("mcp_config.weather_server","get_weather"),
         "news":("mcp_config.news_server","get_news")}


async def call_tool(kind, args):
    module, tool = TOOLS[kind]
    # MCP subprocesses use a minimal environment. Preserve only the network
    # and certificate configuration needed for HTTPS in managed environments.
    network_env = {k: v for k, v in os.environ.items()
                   if k.upper() in {"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
                                    "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE"}}
    config = StdioServerParameters(command=sys.executable, args=["-m",module],
                                   cwd=str(ROOT), env=network_env)
    async with stdio_client(config) as (read, write):
        async with ClientSession(read, write) as session:
            server = await session.initialize()
            logger.info("MCP stdio | %s | %s", server.serverInfo.name, tool)
            result = await session.call_tool(tool, args)
            if result.isError:
                detail = next((block.text for block in result.content if block.type == "text"), "Tool error")
                logger.warning("%s failed: %s", tool, detail)
                return {"status":"unavailable"}
            structured = getattr(result, "structuredContent", None)
            if isinstance(structured, dict):
                return structured.get("result", structured)
            for block in result.content:
                if block.type == "text":
                    payload = json.loads(block.text)
                    if isinstance(payload, dict):
                        return payload.get("result", payload)
    return {"status":"unavailable"}


async def execute(requests, dispatch=call_tool):
    async def one(kind, args):
        try:
            result = await asyncio.wait_for(dispatch(kind, args), timeout=22)
        except Exception as exc:
            logger.warning("%s MCP request failed: %r", kind, exc)
            result = {"status":"unavailable"}
        return kind, result
    return dict(await asyncio.gather(*(one(kind,args) for kind,args in requests.items())))
