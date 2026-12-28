"""One door to the model. Every reply is saved under a fingerprint of the exact request, so a saved run replays with no key.
The spending cap covers everything ever spent by this project, testing included."""
import asyncio, fcntl, hashlib, json, os, sys, time
from pathlib import Path

from anthropic import APIStatusError, AsyncAnthropic
from dotenv import load_dotenv

HERE = Path(__file__).parent
load_dotenv(HERE / ".env")
CAP = float(os.environ.get("BRIEFGATE_CAP", 2.00))
LEDGER = HERE / "runs/ledger.txt"
REPLIES = HERE / "data/replies"  # the saved run that ships with the repo. Only record.py and evaluate.py write here
PRIVATE = HERE / "runs/replies"  # everything a Live run gets back. It can quote a pasted brief, so git ignores it
SAVE_TO = PRIVATE
MODEL = "claude-haiku-5-5"
PRICES = {"claude-haiku-5-5": (0.10, 0.50)}  # dollars per million tokens, prompts up to 100k
LONG = 5  # haiku costs 5x more on prompts over 100k tokens
_client = None


class OverBudget(Exception): pass
class NotSaved(Exception): pass
class NoKey(Exception): pass


def has_key():
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def _entries(f):
    return sum(float(x) for x in f.read().split())


def spent():
    return _entries(LEDGER.open()) if LEDGER.exists() else 0.0


def _record(amount, check=False):
    """One locked ledger for every process. With check=True, refuses an amount that would pass the cap."""
    LEDGER.parent.mkdir(mode=0o700, exist_ok=True)
    with LEDGER.open("a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        so_far = _entries(f)
        if check and so_far + amount > CAP:
            raise OverBudget(f"${CAP:.2f} cap reached: ${so_far:.3f} spent or set aside")
        f.write(f"{amount:.8f}\n")


def cost(model, tin, tout):
    i, o = PRICES[model]
    return (tin * i + tout * o) / 1e6 * (LONG if tin > 100_000 else 1)


async def create(model=MODEL, max_tokens=6000, **kw):
    """A raw call that can't go over the cap: the worst case is set aside before the request leaves.
    If a call dies without an answer from the API, its worst case stays on the books."""
    global _client
    if not has_key(): raise NoKey("Live needs ANTHROPIC_API_KEY in .env.")  # checked first, so nothing is set aside for a call that can't happen
    worst = cost(model, len(json.dumps(kw, default=str)) // 2, max_tokens)
    _record(worst, check=True)
    try:
        _client = _client or AsyncAnthropic(max_retries=0)
        for attempt in range(3):
            try:
                r = await _client.messages.create(model=model, max_tokens=max_tokens, **kw); break
            except APIStatusError as e:  # a refused request isn't billed, so trying again is safe
                if attempt == 2 or e.status_code not in (429, 500, 503, 529): raise
                await asyncio.sleep(2 ** attempt * 2)
    except APIStatusError:
        _record(-worst)
        raise
    u = r.usage
    c = cost(model, u.input_tokens + (u.cache_read_input_tokens or 0) + (u.cache_creation_input_tokens or 0), u.output_tokens)
    _record(c - worst)
    return r, c


async def _with_archive_tools(kw, limit=8):
    """The agent picks its own tool calls. The tools live in a separate MCP server process that never sees the API key."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    used, tin, tout, total = [], 0, 0, 0.0
    async with stdio_client(StdioServerParameters(command=sys.executable, args=[str(HERE / "archive_server.py")])) as (r, w), ClientSession(r, w) as mcp:
        await mcp.initialize()
        tools = [dict(name=t.name, description=t.description, input_schema=t.inputSchema) for t in (await mcp.list_tools()).tools]
        for _ in range(limit + 2):
            r, c = await create(tools=tools, **kw)
            tin, tout, total = tin + r.usage.input_tokens, tout + r.usage.output_tokens, total + c
            calls = [b for b in r.content if b.type == "tool_use"]
            if not calls: return r, total, tin, tout, used
            results = []
            for b in calls:
                if len(used) >= limit: text = "Tool limit reached. Give your answer now."
                else:
                    text = "\n".join(x.text for x in (await mcp.call_tool(b.name, b.input)).content if x.type == "text")
                    used.append(dict(name=b.name, input=b.input, result=text[:300]))
                results.append(dict(type="tool_result", tool_use_id=b.id, content=text))
            kw["messages"] = kw["messages"] + [dict(role="assistant", content=r.content), dict(role="user", content=results)]
    raise RuntimeError("the agent never stopped calling tools")


async def ask(playbook, user, Schema, live=False, tools=False):
    """Returns (answer, details, saved?). Details: cost, tokens, milliseconds and any tool calls."""
    system = (HERE / "playbooks" / f"{playbook}.md").read_text()
    parts = [MODEL, system, user, Schema.model_json_schema()] + (["archive tools v1"] if tools else [])
    key = hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:24]
    name = f"{playbook}-{key}.json"
    f = next((d / name for d in (REPLIES, PRIVATE) if (d / name).exists()), None)
    if f and not live:
        d = json.loads(f.read_text())
        return Schema(**d.pop("answer")), d, True
    if not live:
        raise NotSaved("This exact check hasn't been run before. Switch to Live to run it.")
    from anthropic import transform_schema
    kw = dict(system=system, messages=[{"role": "user", "content": user}], output_config={"format": {"type": "json_schema", "schema": transform_schema(Schema)}})
    start, used = time.monotonic(), []
    if tools: r, c, tin, tout, used = await _with_archive_tools(kw)
    else:
        r, c = await create(**kw)
        tin, tout = r.usage.input_tokens, r.usage.output_tokens
    if r.stop_reason != "end_turn":
        raise RuntimeError(f"model stopped early: {r.stop_reason}")
    answer = Schema.model_validate_json([b.text for b in r.content if b.type == "text"][-1])
    d = dict(cost=c, tin=tin, tout=tout, ms=int((time.monotonic() - start) * 1000), tools=used)
    SAVE_TO.mkdir(mode=0o700, parents=True, exist_ok=True)
    (SAVE_TO / name).write_text(json.dumps(d | dict(answer=answer.model_dump()), indent=1))
    return answer, d, False
