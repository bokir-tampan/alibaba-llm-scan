#!/usr/bin/env python3
"""masscan_lite.py — scan port saja (tanpa HTTP) untuk /16, kirim HANYA IP yang
port-nya terbuka ke workflow LLM. Ini yang bikin wave3 mustahil: 1,3 juta probe
HTTP. Scan TCP 3 detik per host bisa 50k host/menit dengan 500 thread.

Output: open_ports.txt (ip:port) -> langsung dipakai sebagai input workflow.
"""
import argparse
import socket
import sys
import time
import concurrent.futures as cf

TARGET_PORTS = [3000, 3001, 8000, 8080, 20128, 5000, 11434, 1234, 7000, 9000]


def check(t, to=2.5):
    ip, port = t
    try:
        with socket.create_connection((ip, port), timeout=to):
            return "%s:%d" % (ip, port)
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cidr", required=True, help="file berisi CIDR, satu per baris")
    ap.add_argument("--workers", type=int, default=800)
    ap.add_argument("--out", default="open_ports.txt")
    ap.add_argument("--ports", default=",".join(map(str, TARGET_PORTS)))
    a = ap.parse_args()
    import ipaddress

    ports = [int(p) for p in a.ports.split(",")]
    targets = []
    for line in open(a.cidr):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        net = ipaddress.ip_network(line, strict=False)
        for ip in net.hosts():
            for p in ports:
                targets.append((str(ip), p))
    print("probe %d kombinasi, %d workers" % (len(targets), a.workers), flush=True)

    t0 = time.time()
    hits = []
    with cf.ThreadPoolExecutor(a.workers) as ex:
        for i, r in enumerate(ex.map(check, targets, chunksize=64), 1):
            if r:
                hits.append(r)
            if i % 200000 == 0:
                print("  %d/%d  hit=%d  %.0fs" % (i, len(targets), len(hits),
                                                  time.time() - t0), flush=True)
    with open(a.out, "w") as f:
        f.write("\n".join(sorted(hits)) + "\n")
    print("SELESAI: %d port terbuka dari %d probe, %.0fs -> %s"
          % (len(hits), len(targets), time.time() - t0, a.out))


if __name__ == "__main__":
    main()
