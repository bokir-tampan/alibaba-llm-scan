#!/usr/bin/env python3
"""
gen_probe.py — generate target IP secara on-the-fly, tanpa file target.

Mode full-sweep: iterasi SEMUA IP di semua prefix, ambil yang (idx % SHARDS == SHARD),
uji di semua PORT. 100% coverage, tanpa dedupe file (dedupe pakai set IP yg sudah ada
kalau SKIP_FILE diset).

Env:
  SHARD      : index shard (0..SHARDS-1)
  SHARDS     : jumlah shard total
  PORTS      : "8000,8080,11434"
  PREFIX_JSON: path cn_prefixes.json
  SKIP_FILE  : optional, file berisi ip:port yang sudah pernah discan
  OUT        : output jsonl hits
  CONC       : concurrency (default 800)
  TO         : timeout detik (default 1.5)
"""
import asyncio, aiohttp, json, os, re, sys, ipaddress

SHARD = int(os.environ.get("SHARD", "0"))
SHARDS = int(os.environ.get("SHARDS", "16"))
PORTS = [int(x) for x in os.environ.get("PORTS", "8000,8080,11434").split(",")]
PREFIX_JSON = os.environ.get("PREFIX_JSON", "cn_prefixes.json")
SKIP_FILE = os.environ.get("SKIP_FILE", "")
OUT = os.environ.get("OUT", f"hits_{SHARD}.jsonl")
CONC = int(os.environ.get("CONC", "800"))
TO = float(os.environ.get("TO", "1.5"))

MODELMARK = re.compile(
    r'("object"\s*:\s*"list"|"data"\s*:\s*\[|"models"\s*:\s*\[|owned_by'
    r'|"id"\s*:\s*"[^"]*(gpt|qwen|claude|deepseek|llama|glm|minimax|kimi|mistral|gemma|phi))',
    re.I)
AUTHMARK = re.compile(r'(unauthor|api.?key|authenticat|invalid.?token|missing.?key|permission)', re.I)

skip = set()
if SKIP_FILE and os.path.exists(SKIP_FILE):
    for l in open(SKIP_FILE, errors="replace"):
        l = l.strip()
        if l:
            skip.add(l)

fo = open(OUT, "a")
fl = open(OUT + ".locked", "a")
q = None
stat = {"open": 0, "locked": 0, "tested": 0}


async def worker(session):
    while True:
        item = await q.get()
        if item is None:
            q.task_done()
            break
        ip, port = item
        stat["tested"] += 1
        try:
            async with session.get(
                f"http://{ip}:{port}/v1/models",
                timeout=aiohttp.ClientTimeout(total=TO),
            ) as r:
                if r.status == 200:
                    body = (await r.text(errors="ignore"))[:4000]
                    if MODELMARK.search(body):
                        fo.write(json.dumps({"ip": ip, "port": port, "status": 200,
                                             "body": body[:1500], "locked": False}) + "\n")
                        fo.flush()
                        stat["open"] += 1
                elif r.status in (401, 402, 403):
                    body = (await r.text(errors="ignore"))[:2000]
                    if AUTHMARK.search(body) or len(body) < 800:
                        fl.write(json.dumps({"ip": ip, "port": port, "status": r.status,
                                             "body": body[:600], "locked": True}) + "\n")
                        fl.flush()
                        stat["locked"] += 1
        except Exception:
            pass
        q.task_done()


def ip_iter():
    """iterasi semua IP di semua prefix, filter per shard"""
    d = json.load(open(PREFIX_JSON))
    idx = 0
    for name, pfx in d.items():
        for p in pfx:
            try:
                net = ipaddress.ip_network(p, strict=False)
            except Exception:
                continue
            if net.version != 4:
                continue
            for ip in net:
                s = str(ip)
                if idx % SHARDS == SHARD:
                    yield s
                idx += 1


async def main():
    global q
    q = asyncio.Queue(maxsize=CONC * 8)
    conn = aiohttp.TCPConnector(limit=CONC, ttl_dns_cache=600, force_close=True)
    print(f"[*] shard {SHARD}/{SHARDS} ports={PORTS} CONC={CONC} TO={TO}", flush=True)
    async with aiohttp.ClientSession(connector=conn, headers={"User-Agent": "Mozilla/5.0"}) as s:
        workers = [asyncio.create_task(worker(s)) for _ in range(CONC)]
        n = 0
        for ip in ip_iter():
            for port in PORTS:
                key = f"{ip}:{port}"
                if key in skip:
                    continue
                await q.put((ip, port))
            n += 1
            if n % 100000 == 0:
                print(f"[*] {n:,} IP fed | tested={stat['tested']:,} open={stat['open']} locked={stat['locked']}", flush=True)
        for _ in workers:
            await q.put(None)
        await asyncio.gather(*workers)
    print(f"[+] DONE shard={SHARD} ip={n:,} tested={stat['tested']:,} open={stat['open']} locked={stat['locked']}", flush=True)


asyncio.run(main())
