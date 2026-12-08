#!/usr/bin/env python3
"""split_wb.py — bagi all_open.txt jadi N shard, tulis shard_wb_<S>.txt"""
import sys
S = int(sys.argv[1]) if len(sys.argv) > 1 else 0
N = int(sys.argv[2]) if len(sys.argv) > 2 else 4
L = [l.strip() for l in open("all_open.txt") if l.strip()]
mine = L[S::N]
open("shard_wb_%d.txt" % S, "w").write("\n".join(mine) + "\n")
print("shard", S, "of", N, "->", len(mine), "host")
