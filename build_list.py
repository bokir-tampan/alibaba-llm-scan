#!/usr/bin/env python3
"""build_list.py — gabung hit 200 dari artifact sweep, buang duplikat, split per shard."""
import glob, json, os, sys

shard = int(sys.argv[1]) if len(sys.argv) > 1 else 0
shards = int(sys.argv[2]) if len(sys.argv) > 2 else 10

seen = set()
for f in glob.glob("hits/*.jsonl"):
    if f.endswith(".locked"):
        continue
    for ln in open(f, errors="ignore"):
        ln = ln.strip()
        if not ln:
            continue
        try:
            d = json.loads(ln)
        except Exception:
            continue
        seen.add("%s:%s" % (d["ip"], d["port"]))

hosts = sorted(seen)
open("all_open.txt", "w").write("\n".join(hosts) + "\n")
mine = hosts[shard::shards]
open("shard_%d.txt" % shard, "w").write("\n".join(mine) + "\n")
print("TOTAL_OPEN=%d shard=%d n=%d" % (len(hosts), shard, len(mine)))
