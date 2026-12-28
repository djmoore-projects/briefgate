"""The shared board. One brief at a time, one state for everyone who has the page open. Run: python app.py, then http://127.0.0.1:8770"""
import asyncio, base64, hashlib, json, logging, os, re, time
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import HTMLResponse, JSONResponse
from starlette.routing import Route

import llm
import trace
from team import ORG, Team, fingerprint, plain

HERE = Path(__file__).parent
STATE = HERE / "runs/state.json"
SAMPLE = HERE / "briefs/mata.md"
EARN = 20  # confirmed results in a row before the partner can switch to spot checks
ROLES = {"associate", "paralegal", "partner"}
MAX_BODY = 400_000  # bytes. A brief is capped at 60,000 characters
S, TASKS = {}, set()


class No(Exception): pass


def fresh(brief=None, title=None, live=False):
    return dict(v=S.get("v", 0) + 1, run=time.strftime("%Y%m%d-%H%M%S"), title=title or "Mata v. Avianca, Inc.", brief=brief or SAMPLE.read_text(), live=live, running=False, started=False, goal="",
                missed=[], items=[], log=[], doing={}, cost=0.0, signed=None, trust=S.get("trust") or dict(confirmed=0, overruled=0, level=1))


def save():
    S["v"] += 1
    STATE.parent.mkdir(mode=0o700, exist_ok=True)
    STATE.write_text(json.dumps(S))


def log(who, item, text, kind="say"):
    S["log"].append(dict(t=time.strftime("%-I:%M:%S %p"), who=who, item=item, text=text, kind=kind))
    if kind == "start": S["doing"][who] = dict(item=item, text=text)
    else: S["doing"].pop(who, None)
    save()


def owner(it):
    """Whose turn it is. None means the item is closed."""
    if it.get("resolution"): return None
    st = it["status"]
    if st in ("queued", "working"): return "agents"
    if st == "cleared":
        if it.get("confirmed") == fingerprint(it): return None
        return "partner" if S["trust"]["level"] == 1 or it["id"] % 5 == 1 else None
    return dict(problem="associate", needs_live="associate", cant_verify="paralegal", dispute="partner")[st]


def blockers():
    out = []
    if not S["started"] or S["running"]: out.append("The team hasn't finished checking.")
    for m in S["missed"]: out.append(f"{m} is in the brief, but the Intake Clerk never listed it.")
    for it in S["items"]:
        o = owner(it)
        if o: out.append(f"#{it['id']} {it['case_name']}: waiting on the {o}.")
        elif it["status"] == "cleared" and it.get("verified_for") != fingerprint(it): out.append(f"#{it['id']} {it['case_name']}: the text changed after it was checked.")
    return out


def spawn(coro):
    t = asyncio.create_task(coro); TASKS.add(t); t.add_done_callback(TASKS.discard)


def team():
    return Team(log, S["live"], 0 if S["live"] else float(os.environ.get("BRIEFGATE_PAUSE", 0.8)), S["run"])


async def full_run():
    t = team()
    def ready(items, goal): S.update(items=items, goal=goal); save()
    try:
        _, S["missed"] = await t.run(S["brief"], ready)
    except Exception as e:
        logging.getLogger("briefgate").error("run stopped", exc_info=e)
        log("chief", None, f"The run stopped: {plain(e)}", "person"); S["started"] = bool(S["items"])
        for it in S["items"]:
            if it["status"] in ("queued", "working"): it.update(status="cant_verify", stage="The run stopped before this was checked.")
    S["cost"] += t.cost; S["running"] = False; S["doing"] = {}; save()


async def recheck(it):
    t = team()
    await t.check(it)
    S["cost"] += t.cost; S["running"] = False; S["doing"] = {}; save()


def act(d):
    role, kind, note = d.get("role"), d.get("kind"), str(d.get("note") or "").strip()[:600]
    if role not in ROLES: raise No("Pick who you are first.")
    def need(*who):
        if role not in who: raise No(f"Only the {' or '.join(who)} can do that.")
    def person(item, text): log(role, item, text, "human")
    if S["running"]: raise No("The team is still working. Wait for it to finish.")

    def key():
        if d.get("live") and not llm.has_key(): raise No("Live needs ANTHROPIC_API_KEY in .env. The saved run works without one.")

    if kind == "start":
        key()
        S.update(run=time.strftime("%Y%m%d-%H%M%S"), running=True, started=True, live=bool(d.get("live")), log=[], items=[], missed=[], doing={}, cost=0.0, signed=None)
        person(None, "Started the check"); return spawn(full_run())
    if kind == "signoff":
        need("partner")
        if b := blockers():
            person(None, f"Tried to sign off. Refused: {len(b)} still open"); raise No("Can't sign off yet.", b)
        S["signed"] = time.strftime("%b %-d, %-I:%M %p"); return person(None, "Signed off on the citations")
    if kind == "level":
        need("partner")
        if d.get("level") == 2 and (S["trust"]["confirmed"] < EARN or S["trust"]["overruled"]): raise No(f"Spot checks unlock after {EARN} confirmed results with 0 overruled.")
        S["trust"]["level"] = 2 if d.get("level") == 2 else 1; S["signed"] = None
        return person(None, "Switched to spot checks" if S["trust"]["level"] == 2 else "Switched to confirming everything")

    it = next((i for i in S["items"] if i["id"] == d.get("id")), None)
    if not it: raise No("That citation isn't on the board.")
    n = it["id"]
    if it["status"] in ("queued", "working"): raise No("The team hasn't checked this one yet.")

    def again(why):
        it.update(watch_for="", confirmed=None, resolution=None); S["signed"] = None; S["running"] = True; S["live"] = bool(d.get("live"))
        person(n, why); spawn(recheck(it))
    def close(action, text):
        it["resolution"] = dict(by=role, action=action, note=note); S["signed"] = None; person(n, text + (f": {note}" if note else ""))

    if kind == "accept_fix":
        need("associate"); f = it.get("fix")
        if f and f["kind"] != "remove": key()
        if owner(it) != "associate" or not f: raise No("There's no suggestion to accept.")
        if f["kind"] == "remove": return close("removed", "Removed the citation")
        if f["kind"] == "replace_citation": it.update(case_name=f["case_name"], citation=f["citation"], quote="")
        else: it.update(claim=f["claim"], quote="")
        return again("Took the suggestion. The old check no longer counts, so it goes back to the team")
    if kind == "edit":
        need("associate"); key(); claim = str(d.get("claim") or "").strip()[:1500]
        if not claim or claim == it["claim"]: raise No("Change the claim first.")
        it.update(claim=claim, quote="")
        return again("Rewrote the claim. The old check no longer counts, so it goes back to the team")
    if kind == "remove":
        if owner(it) != role: raise No("This one isn't yours to close.")
        return close("removed", "Removed the citation")
    if kind == "found":
        need("paralegal")
        if owner(it) != "paralegal": raise No("This one isn't waiting on the paralegal.")
        if len(note) < 5: raise No("Say where you found it.")
        return close("found by hand", "Found it by hand")
    if kind == "allow":
        need("partner")
        if owner(it) != "partner" or it["status"] != "dispute": raise No("This one isn't waiting on a ruling.")
        if len(note) < 5: raise No("Give a reason. It goes in the record.")
        return close("kept by the partner", "Kept it")
    if kind in ("confirm", "overrule"):
        need("partner")
        if it["status"] != "cleared" or owner(it) != "partner": raise No("This one isn't waiting on a confirmation.")
        if kind == "confirm":
            it["confirmed"] = fingerprint(it); S["trust"]["confirmed"] += 1; return person(n, "Confirmed the team's answer")
        if len(note) < 5: raise No("Say what the team got wrong.")
        S["trust"].update(confirmed=0, overruled=S["trust"]["overruled"] + 1, level=1)
        it.update(status="problem", stage=f"The partner disagreed: {note}", problems=[note], fix=None)
        return person(n, f"Overruled the team: {note}")
    raise No("Unknown action.")


async def state(request):
    if request.query_params.get("v") == str(S["v"]): return JSONResponse({"same": True})
    return JSONResponse(S | dict(items=[i | dict(owner=owner(i)) for i in S["items"]], org=ORG, blockers=blockers(), earn=EARN, spent=llm.spent(), cap=llm.CAP))


async def post(request):
    if request.headers.get("content-type", "").split(";")[0] != "application/json": return JSONResponse({"error": "Send JSON."}, 415)
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY: return JSONResponse({"error": "That's too long."}, 413)
    try: d = json.loads(body)
    except ValueError: d = None
    if not isinstance(d, dict): return JSONResponse({"error": "Send a JSON object."}, 400)
    try:
        if request.url.path == "/api/reset":
            if S["running"] and S["live"]: raise No("A live run is still going. Wait for it to finish.")
            for t in list(TASKS): t.cancel()
            await asyncio.gather(*TASKS, return_exceptions=True)
            S.pop("trust", None); S.update(fresh()); save()
        elif request.url.path == "/api/brief":
            if S["running"]: raise No("The team is still working.")
            text = str(d.get("text") or "").strip()
            if not 200 <= len(text) <= 60_000: raise No("Paste between 200 and 60,000 characters.")
            S.update(fresh(text, str(d.get("title") or "Untitled brief")[:120], True)); save()
        else: act(d); save()
    except No as e:
        return JSONResponse({"error": e.args[0], "list": e.args[1] if len(e.args) > 1 else []}, 409)
    return JSONResponse({"ok": True})


async def playbook(request):
    names = dict(chief="chief_of_staff", intake="intake_clerk", reader="reader", opposing="opposing_counsel", fixer="fixer")
    n = names.get(request.path_params["who"])
    return JSONResponse({"text": (HERE / f"playbooks/{n}.md").read_text() if n else None})


async def traces(request):
    return JSONResponse(trace.by_agent(S["run"]))


async def proof(request):
    f = HERE / "data/eval-results.jsonl"
    return JSONResponse([json.loads(l) for l in f.read_text().splitlines()])


PAGE = (HERE / "app.html").read_text()
SCRIPT = base64.b64encode(hashlib.sha256(re.search(r"<script>(.*?)</script>", PAGE, re.S)[1].encode()).digest()).decode()
HEADERS = {  # only the page's own script can run, and it can only talk to this server
    "Content-Security-Policy": f"default-src 'none'; script-src 'sha256-{SCRIPT}'; connect-src 'self'; style-src 'unsafe-inline' https://fonts.googleapis.com; "
                               "font-src https://fonts.gstatic.com; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"}


class Headers:
    def __init__(self, app): self.app = app

    async def __call__(self, scope, receive, send):
        async def out(m):
            if m["type"] == "http.response.start": m["headers"] = [*m.get("headers", []), *((k.lower().encode(), v.encode()) for k, v in HEADERS.items())]
            await send(m)
        await self.app(scope, receive, out)


@asynccontextmanager
async def life(app):
    old = json.loads(STATE.read_text()) if STATE.exists() else None
    S.clear(); S.update(old if old and not old["running"] else fresh())
    yield

app = Starlette(lifespan=life, middleware=[Middleware(Headers), Middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])], routes=[
    Route("/", lambda r: HTMLResponse(PAGE)), Route("/api/state", state), Route("/api/playbook/{who}", playbook), Route("/api/proof", proof), Route("/api/trace", traces),
    *(Route(p, post, methods=["POST"]) for p in ("/api/act", "/api/reset", "/api/brief"))])

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", 8770)), log_level="warning")
