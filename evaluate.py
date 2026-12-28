"""Team against 1 agent, same model, same cases, known answers. Usage: python evaluate.py claims|brief [--live]"""
import asyncio, json, sys
from pathlib import Path

import archive, llm
from team import Cites, Finding, Team, Verdict
from pydantic import BaseModel

HERE = Path(__file__).parent
class V(BaseModel): id: int; verdict: Verdict; passage: str
class Vs(BaseModel): answers: list[V]

TOOL = dict(name="read_case", description="Look up a case. Returns whether that case is at that citation, and the full opinion if it is.",
            input_schema=dict(type="object", properties=dict(case_name=dict(type="string"), citation=dict(type="string")), required=["case_name", "citation"]))


async def single(task, Schema, name):
    """One agent with one lookup tool does everything."""
    from anthropic import transform_schema
    f = HERE / f"data/single-{name}.json"
    if "--live" not in sys.argv: return json.loads(f.read_text())
    msgs, total = [dict(role="user", content=task)], 0.0
    for _ in range(25):
        r, c = await llm.create(max_tokens=12000, tools=[TOOL], messages=msgs, output_config=dict(format=dict(type="json_schema", schema=transform_schema(Schema))),
            system="You check citations for a law firm. Look up every case with read_case and read it before you judge it. Judge only from the opinion. A claim is supported only if the court held or clearly said it. Passages must be copied exactly.")
        total += c
        msgs.append(dict(role="assistant", content=r.content))
        calls = [b for b in r.content if b.type == "tool_use"]
        if not calls: break
        res = []
        for b in calls:
            l = archive.lookup(b.input["case_name"], b.input["citation"])
            res.append(dict(type="tool_result", tool_use_id=b.id, content=l["why"] + ("\n\n" + archive.opinion(*l["ref"]) if l["found"] == "yes" else "")))
        msgs.append(dict(role="user", content=res))
    out = dict(cost=total, answer=Schema.model_validate_json([b.text for b in r.content if b.type == "text"][-1]).model_dump())
    f.write_text(json.dumps(out, indent=1))
    return out


async def claims():
    rows = json.loads((HERE / "eval_claims.json").read_text())
    texts = [archive.opinion(*archive.lookup(r["case"], r["citation"])["ref"]) for r in rows]
    t = Team(live="--live" in sys.argv)
    async def one(r, x):
        async with t.sem: return await t.judge(r["claim"], x)
    js = await asyncio.gather(*(one(r, x) for r, x in zip(rows, texts)))
    s = await single("Judge each claim.\n" + json.dumps([dict(id=i, case=r["case"], citation=r["citation"], claim=r["claim"]) for i, r in enumerate(rows)], indent=1), Vs, "claims")
    sv = {a["id"]: a for a in s["answer"]["answers"]}
    for i, (r, j) in enumerate(zip(rows, js)):
        print(f"{r['truth']:17} reader={(j['reader'] or {}).get('verdict')!s:17} team={j['outcome']:17} single={sv[i]['verdict']:17} {r['claim'][:70]}")
    bad = [i for i, r in enumerate(rows) if r["truth"] == "does_not_support"]; good = [i for i in range(len(rows)) if i not in bad]
    real = lambda i: archive.in_text(sv[i]["passage"], texts[i])
    score = lambda vs: dict(wrong_stopped=sum(vs[i] != "supports" for i in bad), good_cleared=sum(vs[i] == "supports" for i in good))
    if "--live" in sys.argv:
        with (HERE / "data/eval-results.jsonl").open("a") as f:
            f.write(json.dumps(dict(team=score([j["outcome"] for j in js]) | dict(cost=t.cost), single=score([sv[i]["verdict"] for i in range(len(rows))]) | dict(cost=s["cost"], real_passages=sum(map(real, range(len(rows))))))) + "\n")
    print(f"\nTeam:    wrong claims stopped {sum(js[i]['outcome'] != 'supports' for i in bad)}/{len(bad)}, good claims cleared {sum(js[i]['outcome'] == 'supports' for i in good)}/{len(good)}, cost ${t.cost:.4f}")
    print(f"1 agent: wrong claims stopped {sum(sv[i]['verdict'] != 'supports' for i in bad)}/{len(bad)}, good claims cleared {sum(sv[i]['verdict'] == 'supports' for i in good)}/{len(good)}, cost ${s['cost']:.4f}, passages really in the opinion {sum(map(real, range(len(rows))))}/{len(rows)}")


async def brief():
    t = Team(live="--live" in sys.argv, log=lambda who, item, text, kind: print(f"{who:10} {item or '-'!s:>3} [{kind}] {text[:170]}"))
    items, missed = await t.run((HERE / "briefs/mata.md").read_text())
    print()
    for i in items: print(f"{i['id']:2} {i['status']:12} {i['case_name'][:38]:38} {i['citation']:28} fix={(i['fix'] or {}).get('kind')} {i['stage'][:90]}")
    print("missed", missed, f"cost ${t.cost:.4f}")

if __name__ == "__main__":
    llm.SAVE_TO = llm.REPLIES  # public cases only, so these recordings can ship
    asyncio.run(claims() if sys.argv[1] == "claims" else brief())
    print(f"project total spent: ${llm.spent():.4f} of ${llm.CAP:.2f}")
