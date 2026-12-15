import hashlib
import json
import sys

path = sys.argv[1]
prev = "GENESIS"
for n, line in enumerate(open(path), start=1):
    e = json.loads(line)
    claimed = e.pop("hash")
    real = hashlib.sha256(json.dumps(e, sort_keys=True, default=str).encode()).hexdigest()
    if e["prev_hash"] != prev or real != claimed:
        print(f"TAMPERED or broken at line {n}")
        sys.exit(1)
    prev = claimed
print(f"OK: {n} lines, chain intact")
