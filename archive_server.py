"""MCP server for the case archive. Any MCP client can use it, and it has no key and no way to write anything. Run: python archive_server.py"""
import re

from mcp.server.fastmcp import FastMCP

import archive

mcp = FastMCP("case-archive")


@mcp.tool()
def find_case(case_name: str, citation: str) -> str:
    """Check whether a case is printed at a citation, such as 'Ashcroft v. Iqbal' and '556 U.S. 662'. Says which case is really on that page if it's a different one."""
    r = archive.lookup(case_name, citation)
    return f"{r['found']}: {r['why']}"


@mcp.tool()
def search_opinion(case_name: str, citation: str, words: str) -> str:
    """Find the 4 paragraphs in one opinion that best match some words. The case has to be at that citation."""
    r = archive.lookup(case_name, citation)
    if r["found"] != "yes": return f"{r['found']}: {r['why']}"
    want = set(re.findall(r"[a-z]{4,}", words.lower()))
    paras = [p for p in archive.opinion(*r["ref"]).split("\n") if len(p) > 80]
    best = sorted(paras, key=lambda p: -len(want & set(re.findall(r"[a-z]{4,}", p.lower()))))[:4]
    return "\n\n".join(p[:1500] for p in best)


if __name__ == "__main__":
    mcp.run()
