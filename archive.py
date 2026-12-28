"""The Librarian and the Quote checker. Plain code, no AI. Source: Harvard Caselaw Access Project (static.case.law)."""
import json, re, urllib.error, urllib.request
from difflib import SequenceMatcher
from pathlib import Path

CACHE = Path(__file__).parent / "data/archive"
SLUGS = [("F. Supp. 2d", "f-supp-2d"), ("F. Supp. 3d", "f-supp-3d"), ("F. Supp.", "f-supp"), ("F.2d", "f2d"), ("F.3d", "f3d"),
         ("U.S.", "us"), ("N.J. Super.", "nj-super"), ("N.Y.2d", "ny2d"), ("N.Y.3d", "ny3d")]
_rep = "|".join(re.escape(r).replace(r"\ ", r"\s?") for r, _ in SLUGS)
BOOK = re.compile(rf"(\d+)\s+({_rep})\s+(\d+)")
OTHER = re.compile(r"\d{4} WL \d+|\d{4} IL App \(\d\w+\) [\w-]+")
GENERIC = {"airlines", "airline", "corp", "company", "limited", "incorporated", "estate", "royal", "matter", "near", "united", "states"}


def parse(citation):
    m = BOOK.search(citation)
    if not m: return None
    return next(s for r, s in SLUGS if r.replace(" ", "") == re.sub(r"\s", "", m[2])), int(m[1]), int(m[3])


def _get(path):
    """The host is fixed. The reporter comes from SLUGS, the volume is an int, and opinion() checks the file name, so a brief can't steer this."""
    req = urllib.request.Request("https://static.case.law/" + path, headers={"User-Agent": "citation-check/0.1"})
    return json.load(urllib.request.urlopen(req, timeout=60))


def volume(rep, vol):
    f = CACHE / f"{rep}-{vol}.json"
    if not f.exists():
        try:
            cases = [dict(name=c["name"], short=c["name_abbreviation"], date=c["decision_date"], first=int(c["first_page"]), last=int(c["last_page"]),
                          file=c["file_name"]) for c in _get(f"{rep}/{vol}/CasesMetadata.json") if c["first_page"].isdigit() and c["last_page"].isdigit()]
        except urllib.error.HTTPError as e:
            if e.code != 404: raise
            cases = None
        CACHE.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(cases))
    return json.loads(f.read_text())


def opinion(rep, vol, file):
    if not re.fullmatch(r"[\w-]+", file): raise ValueError("unexpected file name from the archive")
    f = CACHE / f"{rep}-{vol}-{file}.txt"
    if not f.exists():
        ops = _get(f"{rep}/{vol}/cases/{file}.json")["casebody"]["opinions"]
        f.write_text("\n\n".join(f"[{o['type'].upper()}]\n{o['text']}" for o in ops))
    return f.read_text()


def _words(s):
    w = [x for x in re.findall(r"[a-z]{3,}", s.lower())]
    return [x for x in w if x not in GENERIC and x not in {"the", "inc", "ltd"}] or w


def same_case(cited, caption):
    """At least one telling word from each side of the 'v.' has to be in the archive's full caption."""
    have = set(re.findall(r"[a-z]+", caption.lower()))
    if re.match(r"in re ", cited, re.I):
        w = _words(cited[6:]); return sum(x in have for x in w) >= max(1, len(w) * .6)
    sides = re.split(r"\sv\.?\s", cited, maxsplit=1)
    return len(sides) == 2 and all(any(x in have for x in _words(s)) for s in sides)


def lookup(case_name, citation):
    p = parse(citation)
    if not p:
        return dict(found="cant_verify", why="This kind of citation isn't in the archive.")
    rep, vol, page = p
    cases = volume(rep, vol)
    if cases is None:
        return dict(found="cant_verify", why="That volume isn't in the archive.")
    here = [c for c in cases if c["first"] <= page <= c["last"]]
    for c in here:
        if c["first"] == page and same_case(case_name, c["name"] + " " + c["short"]):
            return dict(found="yes", why=f"Found: {c['short']} ({c['date'][:4]})", ref=[rep, vol, c["file"]], url=f"https://static.case.law/{rep}/{vol}/cases/{c['file']}.json")
    owner = here[-1]["short"] if here else None
    return dict(found="no", why=f"That page belongs to a different case: {owner.rstrip('.')}." if owner else "No case is printed on that page.", owner=owner)


def _norm(s):
    s = s.replace("\u00ad", "").translate(str.maketrans("“”‘’—–", "\"\"''--"))
    return re.sub(r"\s+", " ", re.sub(r"-\s+", "-", s)).strip().lower()


def in_text(passage, text):
    """True if every part of the passage is in the text word for word. Ellipses split it into parts."""
    parts = [p.strip(" .,;\"'") for p in re.split(r"\.\s?\.\s?\.|…|\* \* \*", _norm(passage))]
    parts = [p for p in parts if len(p.split()) >= 4]
    t = _norm(text)
    return bool(parts) and all(p in t for p in parts)


def check_quote(quote, text):
    if in_text(quote, text):
        return dict(ok=True, why="The quote matches the opinion word for word.")
    q, t = _norm(quote), _norm(text)
    m = SequenceMatcher(None, q, t, autojunk=False).find_longest_match()
    return dict(ok=False, why="The quote doesn't match the opinion.", nearest=t[max(0, m.b - 80): m.b + m.size + 120] if m.size > 25 else None)
