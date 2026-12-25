#!/usr/bin/env python3
"""Read a filed tax return PDF and save a baseline file for the tax projection app.

    python3 read_return.py ~/Documents/2025_federal.pdf ~/Documents/2025_california.pdf

Everything runs on this computer. Nothing is uploaded. Only dollar amounts, the tax
year and the filing status are saved: no names, addresses or Social Security numbers.
"""
import argparse, getpass, json, re, sys
from pathlib import Path

try:
    import pdfplumber
except ImportError:
    sys.exit("Install the PDF reader first:  python3 -m pip install -r requirements.txt")

# name: (form, box labels to look for, words that must appear near the box)
LINES = {
    "wages":      ("1040", ["1z"], "1a through 1h|wages"),
    "int":        ("1040", ["2b"], "interest"),
    "qualDiv":    ("1040", ["3a"], "dividends"),
    "div":        ("1040", ["3b"], "dividends"),
    "ira_dist":   ("1040", ["4b"], "ira"),
    "pension":    ("1040", ["5b"], "pension"),
    "soc_sec":    ("1040", ["6b"], "social security"),
    "cap_gain":   ("1040", ["7a", "7"], "capital gain"),
    "income":     ("1040", ["9"], "total income"),
    "adjust":     ("1040", ["10"], "adjustments"),
    "agi":        ("1040", ["11a", "11", "11b"], "adjusted gross income|line 11a"),
    "qbi":        ("1040", ["13a", "13"], "business income"),
    "child_cr":   ("1040", ["19"], "child"),
    "fed_tax":    ("1040", ["24"], "total tax"),
    "fedWH":      ("1040", ["25d"], "25a through 25c"),
    "est":        ("1040", ["26"], "estimated"),
    "selfEmp":    ("S1", ["3"], "business income"),
    "rental":     ("S1", ["5"], "rental"),
    "unemp":      ("S1", ["7"], "unemployment"),
    "s1_total":   ("S1", ["10"], "additional income|lines 1 through"),
    "hsa":        ("S1", ["13"], "health savings"),
    "ira":        ("S1", ["20"], "ira deduction"),
    "aca":        ("S2", ["1a"], "premium tax credit"),
    "ftc":        ("S3", ["1"], "foreign tax"),
    "s3_credits": ("S3", ["8"], "nonrefundable|lines 1 through|line 20"),
    "ext_paid":   ("S3", ["10"], "extension"),
    "stTax":      ("SA", ["5a"], "income tax|sales tax"),
    "re_tax":     ("SA", ["5b"], "real estate"),
    "pp_tax":     ("SA", ["5c"], "personal property"),
    "taxes7":     ("SA", ["7"], "lines 5e and 6"),
    "mort":       ("SA", ["8e"], "lines 8a through"),
    "charity":    ("SA", ["14"], "lines 11 through 13"),
    "itemized":   ("SA", ["17"], "lines 4 through 16"),
    "st":         ("SD", ["7"], "short-term"),
    "lt":         ("SD", ["15"], "long-term"),
    "ca_tax":     ("540", ["64"], "total tax"),
    "caWH":       ("540", ["71"], "withheld"),
    "caEst":      ("540", ["72"], "estimated"),
}
FORMS = {"1040": "Form 1040", "S1": "Schedule 1", "S2": "Schedule 2", "S3": "Schedule 3",
         "SA": "Schedule A", "SD": "Schedule D", "540": "California Form 540"}
STATUS = {"single": r"single", "mfj": r"married filing jointly", "mfs": r"married filing separately", "hoh": r"head of household"}
INPUTS = ["wages", "selfEmp", "unemp", "int", "div", "qualDiv", "st", "lt", "rental", "other", "stTax", "prop",
          "mort", "charity", "otherItem", "hsa", "ira", "qbi", "kids", "deps", "old", "ftc", "otherCr", "aca",
          "fedWH", "fedEst", "caWH", "caEst"]
FILED = {"agi": "Adjusted gross income", "fedTax": "Total federal tax", "caTax": "Total California tax"}
AMOUNT = r"(\(?-?\$?\s?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{0,2})?\)?|-0-)"


def money(text):
    if text == "-0-":
        return 0.0
    value = float(re.sub(r"[^\d.]", "", text).rstrip(".") or 0)
    return -value if "(" in text or "-" in text else value


def page_rows(page):
    """Group words into printed rows. Values typed into fillable fields are included."""
    words = [(w["top"], w["x0"], w["text"]) for w in page.extract_words(keep_blank_chars=False)]
    for a in page.annots or []:
        v = (a.get("data") or {}).get("V")
        v = v.decode("utf-16" if v[:2] in (b"\xfe\xff", b"\xff\xfe") else "latin-1") if isinstance(v, bytes) else None
        if v and v.strip():
            words.append(((a["top"] + a["bottom"]) / 2 - 4, a["x0"], v.strip()))
    rows, last = [], None
    for top, x, text in sorted(words):
        if last is None or top - last > 4:
            rows.append([])
            last = top
        rows[-1].append((x, text))
    out = []
    for r in rows:
        line = " ".join(t for _, t in sorted(r))
        line = re.sub(r"(\d)\s*\.\s*(\d\d)$", r"\1.\2", line)         # "14,519 . 00"
        line = re.sub(r"(?:\s\.+)+(?=\s)", " ", line)                # dot leaders
        out.append(re.sub(r"\s+", " ", line))
    return out


def which_form(rows):
    head = rows[:14]
    for r in head:
        if re.search(r"^(schedule (ca|1-a|8812)\b|form 540nr)", r, re.I):
            return None
        m = re.search(r"^schedule ([123ad])\b(?!-)", r, re.I) or re.search(r"schedule ([123ad]) \(form 1040\)", r, re.I)
        if m:
            return "S" + m[1].upper()
    text = " ".join(head)
    if re.search(r"california resident income tax return|form 540\b.*side \d", text, re.I) or re.search(r"\bform 540\b.*side \d", " ".join(rows[-4:]), re.I):
        return "540"
    if re.search(r"u\.?s\.? individual income tax return|form 1040(-sr)? \(20\d\d\)", text, re.I):
        return "1040"


def find(rows, labels, near):
    for label in labels:
        for i, row in enumerate(rows):
            if not re.search(near, " ".join(rows[max(0, i - 3):i + 1]), re.I):
                continue
            hits = re.findall(rf"(?<![\w,.]){label}\s+{AMOUNT}(?=\s+\d?[a-z]\b|$)", row)
            if hits:
                return money(hits[-1])


def read(paths):
    raw, where, warn, year, status, text = {}, {}, [], None, None, False
    for path in paths:
        try:
            pdf = pdfplumber.open(path)
        except Exception as err:
            if "password" not in type(err).__name__.lower() + repr(err).lower():
                sys.exit(f"Could not open {path}: {err}")
            try:
                pdf = pdfplumber.open(path, password=getpass.getpass(f"Password for {Path(path).name}: "))
            except Exception:
                sys.exit("That password didn't open the file.")
        with pdf:
            for n, page in enumerate(pdf.pages, 1):
                rows = page_rows(page)
                text = text or len(rows) > 5
                form = which_form(rows)
                if not form:
                    continue
                joined = " ".join(rows)
                if form == "1040":
                    m = re.search(r"income tax return\s+(20\d\d)|form 1040(?:-sr)? \((20\d\d)\)", joined, re.I)
                    year = year or (m and int(m[1] or m[2]))
                    for key, words in STATUS.items():
                        if re.search(rf"(?:\bX\b|[☒☑✓✔])\s*\]?\s*{words}", joined, re.I):
                            status = status or key
                for name, (f, labels, near) in LINES.items():
                    value = find(rows, labels, near) if f == form else None
                    if value is None:
                        continue
                    if name in raw and raw[name] != value:
                        warn.append(f"{FORMS[f]} line {labels[0]} appears twice with different amounts. Using {raw[name]:,.0f} from {where[name]}.")
                    elif name not in raw:
                        raw[name], where[name] = value, f"{Path(path).name}, page {n}"
    if not text:
        sys.exit("No text found. This looks like a scan. Make it searchable first:\n  brew install ocrmypdf && ocrmypdf scan.pdf searchable.pdf")
    if "1040" not in {LINES[k][0] for k in raw}:
        sys.exit("No Form 1040 amounts found. Use the full PDF of the filed return, not a summary or confirmation page.")
    return raw, where, warn, year, status


def build(raw, year, warn):
    g = lambda k: raw.get(k, 0)
    v = {k: raw[k] for k in INPUTS if k in raw}
    if "st" not in raw and "lt" not in raw and "cap_gain" in raw:
        v["lt"] = raw["cap_gain"]
        warn.append("No Schedule D amounts found, so all of Form 1040 line 7 is treated as long-term gain.")
    elif "cap_gain" in raw and g("st") + g("lt") > 0 and abs(g("st") + g("lt") - raw["cap_gain"]) > 2:
        warn.append("Schedule D short-term plus long-term gains don't match Form 1040 line 7.")
    v["other"] = g("ira_dist") + g("pension") + g("soc_sec") + (g("s1_total") - g("selfEmp") - g("rental") - g("unemp") if "s1_total" in raw else 0)
    v["prop"] = g("re_tax") + g("pp_tax")
    v["otherItem"] = max(0, g("itemized") - g("taxes7") - g("mort") - g("charity")) if "itemized" in raw and "taxes7" in raw else 0
    v["otherCr"] = max(0, g("s3_credits") - g("ftc"))
    v["fedEst"] = g("est") + g("ext_paid")
    per = 2200 if (year or 2025) < 2027 else 2300
    if g("child_cr") and g("child_cr") % per == 0:
        v["kids"] = g("child_cr") / per
        warn.append(f"Children under 17 set to {v['kids']:.0f}, worked out from the credit on Form 1040 line 19. Check it.")
    elif g("child_cr"):
        warn.append("Form 1040 line 19 shows a child or dependent credit. Set kids= and deps= yourself.")
    if "income" in raw:
        gains = raw.get("cap_gain", 0)
        total = sum(v.get(k, 0) for k in ("wages", "int", "div", "other", "selfEmp", "rental", "unemp")) + gains
        if abs(total - raw["income"]) > 5:
            warn.append(f"Income found adds up to {total:,.0f}, but Form 1040 line 9 says {raw['income']:,.0f}. An amount is missing or wrong.")
    if "adjust" in raw and raw["adjust"] - g("hsa") - g("ira") > 5 and not g("selfEmp"):
        warn.append(f"{raw['adjust'] - g('hsa') - g('ira'):,.0f} of adjustments (such as student loan interest) has no field in the app.")
    if "ca_tax" not in raw:
        warn.append("No California Form 540 found. Add that PDF to the command to include it.")
    filed = {"agi": raw.get("agi"), "fedTax": raw.get("fed_tax"), "caTax": raw.get("ca_tax")}
    return {k: round(v.get(k, 0), 2) for k in INPUTS}, filed


def show(v, filed, where, year, status):
    print(f"\nTax year {year or 'NOT FOUND'}, filing status {status or 'NOT FOUND'}\n")
    for k in INPUTS:
        if v[k] or k in where:
            print(f"  {k:<10}{v[k]:>14,.0f}   {where.get(k, 'calculated or typed')}")
    print("\n  Not found or zero: " + ", ".join(k for k in INPUTS if not v[k] and k not in where))
    print()
    for k, label in FILED.items():
        print(f"  {label:<24}" + (f"{filed[k]:>14,.0f}" if filed[k] is not None else "     NOT FOUND") + f"   ({k})")


def main():
    ap = argparse.ArgumentParser(description="Read a filed tax return PDF and save a baseline for the tax projection app.")
    ap.add_argument("pdf", nargs="+", help="return PDFs, federal and California")
    ap.add_argument("--status", choices=STATUS)
    ap.add_argument("--out", help="where to save (default: beside the first PDF)")
    ap.add_argument("--yes", action="store_true", help="save without asking for corrections")
    a = ap.parse_args()
    raw, where, warn, year, status = read(a.pdf)
    v, filed = build(raw, year, warn)
    status = a.status or status
    show(v, filed, where, year, status)
    if warn:
        print("\nCheck these:")
        for w in warn:
            print("  - " + w)
    if not a.yes:
        print("\nTo fix an amount, type it like  wages=98000  (or year=2025, status=mfj). Press Enter to save.")
        while True:
            line = input("> ").strip()
            if not line and year and status:
                break
            k, _, x = (s.strip() for s in line.partition("="))
            try:
                if k == "status" and x in STATUS: status = x
                elif k == "year": year = int(x)
                elif k in v: v[k] = money(x) if re.fullmatch(AMOUNT, x) else float(x)
                elif k in filed: filed[k] = float(x.replace(",", ""))
                else: raise ValueError
                print("  ok")
            except ValueError:
                print("  Set status= (single, mfj, mfs, hoh) and year= before saving." if not line else "  Not understood. Use a name from the list, then = and a number.")
    if not (year and status):
        sys.exit("Year or filing status not found. Run again without --yes, or add --status.")
    out = Path(a.out) if a.out else Path(a.pdf[0]).expanduser().with_name(f"{year}_baseline.json")
    out.write_text(json.dumps({"type": "tax_buddy_baseline", "version": 1, "year": year, "status": status, "inputs": v, "filed": filed}, indent=2))
    out.chmod(0o600)
    print(f"\nSaved {out}\nIn the app, select Load baseline file and choose it.")


if __name__ == "__main__":
    main()
