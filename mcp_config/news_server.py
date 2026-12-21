from mcp.server.fastmcp import FastMCP
from mcp_config.publisher_feeds import add_descriptions
from mcp_config.services import headlines

mcp = FastMCP("google-news-rss")

@mcp.tool()
def get_news(topic: str = "") -> dict:
    """Recent headlines from Google News RSS; use an empty topic for top headlines."""
    result = headlines(topic)
    if result["status"] == "ok":
        add_descriptions(result["items"])
    return result

if __name__ == "__main__":
    mcp.run(transport="stdio")
