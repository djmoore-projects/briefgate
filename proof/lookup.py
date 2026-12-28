"""Proof 1: can a free archive tell real cases from invented ones, with no AI?
Citations typed in by hand from the public Mata v. Avianca filing (ECF 21, S.D.N.Y. 22-cv-1461).
FAKE = the judge's sanctions order treats it as bogus. Run: python3 proof/lookup.py"""
import json, re, urllib.error, urllib.request

CITES = [  # name words to match, reporter, volume, page, what the court record says
    ("Ashcroft Iqbal", "us", 556, 662, "real"),
    ("Doe United States", "f3d", 419, 1058, "real"),
    ("Kaiser Steel", "us", 391, 593, "real"),
    ("El Al Israel", "us", 525, 155, "real"),
    ("Air Crash Disaster New Orleans", "f2d", 821, 1147, "real"),
    ("Ehrlich American Airlines", "nj-super", 360, 360, "real case, wrong citation"),
    ("Varghese China Southern", "f3d", 925, 1339, "FAKE"),
    ("Peterson Iran Air", "f-supp-2d", 905, 121, "FAKE"),
    ("Zicherman Korean Air", "f3d", 516, 1237, "FAKE"),
    ("Miller United Airlines", "f3d", 174, 366, "FAKE"),
    ("Shaboon Egyptair", None, "2013 IL App (1st)", "111279-U", "FAKE"),
    ("Martinez Delta", None, "2019 WL", 4639462, "FAKE"),
    ("Durden KLM", None, "2017 WL", 2418825, "FAKE"),
]

def check(name, rep, vol, page):
    if rep is None:
        return "CAN'T VERIFY", "not in the archive"
    req = urllib.request.Request(f"https://static.case.law/{rep}/{vol}/CasesMetadata.json", headers={"User-Agent": "citation-check-test/0.1"})
    try:
        cases = json.load(urllib.request.urlopen(req, timeout=60))
    except urllib.error.HTTPError:
        return "CAN'T VERIFY", "volume not in the archive"
    here = [c for c in cases if c["first_page"].isdigit() and c["last_page"].isdigit() and int(c["first_page"]) <= page <= int(c["last_page"])]
    for c in here:  # the full caption matters: the short name can differ in consolidated cases
        if int(c["first_page"]) == page and all(w.lower() in c["name"].lower() for w in re.findall(r"\w+", name)):
            return "FOUND", c["name_abbreviation"]
    return "NOT THIS CASE", "page belongs to " + "; ".join(c["name_abbreviation"] for c in here)

if __name__ == "__main__":
    passed_fakes = 0
    for name, rep, vol, page, truth in CITES:
        verdict, why = check(name, rep, vol, page)
        passed_fakes += truth == "FAKE" and verdict == "FOUND"
        print(f"{verdict:14} {name:32} {truth:26} {why}")
    print(f"\nInvented cases that passed: {passed_fakes}")
