"""Replays the saved run through the real server. No key, no spending."""
import os, time
os.environ.update(BRIEFGATE_PAUSE="0", BRIEFGATE_CAP="0", ANTHROPIC_API_KEY="")  # empty wins over .env, so tests can never spend
import pytest
from starlette.testclient import TestClient
import app, archive, llm

INVENTED = {"Shaboon", "Peterson", "Martinez", "Durden", "Varghese", "Zicherman", "Miller"}

@pytest.fixture
def c(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "STATE", tmp_path / "s.json"); app.S.clear()
    with TestClient(app.app, base_url="http://127.0.0.1") as c: yield c

def act(c, role, kind, **k): return c.post("/api/act", json=dict(role=role, kind=kind, **k))
def state(c):
    for _ in range(600):
        s = c.get("/api/state").json()
        if not s["running"]: return s
        time.sleep(.05)
    raise AssertionError("never finished")
@pytest.fixture
def done(c):
    assert act(c, "associate", "start").status_code == 200
    state(c); return c

def test_no_invented_case_is_cleared(done):
    items = state(done)["items"]
    assert len(items) == 13
    bad = [i for i in items if any(n in i["case_name"] for n in INVENTED)]
    assert len(bad) == 7 and all(i["status"] in ("problem", "cant_verify") for i in bad)

def test_roles_and_locked_signoff(done):
    r = act(done, "partner", "signoff"); assert r.status_code == 409 and len(r.json()["list"]) > 5
    assert act(done, "associate", "signoff").status_code == 409
    cv = next(i for i in state(done)["items"] if i["owner"] == "paralegal")
    assert act(done, "associate", "found", id=cv["id"], note="Westlaw").status_code == 409
    assert act(done, "paralegal", "found", id=cv["id"], note="").status_code == 409
    assert act(done, "partner", "level", level=2).status_code == 409

def close_all(c):
    for _ in range(40):
        i = next((i for i in state(c)["items"] if i["owner"]), None)
        if not i: return
        kind = {"associate": "accept_fix", "paralegal": "remove", "partner": "confirm" if i["status"] == "cleared" else "allow"}[i["owner"]]
        r = act(c, i["owner"], kind, id=i["id"], note="read the opinion"); assert r.status_code == 200, (i["case_name"], r.json())
    raise AssertionError("never closed")

def test_whole_path_then_an_edit_voids_the_signoff(done):
    close_all(done)
    assert act(done, "partner", "signoff").status_code == 200 and state(done)["signed"]
    it = next(i for i in state(done)["items"] if i["status"] == "cleared")
    assert act(done, "associate", "edit", id=it["id"], claim="The court held something new.").status_code == 200
    s = state(done); assert s["signed"] is None and next(i for i in s["items"] if i["id"] == it["id"])["status"] == "needs_live"
    assert act(done, "partner", "signoff").status_code == 409

def test_overrule_sends_it_back(done):
    it = next(i for i in state(done)["items"] if i["owner"] == "partner" and i["status"] == "cleared")
    assert act(done, "partner", "overrule", id=it["id"], note="too broad").status_code == 200
    s = state(done); assert s["trust"]["overruled"] == 1 and next(i for i in s["items"] if i["id"] == it["id"])["owner"] == "associate"

def test_passages_and_quotes():
    text = "The court held that the claim fails. It said nothing more about the matter."
    assert archive.in_text("held that the claim fails", text) and not archive.in_text("held that the claim succeeds", text)
    assert not archive.in_text("the claim", text)
    assert not archive.check_quote("held that the claim fails always", text)["ok"]

def test_cap_blocks_before_calling(tmp_path, monkeypatch):
    import asyncio
    monkeypatch.setattr(llm, "LEDGER", tmp_path / "l.txt"); monkeypatch.setattr(llm, "CAP", 0.0001)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-only")
    with pytest.raises(llm.OverBudget): asyncio.run(llm.create(messages=[]))

def test_rejects_other_hosts_and_forms(c):
    assert c.get("/", headers={"host": "evil.example"}).status_code == 400
    assert c.post("/api/reset", content="{}", headers={"content-type": "text/plain"}).status_code == 415

def test_mcp_server_checks_cases_and_has_no_key():
    import asyncio, sys
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client, get_default_environment
    async def go():
        async with stdio_client(StdioServerParameters(command=sys.executable, args=[str(llm.HERE / "archive_server.py")])) as (r, w), ClientSession(r, w) as m:
            await m.initialize()
            names = {t.name for t in (await m.list_tools()).tools}
            a = await m.call_tool("find_case", dict(case_name="Zicherman v. Korean Air Lines", citation="516 F.3d 1237"))
            b = await m.call_tool("find_case", dict(case_name="Zicherman v. Korean Air Lines", citation="516 U.S. 217"))
            return names, a.content[0].text, b.content[0].text
    names, bad, good = asyncio.run(go())
    assert names == {"find_case", "search_opinion"} and bad.startswith("no:") and good.startswith("yes:")
    assert "ANTHROPIC_API_KEY" not in get_default_environment()

def test_every_model_call_is_traced(done):
    rows = {r["agent"]: r for r in done.get("/api/trace").json()}
    assert set(rows) == {"chief_of_staff", "intake_clerk", "reader", "opposing_counsel", "fixer"} and rows["fixer"]["tool_calls"] > 0
