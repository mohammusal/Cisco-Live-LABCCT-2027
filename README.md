# Custom WxCC MCP Server

A small MCP server for Webex Contact Center (WxCC), used in Lab 3 of Cisco Live LABCCT-2168. It adds what the official WxCC MCP servers cannot do yet: see which agents hold which Skill Profile, and assign a new one. Before any change, the server itself asks you to confirm.

## Tools

| Tool | Type | Purpose |
| --- | --- | --- |
| `list_skill_profiles` | Read | List all Skill Profiles |
| `get_skill_profile` | Read | Show which skills one Skill Profile gives |
| `list_agents` | Read | List agents and their current Skill Profile |
| `reskill_agent` | Write, asks first | Give one agent a different Skill Profile |

## Quick Start

```powershell
git clone https://github.com/mohammusal/Cisco-Live-LABCCT-2027.git
cd Cisco-Live-LABCCT-2027
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

*(macOS / Linux: `source .venv/bin/activate` and `cp .env.example .env`.)*

Fill in `ACCESS_TOKEN`, `WEBEX_ORG_ID` and `WXCC_CONFIG_API_BASE` in `.env`, then add the server to `.vscode/mcp.json`:

```json
"wxcc-custom-mcp": {
  "type": "stdio",
  "command": "${workspaceFolder}/Cisco-Live-LABCCT-2027/.venv/Scripts/python.exe",
  "args": ["custom_mcp_server.py"],
  "cwd": "${workspaceFolder}/Cisco-Live-LABCCT-2027"
}
```

*(macOS / Linux: use `.venv/bin/python` in `command`.)*
