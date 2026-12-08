#!/usr/bin/env python3
"""wb_filter.py — cari relay codebuddy / workbuddy / trae / qoder di daftar host.

Ciri khas: /v1/models balas 200 dengan owned_by = codebuddy | workbuddy | workbuddy-intl
| trae | routing-group, atau model id khas (hy4flash, auto, fast-model, deepseek-v4-pro).
Juga cek /health (banyak relay ini expose model_count + version) dan /openapi.json
(codebuddy2openai).

Output: satu baris json per host yang cocok.
"""
import argparse, json, re, sys, threading, time, os
import urllib.request, urllib.error
import concurrent.futures as cf

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
      "Accept": "application/json, */*"}
HARD = int(os.environ.get("WB_HARD", "25"))
OWNERS = re.compile(r"(codebuddy|workbuddy|workbuddy-intl|trae|qoder|routing-group|craft-agent|mimo-code)", re.I)
MODELS = re.compile(r"(hy4flash|hy4std|hy4-preview|fast-model|balanced-model|deep-model|quick-answer|"
                    r"deepseek-v4-pro|deepseek-v4-flash|minimax-m3|glm-5\.2)", re.I)


def get(url, timeout=8):
    req = urllib.request.Request(url, headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(300000).decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        try:
            return e.code, e.read(20000).decode("utf-8", "ignore")
        except Exception:
            return e.code, ""
    except Exception as e:
        return 0, str(e)[:60]


def probe(host):
    rec = {"host": host}
    st, body = get("http://%s/v1/models" % host, 10)
    rec["models_status"] = st
    if st == 200:
        try:
            d = json.loads(body)
            items = d.get("data") or d.get("models") or []
            ids = [m.get("id") for m in items if isinstance(m, dict) and m.get("id")]
            owners = sorted({m.get("owned_by") for m in items
                             if isinstance(m, dict) and m.get("owned_by")})
            rec["n"] = len(ids)
            rec["ids"] = ids[:10]
            rec["owners"] = owners
            hit_o = [o for o in owners if OWNERS.search(str(o))]
            hit_m = [i for i in ids if MODELS.search(i)]
            if hit_o or len(hit_m) >= 2:
                rec["verdict"] = "wb_family"
                rec["matched_owners"] = hit_o
                rec["matched_models"] = hit_m[:8]
        except Exception:
            rec["raw"] = body[:150]

    st2, b2 = get("http://%s/health" % host, 6)
    if st2 == 200 and len(b2) < 2000:
        try:
            h = json.loads(b2)
            if "model_count" in h:
                rec["health"] = h
                rec.setdefault("verdict", "wb_family")
        except Exception:
            pass

    st3, b3 = get("http://%s/openapi.json" % host, 6)
    if st3 == 200 and "codebuddy" in b3.lower():
        rec["openapi"] = "codebuddy2openai"
        rec["verdict"] = "wb_family"

    if "verdict" not in rec:
        rec["verdict"] = "other"
    return rec


def hard(host):
    box = {}
    def run():
        try:
            box["r"] = probe(host)
        except Exception as e:
            box["r"] = {"host": host, "verdict": "error", "err": type(e).__name__}
    t = threading.Thread(target=run, daemon=True)
    t.start(); t.join(HARD)
    return box.get("r") or {"host": host, "verdict": "timeout"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True)
    ap.add_argument("--workers", type=int, default=20)
    ap.add_argument("--output", default="wb_hits.jsonl")
    a = ap.parse_args()
    hosts = []
    for ln in open(a.file):
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        h = ln.split("\t")[0].split()[0]
        if re.match(r"^\d+\.\d+\.\d+\.\d+:\d+$", h):
            hosts.append(h)
    print("[*] %d host" % len(hosts), flush=True)
    fh = open(a.output, "w")
    n = 0
    with cf.ThreadPoolExecutor(a.workers) as ex:
        for r in ex.map(hard, hosts):
            n += 1
            if r.get("verdict") == "wb_family":
                fh.write(json.dumps(r, ensure_ascii=False) + "\n"); fh.flush()
                print("[WB] %s n=%s owners=%s" % (r["host"], r.get("n"), r.get("owners")), flush=True)
    fh.close()
    print("[+] %d host diperiksa -> %s" % (n, a.output))


if __name__ == "__main__":
    main()
