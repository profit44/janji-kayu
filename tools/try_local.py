import json, sys, datetime as dt
sys.path.insert(0, ".")
from janji import extract
T = dt.date(2026, 12, 30)
for m in sys.argv[1:]:
    v = extract.verify(extract.local_extract(m, T), m, T)
    print(json.dumps(v["job"], ensure_ascii=False)); print("  rej", v["rejected"])
