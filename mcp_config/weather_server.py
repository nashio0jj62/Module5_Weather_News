from mcp.server.fastmcp import FastMCP
from mcp_config.services import weather

mcp = FastMCP("open-meteo")

@mcp.tool()
def get_weather(city: str, day: str = "current") -> dict:
    """Local weather for current, today, tomorrow, current_and_tomorrow or today_and_tomorrow."""
    return weather(city, day)

if __name__ == "__main__":
    mcp.run(transport="stdio")
