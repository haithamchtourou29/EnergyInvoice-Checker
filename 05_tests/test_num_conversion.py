import re

def _to_float(val):
    if val is None or str(val).strip() in ["", "None", "null"]:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace("\xa0", "").replace(" ", "")
    s = re.sub(r"[^\d.,\-]", "", s)
    if not s:
        return None
    if "." in s and "," in s:
        if s.rfind(".") > s.rfind(","):
            s = s.replace(",", "")
        else:
            s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        parts = s.split(",")
        if len(parts[-1]) == 3:
            s = s.replace(",", "")
        else:
            s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None

# Tests
cases = [
    ("6 236.77",  6236.77),
    ("6 236,77",  6236.77),
    ("1 000.50 DA", 1000.50),
    ("1200,00",   1200.00),
    (6236.77,     6236.77),
    ("6204.19",   6204.19),
    ("  100 ",    100.0),
    (None,        None),
    ("",          None),
]

all_ok = True
for val, expected in cases:
    result = _to_float(val)
    ok = result == expected
    print(f"  _to_float({repr(val)!s:25}) => {result!s:12} {'OK' if ok else 'FAIL (expected ' + str(expected) + ')'}")
    if not ok:
        all_ok = False

print()
print("ALL TESTS PASSED" if all_ok else "SOME TESTS FAILED")
