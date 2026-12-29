"""Custom WxCC MCP server for Cisco Live LABCCT-2168: view Skill Profiles and reskill agents."""

import os
import sys
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

import httpx
from dotenv import load_dotenv
from mcp.server import MCPServer
from mcp.server.mcpserver import AcceptedElicitation, Elicit, ElicitationResult, Resolve
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel

# This is for your settings: three values from the .env file next to this script.
ENV_FILE = Path(__file__).with_name(".env")
load_dotenv(ENV_FILE, override=True)


def setting(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        sys.exit(f"{name} is missing. Add it to {ENV_FILE}, save the file and start the server again.")
    return value


HEADERS = {"Authorization": f"Bearer {setting('ACCESS_TOKEN')}", "Accept": "application/json"}
ORG_ID = setting("WEBEX_ORG_ID")
ORG_URL = f"{setting('WXCC_CONFIG_API_BASE').rstrip('/')}/organization/{ORG_ID}"

# This is for explaining the most common WxCC errors in plain words.
ERROR_HELP = {
    401: "Webex rejected ACCESS_TOKEN. Copy a fresh Personal Access Token into .env and restart the server.",
    403: "Your account is not allowed to do this in WxCC.",
    404: "WxCC could not find that ID. Copy the full ID from one of the list tools.",
    429: "Too many requests. Wait a moment and try again.",
}

# This is for the server itself. VS Code shows its tools under this name.
mcp = MCPServer("wxcc-custom-mcp", log_level="WARNING")


# This is for every request to WxCC, so errors are handled in one place.
async def wxcc(method: str, path: str, **options) -> dict:
    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=15) as http:
            reply = await http.request(method, f"{ORG_URL}/{path}", **options)
    except (httpx.HTTPError, httpx.InvalidURL) as error:
        raise ToolError(f"Could not reach WxCC ({type(error).__name__}). Check WXCC_CONFIG_API_BASE.") from None
    if reply.is_error:
        help_text = ERROR_HELP.get(reply.status_code, "WxCC could not complete the request.")
        raise ToolError(f"HTTP {reply.status_code}: {help_text} {reply.text[:250]}".strip())
    return reply.json() if reply.content else {}


# This is for reading long lists: it keeps asking until the last page.
async def wxcc_list(path: str) -> list[dict]:
    items, page, pages = [], 0, 1
    while page < pages:
        reply = await wxcc("GET", path, params={"page": page, "pageSize": 100})
        items += reply["data"]
        pages = reply["meta"]["totalPages"]
        page += 1
    return items


# --- Read tools: these only look, they never change anything ---


@mcp.tool()
async def list_skill_profiles() -> list[dict]:
    """List all WxCC Skill Profiles with their id, name and description."""
    profiles = await wxcc_list("v2/skill-profile")
    return [{key: p.get(key) for key in ("id", "name", "description")} for p in profiles]


@mcp.tool()
async def get_skill_profile(skill_profile_id: str) -> dict:
    """Show which skills one WxCC Skill Profile gives to its agents."""
    profile = await wxcc("GET", f"skill-profile/{quote(skill_profile_id, safe='')}")
    # WxCC returns only skill IDs here, so add the names.
    names = {skill["id"]: skill.get("name") for skill in await wxcc_list("v2/skill")}
    for skill in profile.get("activeSkills") or []:
        skill["skillName"] = names.get(skill.get("skillId"))
    return {key: profile.get(key) for key in ("id", "name", "activeSkills", "activeEnumSkills")}


@mcp.tool()
async def list_agents() -> list[dict]:
    """List all Contact Center agents with their id, name, email and current skillProfileId."""
    users = await wxcc_list("v2/user")
    return [
        {"id": u["id"], "name": full_name(u), "email": u.get("email"), "skillProfileId": u.get("skillProfileId")}
        for u in users
        if u.get("contactCenterEnabled", True)
    ]


# --- Write tool: this changes WxCC, so the server asks you first ---


# This is for the confirmation card: one yes/no answer.
class Confirm(BaseModel):
    ok: bool


def full_name(user: dict) -> str:
    return f"{user.get('firstName') or ''} {user.get('lastName') or ''}".strip() or user.get("email") or user["id"]


async def find_agent(user_id: str) -> dict:
    for user in await wxcc_list("v2/user"):
        if user["id"] == user_id:
            return user
    raise ToolError(f"No agent has the ID {user_id}. Copy the full ID from list_agents.")


# This is for writing the question. It runs before reskill_agent, whatever the AI model does.
async def ask_first(user_id: str, skill_profile_id: str) -> Elicit[Confirm]:
    agent = await find_agent(user_id)
    names = {p["id"]: p.get("name") or p["id"] for p in await wxcc_list("v2/skill-profile")}
    if skill_profile_id not in names:
        raise ToolError(f"No Skill Profile has the ID {skill_profile_id}. Copy it from list_skill_profiles.")
    current_id = agent.get("skillProfileId")
    current = names.get(current_id, current_id or "none")
    return Elicit(
        f"Change the Skill Profile of {full_name(agent)} from '{current}' to '{names[skill_profile_id]}'?", Confirm
    )


# This is for the change itself. Only a submitted "yes" gets past the first check.
@mcp.tool()
async def reskill_agent(
    user_id: str,
    skill_profile_id: str,
    answer: Annotated[ElicitationResult[Confirm], Resolve(ask_first)],
) -> dict:
    """Give one agent a different WxCC Skill Profile. The server asks the user to confirm first."""
    if not (isinstance(answer, AcceptedElicitation) and answer.data.ok):
        return {"changed": False, "reason": "The user did not confirm, so nothing was changed in WxCC."}
    agent = await find_agent(user_id)
    change = {"id": user_id, "organizationId": ORG_ID, "version": agent.get("version", 0)}
    await wxcc("PATCH", f"user/{user_id}/reskill", json=change | {"skillProfileId": skill_profile_id})
    return {"changed": True, "agent": full_name(agent), "skillProfileId": skill_profile_id}


# This is for starting the server when VS Code runs this file.
if __name__ == "__main__":
    mcp.run()
