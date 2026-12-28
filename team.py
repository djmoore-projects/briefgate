"""The workforce: 1 chief of staff, 3 managers, 6 workers. AI does the reading and writing. Managers are rules in code that accept work or send it back.
Three LangGraph graphs: the brief, one citation, and the Reader against Opposing Counsel. The branches between steps are the managers' decisions."""
import asyncio, hashlib, json, logging, re
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send
from pydantic import BaseModel

import archive
import trace
from llm import NoKey, NotSaved, OverBudget, ask

Verdict = Literal["supports", "does_not_support", "unclear"]
class Cite(BaseModel): case_name: str; citation: str; claim: str; quote: str
class Cites(BaseModel): citations: list[Cite]
class Assignment(BaseModel): id: int; priority: int; watch_for: str
class Plan(BaseModel): goal: str; assignments: list[Assignment]
class Finding(BaseModel): passage: str; reason: str; verdict: Verdict
class Fix(BaseModel): kind: Literal["replace_citation", "reword", "remove"]; case_name: str; citation: str; claim: str; why: str

ORG = [  # name, title, kind, reports to
    ("chief", "Chief of Staff", "AI", None),
    ("m_auth", "Authorities Manager", "rules", "chief"), ("m_sub", "Substance Manager", "rules", "chief"), ("m_fix", "Repairs Manager", "rules", "chief"),
    ("intake", "Intake Clerk", "AI", "m_auth"), ("librarian", "Librarian", "code", "m_auth"),
    ("quotes", "Quote Checker", "code", "m_sub"), ("reader", "Reader", "AI", "m_sub"), ("opposing", "Opposing Counsel", "AI", "m_sub"),
    ("fixer", "Fixer", "AI", "m_fix")]


def fingerprint(it):
    return hashlib.sha256(json.dumps([it["case_name"], it["citation"], it["claim"], it["quote"]]).encode()).hexdigest()[:16]


def plain(e):
    return str(e) if isinstance(e, (NoKey, NotSaved, OverBudget)) else f"{type(e).__name__}. The details are in the server log."


class OneCitation(TypedDict, total=False): it: dict; text: Any; fix: dict; why: Any
class Debate(TypedDict, total=False): item: Any; text: str; base: str; op: str; reader: Any; opposing: Any; out: dict
class Brief(TypedDict, total=False): brief: str; items: list; missed: list; it: dict


class Team:
    def __init__(self, log=lambda *a, **k: None, live=False, pause=0, run_id="eval"):
        self.log, self.live, self.pause, self.run_id, self.cost = log, live, pause, run_id, 0.0
        self.sem = asyncio.Semaphore(4)
        self.debate, self.citation = self._debate_graph(), self._citation_graph()

    async def work(self, who, item, text):
        self.log(who, item, text, "start")
        await asyncio.sleep(self.pause)

    async def ask(self, playbook, user, Schema, item=None, tools=False):
        a, d, saved = await ask(playbook, user, Schema, self.live, tools)
        self.cost += d["cost"]
        trace.add(self.run_id, item, playbook, d, saved)
        for t in d.get("tools", []):
            self.log("fixer", item, f"Used {t['name']} on {t['input'].get('citation', '')}: {t['result'][:140]}", "say")
        return a

    # ---- intake and plan
    async def intake(self, brief):
        await self.work("intake", None, "Listing every case the brief cites")
        note = ""
        for attempt in (1, 2):
            got = (await self.ask("intake_clerk", f"<brief>\n{brief}\n</brief>{note}", Cites)).citations
            self.log("intake", None, f"Listed {len(got)} citations", "say")
            flat = re.sub(r"\s+", " ", brief)
            invented = [c.citation for c in got if re.sub(r"\s+", " ", c.citation) not in flat]
            have = {m.group(0) for c in got for rx in (archive.BOOK, archive.OTHER) for m in rx.finditer(c.citation)}
            missed = sorted({m.group(0) for rx in (archive.BOOK, archive.OTHER) for m in rx.finditer(flat)} - have)
            if not invented and not missed:
                self.log("m_auth", None, f"Accepted: {len(got)} citations, and code found none missing", "ok"); break
            note = f"\n\nYour last list was sent back. Not in the brief as written: {invented}. In the brief but missing: {missed}."
            self.log("m_auth", None, f"Sent back: {len(invented)} not in the brief, {len(missed)} missing", "back")
        return [dict(id=i, **c.model_dump()) for i, c in enumerate(got, 1) if c.citation not in invented], missed

    async def plan(self, items):
        await self.work("chief", None, "Breaking the brief into assignments")
        p = await self.ask("chief_of_staff", json.dumps([{k: i[k] for k in ("id", "case_name", "citation", "claim")} for i in items], indent=1), Plan)
        by = {a.id: a for a in p.assignments}
        for i in items:  # nothing gets skipped because a plan forgot it
            a = by.get(i["id"])
            i["priority"], i["watch_for"] = (min(3, max(1, a.priority)), a.watch_for) if a else (1, "")
        self.log("chief", None, p.goal, "ok")
        return p.goal

    # ---- substance: a reader, then a separate checker with its own evidence
    async def _finding(self, who, playbook, user, text, item):
        for attempt in (1, 2):
            f = await self.ask(playbook, user, Finding, item)
            if archive.in_text(f.passage, text):
                self.log("m_sub", item, f"Accepted {dict((o[0], o[1]) for o in ORG)[who]}'s passage: it's in the opinion word for word", "ok")
                return f
            self.log("m_sub", item, "Sent back: the passage isn't in the opinion", "back")
            user += f"\n\nYour last answer was sent back. This passage is not in the opinion word for word: {f.passage!r}. Copy one exactly."
        return None

    def _debate_graph(self):
        g = StateGraph(Debate)
        for name in ("reader", "opposing", "second_look", "ruling"): g.add_node(name + "_step", getattr(self, "_" + name))
        g.add_edge(START, "reader_step")
        g.add_conditional_edges("reader_step", lambda s: "opposing_step" if s["reader"] else "ruling_step")
        g.add_conditional_edges("opposing_step", lambda s: "second_look_step" if s["opposing"] and s["opposing"].verdict != s["reader"].verdict else "ruling_step")
        g.add_edge("second_look_step", "ruling_step")
        g.add_edge("ruling_step", END)
        return g.compile()

    def _said(self, who, item, f):
        if f: self.log(who, item, f"{f.verdict.replace('_', ' ')}: {f.reason}", "say")
        return f

    async def _reader(self, s):
        await self.work("reader", s["item"], "Reading the opinion")
        return dict(reader=self._said("reader", s["item"], await self._finding("reader", "reader", s["base"] + s["op"], s["text"], s["item"])))

    async def _opposing(self, s):
        await self.work("opposing", s["item"], "Trying to prove the Reader wrong")
        user = s["base"] + f"<reader_answer>{s['reader'].model_dump_json()}</reader_answer>\n" + s["op"]
        return dict(opposing=self._said("opposing", s["item"], await self._finding("opposing", "opposing_counsel", user, s["text"], s["item"])))

    async def _second_look(self, s):
        self.log("m_sub", s["item"], "They disagree. Reader gets one second look", "back")
        await self.work("reader", s["item"], "Second look at the disagreement")
        user = s["base"] + f"<another_checker_disagrees>{s['opposing'].model_dump_json()}</another_checker_disagrees>\n" + s["op"]
        return dict(reader=self._said("reader", s["item"], await self._finding("reader", "reader", user, s["text"], s["item"])) or s["reader"])

    async def _ruling(self, s):
        r, o = s.get("reader"), s.get("opposing")
        if not r or not o:
            return dict(out=dict(outcome="dispute", why=f"{'Opposing Counsel' if r else 'The Reader'} couldn't point to a real passage twice.", reader=r and r.model_dump(), opposing=None))
        same = r.verdict == o.verdict
        out = r.verdict if same and r.verdict != "unclear" else "dispute"
        why = r.reason if out != "dispute" else ("Both checkers say only part of the claim holds up." if same else "The two checkers still disagree.")
        return dict(out=dict(outcome=out, why=why, reader=r.model_dump(), opposing=o.model_dump()))

    async def judge(self, claim, text, item=None, watch_for=""):
        """Returns dict(outcome, why, reader, opposing). Any outcome the two don't agree on goes to a person."""
        base = f"<claim>{claim}</claim>\n" + (f"<note_from_chief_of_staff>{watch_for}</note_from_chief_of_staff>\n" if watch_for else "")
        return (await self.debate.ainvoke(dict(item=item, text=text, base=base, op=f"<opinion>\n{text}\n</opinion>")))["out"]

    # ---- one citation, start to finish
    async def check(self, it):
        async with self.sem:
            it.update(status="working", stage="Checking", problems=[], evidence=None, fix=None, resolution=None)
            n = it["id"]
            try:
                await self.citation.ainvoke(dict(it=it))
            except NotSaved as e:
                it.update(status="needs_live", stage=str(e)); self.log("chief", n, str(e), "person")
            except Exception as e:  # details go to the server log. The shared board gets a plain sentence
                logging.getLogger("briefgate").error("citation %s stopped", n, exc_info=e)
                it.update(status="cant_verify", stage=f"Stopped: {plain(e)}"); self.log("chief", n, f"Stopped and sent to a person: {type(e).__name__}", "person")
            it["verified_for"] = fingerprint(it)

    def _citation_graph(self):
        g = StateGraph(OneCitation)
        for name in ("librarian", "quotes", "substance", "fixer", "test_fix"): g.add_node(name, getattr(self, "_" + name))
        g.add_edge(START, "librarian")
        g.add_conditional_edges("librarian", lambda s: END if s["it"]["status"] == "cant_verify" else "fixer" if s["it"]["problems"] else "quotes" if s["it"]["quote"] else "substance")
        g.add_edge("quotes", "substance")
        g.add_conditional_edges("substance", lambda s: "fixer" if s["it"]["problems"] else END)
        g.add_edge("fixer", "test_fix")
        g.add_edge("test_fix", END)
        return g.compile()

    async def _librarian(self, s):
        it, n = s["it"], s["it"]["id"]
        await self.work("librarian", n, f"Looking up {it['citation']}")
        found = it["lookup"] = await asyncio.to_thread(archive.lookup, it["case_name"], it["citation"])
        self.log("librarian", n, found["why"], "say")
        if found["found"] == "cant_verify":
            it.update(status="cant_verify", stage=found["why"]); self.log("m_auth", n, "Can't verify. Sent to the paralegal", "person"); return {}
        if found["found"] == "no":
            it["problems"].append(found["why"]); self.log("m_auth", n, "Failed: the case isn't at that citation", "back"); return dict(text=None)
        self.log("m_auth", n, "Accepted: right case, right page", "ok")
        return dict(text=await asyncio.to_thread(archive.opinion, *found["ref"]))

    async def _quotes(self, s):
        it, n = s["it"], s["it"]["id"]
        await self.work("quotes", n, "Comparing the quote with the opinion")
        q = archive.check_quote(it["quote"], s["text"])
        self.log("quotes", n, q["why"], "say")
        if not q["ok"]: it["problems"].append(q["why"]); it["nearest"] = q.get("nearest")
        return {}

    async def _substance(self, s):
        it, n = s["it"], s["it"]["id"]
        j = it["evidence"] = await self.judge(it["claim"], s["text"], n, it.get("watch_for", ""))
        if j["outcome"] == "dispute":
            it.update(status="dispute", stage=j["why"]); self.log("m_sub", n, "Sent to the partner to decide", "person")
        if j["outcome"] == "does_not_support": it["problems"].append(j["why"])
        if not it["problems"] and j["outcome"] == "supports":
            it.update(status="cleared", stage=j["why"]); self.log("m_sub", n, "Cleared: both checkers agree", "ok")
        return {}

    async def _fixer(self, s):
        it, n = s["it"], s["it"]["id"]
        if it["status"] != "dispute": it.update(status="problem", stage=it["problems"][0])
        await self.work("fixer", n, "Searching the archive for a repair")
        ev = (it.get("evidence") or {}).get("opposing") or {}
        f = await self.ask("fixer", json.dumps(dict(case_name=it["case_name"], citation=it["citation"], claim=it["claim"], problems=it["problems"], passage=ev.get("passage", "")), indent=1), Fix, n, tools=True)
        self.log("fixer", n, "Suggested: " + dict(remove="remove it", reword=f"reword to: {f.claim}", replace_citation=f"cite {f.case_name}, {f.citation}")[f.kind], "say")
        return dict(fix=f.model_dump())

    async def _test_fix(self, s):
        """The Repairs Manager puts the suggestion through the same checks as the original."""
        it, n, fix, text, why = s["it"], s["it"]["id"], s["fix"], s.get("text"), None
        if fix["kind"] == "replace_citation":
            l = await asyncio.to_thread(archive.lookup, fix["case_name"], fix["citation"])
            self.log("librarian", n, f"Suggested {fix['citation']}: {l['why']}", "say")
            if l["found"] != "yes": why = f"The suggested citation, {fix['citation']}, failed the same lookup."
            else:
                j = await self.judge(it["claim"], await asyncio.to_thread(archive.opinion, *l["ref"]), n)
                if j["outcome"] != "supports": why = f"{fix['case_name']} is real and is at {fix['citation']}, but it doesn't back up this claim."; fix["tested"] = j
        elif fix["kind"] == "reword":
            if text is None: why = "There's no real opinion behind this citation to reword from."
            elif (await self.judge(fix["claim"], text, n))["outcome"] != "supports": why = "The suggested wording failed the same check."
        if why:
            self.log("m_fix", n, f"Threw out the Fixer's suggestion. {why}", "back")
            fix = dict(kind="remove", why=why + " Remove it, or write the claim again.", tested=fix.get("tested"), case_name="", citation="", claim="")
        else: self.log("m_fix", n, "Accepted: " + dict(remove="remove this citation", reword="the new wording passed the same checks", replace_citation="the new citation passed the same checks")[fix["kind"]], "ok")
        it["fix"] = fix
        self.log("chief", n, "Sent to the associate" if it["status"] != "dispute" else "Waiting on the partner", "person")
        return {}

    # ---- the whole brief: list, plan, then every citation at once
    async def run(self, brief, items_ready=lambda i, g: None):
        async def intake(s):
            items, missed = await self.intake(s["brief"])
            return dict(items=items, missed=missed)
        async def plan(s):
            goal = await self.plan(s["items"])
            for i in s["items"]: i.update(original=i["citation"], original_claim=i["claim"], status="queued", stage="Waiting its turn", problems=[], evidence=None, fix=None, resolution=None)
            items_ready(s["items"], goal)
            return {}
        async def check(s): await self.check(s["it"]); return {}
        async def finish(s): self.log("chief", None, "All assignments are back", "ok"); return {}
        g = StateGraph(Brief)
        g.add_node("intake", intake); g.add_node("plan", plan); g.add_node("check", check); g.add_node("finish", finish)
        g.add_edge(START, "intake"); g.add_edge("intake", "plan"); g.add_edge("check", "finish"); g.add_edge("finish", END)
        g.add_conditional_edges("plan", lambda s: [Send("check", dict(it=i)) for i in sorted(s["items"], key=lambda i: i["priority"])] or "finish", ["check", "finish"])
        out = await g.compile().ainvoke(dict(brief=brief))
        return out["items"], out["missed"]
