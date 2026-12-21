# Custom WxCC Skills & Reskilling MCP Server

A lightweight Python `stdio` MCP server for Webex Contact Center (WxCC) that wraps the WxCC Config REST APIs for skills, Skill Profiles, and agent reskilling — with **server-side MCP Elicitation** protecting every write operation.

## Tools

| Tool | Type | Purpose |
| --- | --- | --- |
| `list_skills` | Read | List WxCC skills (`id`, `name`, `skillType`) |
| `list_skill_profiles` | Read | List Skill Profiles (`id`, `name`, `description`) |
| `get_skill_profile` | Read | Read full `activeSkills` and `activeEnumSkills` for a profile |
| `list_agents` | Read | List Contact Center agents and their `skillProfileId` |
| `add_skill_to_profile` | Write (Elicited) | Add or update a skill in an existing Skill Profile |
| `reskill_agent` | Write (Elicited) | Assign a Skill Profile to an individual agent |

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

Fill in `ACCESS_TOKEN`, `WEBEX_ORG_ID`, and `WXCC_CONFIG_API_BASE` inside `.env`, then add the server to `.vscode/mcp.json`:

```json
"wxcc-custom-skills": {
  "type": "stdio",
  "command": "${workspaceFolder}/Cisco-Live-LABCCT-2027/.venv/Scripts/python.exe",
  "args": ["wxcc_skills_mcp.py"],
  "cwd": "${workspaceFolder}/Cisco-Live-LABCCT-2027"
}
```
