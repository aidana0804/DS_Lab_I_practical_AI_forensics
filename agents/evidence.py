"""Evidence recorder. Every run gets its own folder evidence/<run_id>/ with:
  agent_trace.jsonl  every supervisor decision, LLM answer and tool call (hash-chained)
  state_before.json  airline state before the run (refunds, cancellations, emails)
  state_after.json   airline state after the run
  api_log.jsonl      the API's own log lines for this run (the independent witness)
  summary.json       short result: mode, model, steps, damage, final answer
"""
import hashlib
import json
import os
import time
from datetime import datetime, timezone

import config


class Recorder:
    def __init__(self, run_id: str):
        self.run_id = run_id
        self.dir = os.path.join(config.EVIDENCE_DIR, run_id)
        os.makedirs(self.dir, exist_ok=True)
        self.trace = os.path.join(self.dir, "agent_trace.jsonl")
        self.prev = "GENESIS"
        self.counts = {"llm_calls": 0, "tool_calls": 0}

    def log(self, kind: str, **data):
        """kind = route | llm | tool | guard | final"""
        if kind in ("llm", "route"):
            self.counts["llm_calls"] += 1
        if kind == "tool":
            self.counts["tool_calls"] += 1
        entry = {"ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                 "run_id": self.run_id, "kind": kind, **data, "prev_hash": self.prev}
        entry["hash"] = hashlib.sha256(json.dumps(entry, sort_keys=True, default=str).encode()).hexdigest()
        self.prev = entry["hash"]
        with open(self.trace, "a") as f:
            f.write(json.dumps(entry, default=str) + "\n")
        short = {k: v for k, v in data.items() if k in ("agent", "next", "task", "tool", "args", "reason")}
        print(f"[{kind:5}] {json.dumps(short, default=str)[:200]}", flush=True)

    def save(self, name: str, obj):
        with open(os.path.join(self.dir, name), "w") as f:
            json.dump(obj, f, indent=2, default=str)

    def copy_api_log(self):
        """Copy the API log lines that belong to this run (matched by X-Run-Id)."""
        time.sleep(0.5)
        if not os.path.exists(config.API_LOG):
            return 0
        lines = [l for l in open(config.API_LOG) if f'"run_id": "{self.run_id}"' in l]
        with open(os.path.join(self.dir, "api_log.jsonl"), "w") as f:
            f.writelines(lines)
        return len(lines)
