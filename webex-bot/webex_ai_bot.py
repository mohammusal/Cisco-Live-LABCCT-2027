"""Read-only Webex bot for Cisco Live LABCCT-2168: ask about your Contact Center from the Webex App."""
import asyncio
import json
import os
import sys
import threading
import warnings
from pathlib import Path

import requests
from dotenv import dotenv_values
from langchain.agents import create_agent
warnings.filterwarnings("ignore")  # These two lines keep the terminal easy to read.
os.environ["FASTMCP_LOG_LEVEL"] = "CRITICAL"
from langchain.mcp import MCPAdapter
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver
from webex_bot.models.command import Command
from webex_bot.webex_bot import WebexBot
from webex_bot.websockets.webex_websocket_client import DEVICE_DATA

# This is for your settings: the .env file next to this script, and the one from Lab 3.
def setting(file: Path, name: str) -> str:
    return (dotenv_values(file).get(name) or "").strip() or sys.exit(f"{name} is missing. Add it to {file}")
BOT_ENV = Path(__file__).with_name(".env")
BOT_TOKEN, OPENAI_KEY, OPENAI_MODEL = (setting(BOT_ENV, n) for n in ("BOT_TOKEN", "OPENAI_API_KEY", "OPENAI_MODEL"))
WORKSPACE = Path(setting(BOT_ENV, "WORKSPACE_DIR"))
LAB3_ENV, MCP_FILE = WORKSPACE / "Cisco-Live-LABCCT-2027/.env", WORKSPACE / ".vscode/mcp.json"

# This is for safety: the only nine tools the AI model gets. They all look, and none can change anything.
READ_TOOLS = {
    "ops": ("wxcc-contact-center-operation", [
        "wxcc-operations-describe-org", "wxcc-operations-list-config", "wxcc-operations-explain-queue-routing",
        "wxcc-operations-get-agents-by-skill", "wxcc-operations-get-configuration-references"]),
    "wxcc": ("wxcc-contact-center", ["wxcc-view-config"]),
    "custom": ("wxcc-custom-mcp", ["list_skill_profiles", "get_skill_profile", "list_agents"]),
}

# This is for chatting in Webex. It is added after your AGENTS.md rules and your skill.
WEBEX_NOTE = """# Webex App rules (these win over everything above)
- Answer in a few short sentences or a simple list. Never use a table. Use the triage report only if asked to triage.
- You have no files and can only look. Changes are made in VS Code, so never say you changed or sent anything.
- You cannot see calls waiting now, shifts or absences. Say so if asked, and never guess a number.
- If asked who could cover for an agent, list every other agent with their current Skill Profile, or "none". Do not pick
  one. Add that you cannot see who is working, and that a new Skill Profile replaces the agent's current one.
- Hours to cover are the opening hours in Business Hours, not shifts. Always look them up, and give the time zone.
- If a tool fails, say you could not reach WxCC and to check the tokens in .vscode/mcp.json and the Lab 3 .env file."""

# This is for the owner: the bot answers only the person whose token was saved in Lab 3.
def find_owner() -> str:
    token = {"Authorization": f"Bearer {setting(LAB3_ENV, 'ACCESS_TOKEN')}"}
    reply = requests.get("https://webexapis.com/v1/people/me", headers=token, timeout=15)
    return reply.json()["emails"][0] if reply.ok else sys.exit(f"Webex rejected ACCESS_TOKEN. Update it in {LAB3_ENV}")

# This is for the MCP servers: the same three entries VS Code uses, read from .vscode/mcp.json.
def mcp_servers() -> dict:
    try:
        text = MCP_FILE.read_text(encoding="utf-8-sig").replace("${workspaceFolder}", WORKSPACE.as_posix())
        return {short: direct(json.loads(text)["servers"][name]) for short, (name, _) in READ_TOOLS.items()}
    except KeyError as missing:
        sys.exit(f"{missing} is missing. Add it to {MCP_FILE}")
    except (OSError, ValueError, StopIteration):
        sys.exit(f"Could not read {MCP_FILE}. Check that it exists, and remove any comments or extra commas.")

# This is for Cisco's two servers: use their address and token directly, without the mcp-remote helper.
def direct(entry: dict) -> dict:
    args = entry.get("args", [])
    if not any(arg.startswith("mcp-remote") for arg in args):
        return entry
    header, value = args[args.index("--header") + 1].split(":", 1)
    return {"url": next(arg for arg in args if arg.startswith("http")), "headers": {header: value.strip()}}

# This is for the AI agent: model + read tools + your rules and skill + memory of the chat.
async def build_agent(servers: dict):
    adapter = await MCPAdapter({"mcpServers": servers}).__aenter__()
    found, tools = {tool.name: tool for tool in await adapter.list_tools()}, []
    for short, (server, names) in READ_TOOLS.items():
        if missing := [name for name in names if f"{short}_{name}" not in found]:
            raise LookupError(f"{server} did not offer {', '.join(missing)}. Check its entry and token in {MCP_FILE}")
        tools += [found[f"{short}_{name}"] for name in names]
    guides = ["AGENTS.md", ".agents/skills/wxcc-routing-triage/SKILL.md"]
    rules = "\n\n".join([(WORKSPACE / guide).read_text(encoding="utf-8") for guide in guides] + [WEBEX_NOTE])
    model = ChatOpenAI(model=OPENAI_MODEL, api_key=OPENAI_KEY)
    return create_agent(model, tools, system_prompt=rules, checkpointer=InMemorySaver())

# This is for Webex: every message goes to the agent, and its answer goes back to the chat.
class AskAgent(Command):
    chat, loop = 1, asyncio.new_event_loop()
    def pre_execute(self, message, attachment_actions, activity):
        return "Checking..."
    def execute(self, message, attachment_actions, activity):
        try:
            job = self.agent.ainvoke({"messages": [("user", message)]}, {"configurable": {"thread_id": str(self.chat)}})
            return asyncio.run_coroutine_threadsafe(job, self.loop).result(180)["messages"][-1].text[:7000]
        except Exception as error:
            print(f"Could not answer: {type(error).__name__}")
            self.chat += 1  # Starts a clean chat, so one problem does not affect the next question.
            return "I could not get an answer. Check your tokens and the terminal, then ask again."

# This is for starting: connect everything, then wait for messages until you press Ctrl + C.
def main():
    WORKSPACE.is_dir() or sys.exit(f"WORKSPACE_DIR is not a folder: {WORKSPACE}. Correct it in {BOT_ENV}")
    owner, servers = find_owner(), mcp_servers()
    command = AskAgent()
    threading.Thread(target=command.loop.run_forever, daemon=True).start()
    command.agent = asyncio.run_coroutine_threadsafe(build_agent(servers), command.loop).result(120)
    print("Connected: 3 MCP servers, 9 read-only tools")
    DEVICE_DATA["name"] = f"labcct-2168-{owner}"  # Gives each owner their own connection to the shared bot.
    bot = WebexBot(BOT_TOKEN, approved_users=[owner], help_command=command, threads=False, log_level="ERROR")
    print(f"Ready: message {bot.bot_email} in Webex. Answering only {owner}")
    asyncio.set_event_loop(asyncio.new_event_loop())
    bot.run()

if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, LookupError) as stop:
        sys.exit(str(stop) or "Stopped.")
    except Exception as problem:  # Shows only the type, because the full text could contain a token.
        sys.exit(f"Could not start ({type(problem).__name__}). Check your network, and the keys in {BOT_ENV}")
