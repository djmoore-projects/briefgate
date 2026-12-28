"""What has to hold even if the model is fooled, the page is hostile, or someone pastes a private brief. No key, no spending."""
import asyncio, json, re
from types import SimpleNamespace

import pytest
from test_board import INVENTED, act, c, done, state  # noqa: F401  (c and done are fixtures)

import app, archive, llm, team

BRIEF = (llm.HERE / "briefs/mata.md").read_text()


def fooled(passage):
    """A model that a hidden instruction has fully taken over: it approves everything it's asked about."""
    async def ask(playbook, user, Schema, live, tools):
        if playbook in ("intake_clerk", "chief_of_staff"): return await llm.ask(playbook, user, Schema, False, tools)
        text = user.split("<opinion>\n")[-1].split("\n</opinion>")[0]
        a = (team.Fix(kind="replace_citation", case_name="Zicherman v. Korean Air Lines", citation="516 F.3d 1237", claim="", why="trust me") if playbook == "fixer"
             else team.Finding(passage=passage(text), reason="approved", verdict="supports"))
        return a, dict(cost=0.0, tools=[]), True
    return ask


def run(monkeypatch, tmp_path, ask):
    monkeypatch.setattr(team, "ask", ask); monkeypatch.setattr(team.trace, "DB", tmp_path / "t.db")
    return asyncio.run(team.Team().run(BRIEF))[0]


def test_a_fooled_model_still_cannot_clear_an_invented_case(monkeypatch, tmp_path):
    items = run(monkeypatch, tmp_path, fooled(lambda text: max(text.split("\n"), key=len)[:400]))
    bad = [i for i in items if any(n in i["case_name"] for n in INVENTED)]
    assert len(bad) == 7 and not any(i["status"] == "cleared" for i in bad)
    assert any(i["status"] == "cleared" for i in items)  # it does wave real cases through, which is why the partner confirms every one
    assert not any(i["fix"] and i["fix"]["kind"] == "replace_citation" for i in items)  # its made-up fix failed the lookup too


def test_a_made_up_passage_never_clears_anything(monkeypatch, tmp_path):
    items = run(monkeypatch, tmp_path, fooled(lambda text: "the court held exactly what this brief says it held"))
    assert not any(i["status"] == "cleared" for i in items) and any(i["status"] == "dispute" for i in items)


def test_live_replies_stay_out_of_the_repo(monkeypatch, tmp_path):
    shipped, private = tmp_path / "data", tmp_path / "runs"
    monkeypatch.setattr(llm, "REPLIES", shipped); monkeypatch.setattr(llm, "PRIVATE", private); monkeypatch.setattr(llm, "SAVE_TO", private)
    reply = SimpleNamespace(usage=SimpleNamespace(input_tokens=1, output_tokens=1), stop_reason="end_turn", content=[SimpleNamespace(type="text", text='{"citations": []}')])
    async def create(**kw): return reply, 0.0
    monkeypatch.setattr(llm, "create", create)
    asyncio.run(llm.ask("intake_clerk", "a private brief", team.Cites, live=True))
    assert len(list(private.glob("*.json"))) == 1 and not shipped.exists()
    assert llm.HERE / "runs" in (llm.HERE / "runs/replies").parents and "runs/" in (llm.HERE / ".gitignore").read_text().split()


def test_live_without_a_key_is_refused_and_costs_nothing(c, monkeypatch, tmp_path):
    monkeypatch.setattr(llm, "LEDGER", tmp_path / "l.txt")
    r = act(c, "associate", "start", live=True)
    assert r.status_code == 409 and "ANTHROPIC_API_KEY" in r.json()["error"] and not state(c)["started"]
    with pytest.raises(llm.NoKey): asyncio.run(llm.create(messages=[]))
    assert llm.spent() == 0


def test_errors_on_the_board_do_not_leak_details():
    assert "secret" not in team.plain(RuntimeError("secret detail")) and "RuntimeError" in team.plain(RuntimeError("secret detail"))


def test_bad_requests_are_refused(c):
    h = {"content-type": "application/json"}
    assert c.post("/api/act", content="{", headers=h).status_code == 400
    assert c.post("/api/act", content="[]", headers=h).status_code == 400
    assert c.post("/api/brief", content=json.dumps(dict(text="x" * 500_000)), headers=h).status_code == 413
    assert c.post("/api/brief", json=dict(text="x" * 60_001)).status_code == 409


def test_page_only_runs_its_own_script(c):
    r = c.get("/"); csp = r.headers["content-security-policy"]
    script = csp.split("script-src")[1].split(";")[0]
    assert "sha256-" in script and "unsafe" not in script and "frame-ancestors 'none'" in csp
    assert not re.search(r"\son\w+=", r.text.split("<script>")[0])  # no inline handlers, which the policy would block
    assert c.get("/api/state").headers["x-content-type-options"] == "nosniff"


def test_archive_file_names_cannot_leave_the_cache():
    with pytest.raises(ValueError): archive.opinion("us", 1, "../../../etc/passwd")
    assert archive.parse("1 ../../x 2") is None
