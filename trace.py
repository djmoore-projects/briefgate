"""Every model call, one row each, in SQLite."""
import sqlite3
from pathlib import Path

DB = Path(__file__).parent / "runs/trace.db"


def _db():
    DB.parent.mkdir(mode=0o700, exist_ok=True)
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS calls (at TEXT DEFAULT CURRENT_TIMESTAMP, run TEXT, item INTEGER, agent TEXT,
                  tokens_in INTEGER, tokens_out INTEGER, ms INTEGER, cost REAL, tool_calls INTEGER, saved INTEGER)""")
    return db


def add(run, item, agent, m, saved):
    with _db() as db:
        db.execute("INSERT INTO calls (run, item, agent, tokens_in, tokens_out, ms, cost, tool_calls, saved) VALUES (?,?,?,?,?,?,?,?,?)",
                   (run, item, agent, m.get("tin"), m.get("tout"), m.get("ms"), m["cost"], len(m.get("tools", [])), saved))


def by_agent(run):
    with _db() as db:
        return [dict(r) for r in db.execute("""SELECT agent, COUNT(*) calls, SUM(tokens_in) tokens_in, SUM(tokens_out) tokens_out, SUM(tool_calls) tool_calls,
                  ROUND(AVG(ms) / 1000.0, 1) seconds, SUM(cost) cost FROM calls WHERE run = ? GROUP BY agent ORDER BY cost DESC""", (run,))]
