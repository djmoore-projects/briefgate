# Briefgate

[![tests](https://github.com/djmoore-projects/briefgate/actions/workflows/tests.yml/badge.svg)](https://github.com/djmoore-projects/briefgate/actions/workflows/tests.yml)

A team of AI agents checks that every case a court brief cites is real and says what the brief claims. People get a short list of decisions, and the partner can't sign off until that list is empty.

The demo brief is the public filing from *Mata v. Avianca*, where 2 lawyers were sanctioned for citing cases an AI tool made up.

![The board after a check: agents on the left, the brief in the middle, decisions on the right](docs/board.png)

| On the *Mata* brief | |
|---|---|
| Citations found | 13 of 13 |
| Invented cases that got through | **0 of 7** (4 caught, 3 marked "can't verify" and sent to a person) |
| Cost of the check | about 5 cents, 27 model calls on Claude Haiku 5.5 |

## Try it in a minute, no key needed

Python 3.11 or newer, on macOS or Linux.

```bash
git clone https://github.com/djmoore-projects/briefgate.git && cd briefgate
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python app.py    # then open http://127.0.0.1:8770
```

1. Press **Check this brief**. It replays a recorded run in about 18 seconds.
2. Open **#10 Zicherman**. The cited page belongs to a different case.
3. Open **#9 Kaiser Steel**. The case is real, but it doesn't say what the brief claims. Both checkers show the passage they relied on.
4. Switch to **Partner** and press **Sign off**. It's refused, with a list of what's still open.
5. Open **Activity** to see every handoff, with tokens, time and cost for each agent.

To check your own text, copy `.env.example` to `.env`, add an `ANTHROPIC_API_KEY` and switch to **Live**. Paste public text only, and read [SECURITY.md](SECURITY.md) first.

## How it works

```mermaid
flowchart TD
    B[Brief] --> I["Intake Clerk (AI)<br>lists every citation"]
    I --> M1{"Authorities Manager (rules)<br>anything missing or made up?"}
    M1 -- sent back once --> I
    M1 --> C["Chief of Staff (AI)<br>priorities, what to watch for"]
    C -- 4 citations at a time --> L["Librarian (code)<br>right case on that page?"]
    L -- not in the archive --> P[Paralegal]
    L -- wrong case --> F
    L -- found --> Q["Quote Checker (code)<br>word for word"]
    Q --> R["Reader (AI)"]
    R --> O["Opposing Counsel (AI)<br>tries to prove the Reader wrong"]
    O --> M2{"Substance Manager (rules)<br>is the passage real? do they agree?"}
    M2 -- still disagree --> PA[Partner]
    M2 -- supported --> PA
    M2 -- not supported --> F["Fixer (AI + MCP tools)<br>suggests a repair"]
    F --> M3{"Repairs Manager (rules)<br>does the fix pass the same checks?"}
    M3 --> A[Associate]
```

4 decisions shape it:

- **Models read and write. Code decides.** Whether a case exists, whether a quote matches and whether a passage is really in the opinion are all answered by plain code. A persuasive model can't change those answers.
- **The agent that does the work never approves it.** The Reader's answer goes to a second agent with its own evidence. If they still disagree after 1 second look, a person rules on it.
- **A check covers exact wording.** Edit a claim and its check expires, along with the partner's sign-off.
- **Money has a hard stop.** The worst-case cost of each call is set aside before it's sent. A call that could pass the cap ($2.00 by default) is refused.

| File | What's in it |
|---|---|
| `team.py` | The agents as 3 LangGraph graphs. Managers are the branches between steps |
| `archive.py` | Case lookup, quote matching and passage checks, with no AI |
| `archive_server.py` | An MCP server with 2 read-only tools. The Fixer decides when to call them |
| `llm.py` | Every model call: the spending cap, retries and recorded replies |
| `trace.py` | 1 row per model call, in SQLite |
| `app.py`, `app.html` | The shared board. No front-end build step |
| `playbooks/` | Each AI role's instructions, with lessons added after mistakes |

## Does a team beat 1 agent?

I ran both on the same 14 claims about 7 real opinions (7 accurate, 7 wrong), 3 times each, on the same model.

| | Team | 1 agent |
|---|---|---|
| Wrong claims stopped | **21 of 21** | 19 of 21 |
| Accurate claims cleared | 20 of 21 | **21 of 21** |
| Passages really in the opinion | enforced by code | 37 of 42 |
| Average cost per run | $0.080 | $0.093 |

The lead on wrong claims is small enough to be luck: it's the same 14 claims 3 times. The bigger difference is the third row. A single agent gave 5 passages that weren't in the opinion word for word, and the team's code sends those back.

```bash
.venv/bin/python evaluate.py claims    # replays the last recorded run; --live runs a new one
.venv/bin/python proof/lookup.py       # the first thing I tested: can a free archive spot invented cases with no AI?
```

## Tests

```bash
.venv/bin/python -m pytest
```

17 tests, no key, no spending. They replay the recorded run through the real server. The ones worth reading are in [`tests/test_security.py`](tests/test_security.py): they swap in a model that approves everything, as if a hidden instruction had taken it over, and check that no invented case is cleared.

## What it can't do yet

- **No attorney has used it** or reviewed the answer key, which was written with AI help.
- It's been tested on 1 full brief, 1 short one and 14 claims.
- **The role picker isn't a login.** Anyone who can open the page can act as any role, so it only listens on your own computer.
- The archive (Harvard's Caselaw Access Project) has published cases through 2020 at the latest. Newer, unpublished and Westlaw-only cases go to the paralegal. A firm would need a current source.
- It doesn't check whether a case was later overruled, and it skips statutes, rules and page numbers inside a case.
- A fooled model could still wave through a real case that's being misused. That's why the partner confirms every cleared citation by default.

**Before a firm could use it:** real sign-in tied to roles, a database per matter, a licensed current case source, encrypted storage with a retention policy, and an answer key written by attorneys.

## Credits

Opinions come from the [Caselaw Access Project](https://case.law) at Harvard Law School Library. The brief is ECF No. 21 in *Mata v. Avianca, Inc.*, No. 22-cv-1461 (S.D.N.Y.), a public court record. Neither is affiliated with this project.

This is a demonstration. It isn't legal advice, and it doesn't replace a lawyer reading the case. Code is under the [MIT license](LICENSE).
