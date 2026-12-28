"""Fill gaps in the saved run: replays what's saved and calls the model only for what isn't."""
import asyncio
from pathlib import Path
import llm, team

async def ask(playbook, user, Schema, live, tools):
    try: return await llm.ask(playbook, user, Schema, False, tools)
    except llm.NotSaved: print("recording", playbook); return await llm.ask(playbook, user, Schema, True, tools)

llm.SAVE_TO = llm.REPLIES
team.ask = ask
items, _ = asyncio.run(team.Team().run((Path(__file__).parent / "briefs/mata.md").read_text()))
for i in items: print(i["id"], i["status"], i["case_name"], (i["fix"] or {}).get("kind"))
print(f"${llm.spent():.4f} spent of ${llm.CAP}")
