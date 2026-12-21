"""Custom WxCC Skills & Reskilling MCP Server (stdio)."""

import logging
import os
import sys
from typing import Annotated

import httpx
from dotenv import load_dotenv
from mcp.server import MCPServer
from mcp.server.mcpserver import (
    AcceptedElicitation,
    CancelledElicitation,
    DeclinedElicitation,
    Elicit,
    ElicitationResult,
    Resolve,
)
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("wxcc-custom-skills")

load_dotenv()

TOKEN = os.environ.get("ACCESS_TOKEN")
ORG_ID = os.environ.get("WEBEX_ORG_ID")
CONFIG_API_BASE = os.environ.get("WXCC_CONFIG_API_BASE", "")

for _name, _value in (
    ("ACCESS_TOKEN", TOKEN),
    ("WEBEX_ORG_ID", ORG_ID),
    ("WXCC_CONFIG_API_BASE", CONFIG_API_BASE),
):
    if not _value:
        sys.exit(f"{_name} is not set. Add it to workspace/.env before starting.")

ORG = f"{CONFIG_API_BASE.rstrip('/')}/organization/{ORG_ID}"
HEADERS = {
    "Authorization": f"Bearer {TOKEN}",
    "Accept": "application/json",
    "Content-Type": "application/json",
}
_READ_ONLY_FIELDS = {"links", "createdTime", "lastUpdatedTime"}

mcp = MCPServer("wxcc-custom-skills")


def _fail(response: httpx.Response) -> dict:
    """Turn an HTTP error into a clear message the model can relay to the user."""
    if response.status_code == 401:
        return {"error": "HTTP 401: Webex rejected ACCESS_TOKEN. Verify it is a fresh REST Personal Access Token."}
    if response.status_code == 403:
        detail = response.text.strip()[:250]
        return {"error": f"HTTP 403: WxCC rejected request (check cjp:config_read / cjp:config_write and admin permissions). {detail}"}
    if response.status_code == 404:
        return {"error": "HTTP 404: Requested WxCC resource ID was not found in this organization."}
    if response.status_code == 429:
        return {"error": "HTTP 429: Rate limited by Webex. Wait a moment and retry."}
    return {"error": f"HTTP {response.status_code}: {response.text}"}


class Confirm(BaseModel):
    ok: bool


# --- Read Tools (cjp:config_read) ---


@mcp.tool()
async def list_skills(limit: int = 100) -> dict:
    """List WxCC skills in this organization, including each skill's id, name, and skillType."""
    async with httpx.AsyncClient(timeout=15) as http:
        r = await http.get(f"{ORG}/v2/skill", headers=HEADERS, params={"pageSize": limit})
    if r.status_code != 200:
        return _fail(r)
    skills = [
        {
            "id": s.get("id"),
            "name": s.get("name"),
            "skillType": s.get("skillType"),
            "active": s.get("active"),
        }
        for s in r.json().get("data", [])
    ]
    return {"count": len(skills), "skills": skills}


@mcp.tool()
async def list_skill_profiles(limit: int = 100) -> dict:
    """List WxCC skill profiles (id, name, description). Use get_skill_profile to inspect skills inside one."""
    async with httpx.AsyncClient(timeout=15) as http:
        r = await http.get(f"{ORG}/v2/skill-profile", headers=HEADERS, params={"pageSize": limit})
    if r.status_code != 200:
        return _fail(r)
    profiles = [
        {"id": p.get("id"), "name": p.get("name"), "description": p.get("description")}
        for p in r.json().get("data", [])
    ]
    return {"count": len(profiles), "skill_profiles": profiles}


@mcp.tool()
async def get_skill_profile(profile_id: str) -> dict:
    """Get a single WxCC skill profile by id, including its full activeSkills and activeEnumSkills lists."""
    async with httpx.AsyncClient(timeout=15) as http:
        r = await http.get(f"{ORG}/skill-profile/{profile_id}", headers=HEADERS)
    if r.status_code != 200:
        return _fail(r)
    p = r.json()
    return {
        "id": p.get("id"),
        "name": p.get("name"),
        "description": p.get("description"),
        "activeSkills": p.get("activeSkills", []),
        "activeEnumSkills": p.get("activeEnumSkills", []),
    }


@mcp.tool()
async def list_agents(limit: int = 100) -> dict:
    """List Contact Center users (agents) and their currently assigned skillProfileId."""
    async with httpx.AsyncClient(timeout=15) as http:
        r = await http.get(f"{ORG}/v2/user", headers=HEADERS, params={"pageSize": limit})
    if r.status_code != 200:
        return _fail(r)
    agents = [
        {
            "id": u.get("id"),
            "name": f"{u.get('firstName', '')} {u.get('lastName', '')}".strip() or u.get("email"),
            "email": u.get("email"),
            "contactCenterEnabled": u.get("contactCenterEnabled"),
            "skillProfileId": u.get("skillProfileId"),
        }
        for u in r.json().get("data", [])
        if u.get("contactCenterEnabled", True)
    ]
    return {"count": len(agents), "agents": agents}


async def _get_user(http: httpx.AsyncClient, user_id: str) -> tuple[dict | None, httpx.Response]:
    """Fetch a WxCC user by id, falling back to /v2/user if v1 /user/{id} is unauthorized."""
    r = await http.get(f"{ORG}/user/{user_id}", headers=HEADERS)
    if r.status_code == 200:
        return r.json(), r
    r2 = await http.get(f"{ORG}/v2/user", headers=HEADERS, params={"pageSize": 100})
    if r2.status_code == 200:
        for u in r2.json().get("data", []):
            if u.get("id") == user_id:
                return u, r2
    return None, r


# --- Server-Side Elicitation Resolvers ---


async def confirm_add_skill(
    profile_id: str,
    skill_id: str,
    proficiency_value: int | None = None,
    boolean_value: bool | None = None,
) -> Elicit[Confirm]:
    profile_label, skill_label = profile_id, skill_id
    try:
        async with httpx.AsyncClient(timeout=10) as http:
            pr = await http.get(f"{ORG}/skill-profile/{profile_id}", headers=HEADERS)
            if pr.status_code == 200 and pr.json().get("name"):
                profile_label = f"{pr.json()['name']} ({profile_id[:8]}...)"
            sr = await http.get(f"{ORG}/skill/{skill_id}", headers=HEADERS)
            if sr.status_code == 200 and sr.json().get("name"):
                skill_label = f"{sr.json()['name']} ({skill_id[:8]}...)"
    except Exception:
        log.debug("Name lookup failed during elicitation; falling back to IDs.")
    val = f"proficiency={proficiency_value}" if proficiency_value is not None else f"boolean={boolean_value}"
    return Elicit(
        f"Add skill '{skill_label}' ({val}) to Skill Profile '{profile_label}'? "
        "This affects all agents assigned to this profile.",
        Confirm,
    )


async def confirm_reskill_agent(user_id: str, skill_profile_id: str) -> Elicit[Confirm]:
    agent_label, profile_label = user_id, skill_profile_id
    try:
        async with httpx.AsyncClient(timeout=10) as http:
            u, _ = await _get_user(http, user_id)
            if u:
                name = f"{u.get('firstName', '')} {u.get('lastName', '')}".strip()
                email = u.get("email")
                agent_label = f"{name} ({email})" if name and email else (email or name or user_id)
            pr = await http.get(f"{ORG}/skill-profile/{skill_profile_id}", headers=HEADERS)
            if pr.status_code == 200 and pr.json().get("name"):
                profile_label = f"{pr.json()['name']} ({skill_profile_id[:8]}...)"
    except Exception:
        log.debug("Name lookup failed during elicitation; falling back to IDs.")
    return Elicit(
        f"Assign Skill Profile '{profile_label}' to agent '{agent_label}'?",
        Confirm,
    )


# --- Write Tools (cjp:config_write + Server-Side Elicitation) ---


@mcp.tool()
async def add_skill_to_profile(
    profile_id: str,
    skill_id: str,
    proficiency_value: int | None = None,
    boolean_value: bool | None = None,
    confirm: Annotated[ElicitationResult[Confirm], Resolve(confirm_add_skill)] = None,  # type: ignore[assignment]
) -> dict:
    """Add or update a skill inside an existing WxCC Skill Profile (PUT full replacement).

    Pass `proficiency_value` (0-10) for Proficiency skills or `boolean_value` (true/false) for Boolean skills.
    The server prompts the user via MCP Elicitation before modifying WxCC.
    """
    match confirm:
        case AcceptedElicitation(data=Confirm(ok=True)):
            async with httpx.AsyncClient(timeout=15) as http:
                got = await http.get(f"{ORG}/skill-profile/{profile_id}", headers=HEADERS)
                if got.status_code != 200:
                    return _fail(got)
                profile = got.json()
                for key in _READ_ONLY_FIELDS:
                    profile.pop(key, None)

                active_skills = [
                    s for s in profile.get("activeSkills", []) if s.get("skillId") != skill_id
                ]
                entry: dict = {"skillId": skill_id}
                if proficiency_value is not None:
                    entry["proficiencyValue"] = proficiency_value
                elif boolean_value is not None:
                    entry["booleanValue"] = boolean_value
                else:
                    entry["booleanValue"] = True
                active_skills.append(entry)
                profile["activeSkills"] = active_skills

                r = await http.put(f"{ORG}/skill-profile/{profile_id}", headers=HEADERS, json=profile)
            if r.status_code not in (200, 201, 204):
                return _fail(r)
            return {"updated": True, "profile_id": profile_id, "skill_id": skill_id, "entry": entry}
        case AcceptedElicitation():
            return {"updated": False, "reason": "User declined the skill profile update."}
        case DeclinedElicitation() | CancelledElicitation():
            return {"updated": False, "reason": "Elicitation confirmation was declined or cancelled."}
        case _:
            return {"updated": False, "reason": "Host does not support interactive MCP Elicitation."}


@mcp.tool()
async def reskill_agent(
    user_id: str,
    skill_profile_id: str,
    confirm: Annotated[ElicitationResult[Confirm], Resolve(confirm_reskill_agent)] = None,  # type: ignore[assignment]
) -> dict:
    """Assign a WxCC Skill Profile to an individual agent via PATCH /user/{id}/reskill.

    The server prompts the user via MCP Elicitation before modifying WxCC.
    """
    match confirm:
        case AcceptedElicitation(data=Confirm(ok=True)):
            async with httpx.AsyncClient(timeout=15) as http:
                user_obj, got = await _get_user(http, user_id)
                if not user_obj:
                    return _fail(got)
                payload = {
                    "id": user_id,
                    "organizationId": ORG_ID,
                    "version": user_obj.get("version", 0),
                    "skillProfileId": skill_profile_id,
                }
                r = await http.patch(f"{ORG}/user/{user_id}/reskill", headers=HEADERS, json=payload)
            if r.status_code not in (200, 201, 204):
                return _fail(r)
            return {"reskilled": True, "user_id": user_id, "skill_profile_id": skill_profile_id}
        case AcceptedElicitation():
            return {"reskilled": False, "reason": "User declined the agent reskill."}
        case DeclinedElicitation() | CancelledElicitation():
            return {"reskilled": False, "reason": "Elicitation confirmation was declined or cancelled."}
        case _:
            return {"reskilled": False, "reason": "Host does not support interactive MCP Elicitation."}


if __name__ == "__main__":
    print("wxcc-custom-skills running on stdio -- waiting for a client (Ctrl+C to stop).", file=sys.stderr)
    mcp.run()
