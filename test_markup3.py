import re

def _strip_all_markup(text):
    import re
    text = re.sub(r'\\\[/?[a-zA-Z][^\]\\]*\\\]', '', text)
    text = re.sub(r'\[/?[a-zA-Z][^\]]*\]', '', text)
    text = text.replace('\\[', '').replace('\\]', '')
    return text

def _plain_to_markup(text):
    import re
    text = _strip_all_markup(text)
    text = re.sub(r'\[[^\]]*\]', '', text)
    result = []
    pattern = re.compile(
        r'\bMissing\b[^,);]*'
        r'|\bFound:[^,);]*'
        r'|\bTrue\b(?!\s*\()'
        r'|\bFalse\b'
    )
    last = 0
    for m in pattern.finditer(text):
        result.append(text[last:m.start()])
        token = m.group(0)
        tl = token.strip().lower()
        if tl == "true" or token.strip().startswith("Found:"):
            result.append(f"[color=888888]{token}[/color]")
        else:
            result.append(f"[color=EE2020]{token}[/color]")
        last = m.end()
    result.append(text[last:])
    return "".join(result)

def _plain_to_markup_satisfied(text):
    import re
    text = _strip_all_markup(text)
    text = re.sub(r'\[[^\]]*\]', '', text)
    result = []
    pattern = re.compile(
        r'\bMissing\b[^,);]*'
        r'|\bFound:[^,);]*'
        r'|\bTrue\b(?!\s*\()'
        r'|\bFalse\b'
    )
    last = 0
    for m in pattern.finditer(text):
        result.append(text[last:m.start()])
        token = m.group(0)
        tl = token.strip().lower()
        if tl == "true" or token.strip().startswith("Found:"):
            result.append(f"[color=00FF7F]{token}[/color]")
        else:
            result.append(f"[color=888888]{token}[/color]")
        last = m.end()
    result.append(text[last:])
    return "".join(result)

def _safe(s):
    return s.replace("[", "\\[") if s else s

# ── Test cases from actual screenshots ──
tests = [
    ("Entrance with embedded color tag",
     "(Inkwell Isle Two)->(Carnival Kerfuffle): Weapon[color=00FF7F]True"),
    ("Location rule with brackets+color",
     "(Dash or Parry)[Has some of (Found: [color=00FF7F]Dash; Missing: Parry)] & Topgrade\\[[color=00FF7F]Parry or P. Sugar[Has some of (Found: [color=00FF7F]P. Sugar; Missing: Parry)]]"),
    ("Simple color tag",
     "Weapon[color=00FF7F]True"),
    ("Escaped bracket color tag",
     "Weapon\\[color=00FF7F\\]True"),
]

def check(label, result):
    # No raw color codes from input should remain
    bad_patterns = ["[color=00FF7F]True", "\\[color=", "\\[Has"]
    for bp in bad_patterns:
        if bp in result:
            print(f"  [FAIL] {label}")
            print(f"         contains: {repr(bp)}")
            print(f"         full:     {repr(result)}")
            return False
    print(f"  [PASS] {label}")
    return True

all_pass = True
print("=== _strip_all_markup ===")
for name, inp in tests:
    r = _strip_all_markup(inp)
    ok = check(name, r)
    all_pass = all_pass and ok

print("\n=== _plain_to_markup ===")
for name, inp in tests:
    r = _plain_to_markup(inp)
    ok = check(name, r)
    all_pass = all_pass and ok

print("\n=== entrance_name full pipeline (strip -> _safe -> color wrap) ===")
for name, inp in tests:
    clean = _strip_all_markup(inp)
    final = f"[color=6495ED]{_safe(clean)}[/color]"
    bad = "\\[color=" in final or "[color=00FF7F]" in final
    ok = not bad
    all_pass = all_pass and ok
    if not ok:
        print(f"  [FAIL] {name}")
        print(f"         {repr(final)}")
    else:
        print(f"  [PASS] {name}")

print()
print("OVERALL:", "ALL PASS" if all_pass else "FAILURES — do not deploy")
