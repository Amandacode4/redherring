# RedHerring

RedHerring reads an Indian company's IPO prospectus and every earnings call since, then shows you what it hid, what it promised, and whether its words match what insiders are doing.

An MCP server — work in progress. See [PLAN.md](PLAN.md).

## Dev
- Install: `uv sync`
- Tests: `uv run pytest`
- Run server (stdio): `uv run redherring`

*Not investment advice.*

## Connect to Claude (Claude Desktop, local stdio)
1. `uv sync` in this repo.
2. Open Claude Desktop → Settings → Developer → Edit Config, and add under `"mcpServers"`
   (keep the rest of the file as is):
   ```json
   "mcpServers": {
     "redherring": {
       "command": "/Users/<you>/.local/bin/uv",
       "args": ["--directory", "/absolute/path/to/redherring", "run", "redherring"]
     }
   }
   ```
   Use the absolute path to `uv` (`which uv`) — Claude Desktop doesn't load your shell PATH.
3. Restart Claude Desktop. The 8 RedHerring tools should appear in the tools menu.
