#!/usr/bin/env python3
"""
gen_portsweep.py — port sweep on-the-fly tanpa file target besar.

Mode:
  IP_MODE=sample  -> ambil SAMPLE_N IP acak (deterministik per seed) dari semua prefix
  IP_MODE=all     -> semua IP

  PORT_RANGE="1-10000" atau "8000,8080"

Shard: IP ke-i diproses hanya kalau (i % SHARDS == SHARD)
"""
import asyncio, aiohttp, json, os, random, re, ipaddress

PREFIX_JSON = os.environ.get("PREFIX_JSON", "alibaba_pfx.json")
SHARD = int(os.environ.get("SHARD", "0"))
SHARDS = int(os.environ.get("SHARDS", "20"))
IP_MODE = os.environ.get("IP_MODE", "sample")
SAMPLE_N = int(os.environ.get("SAMPLE_N", "2000"))
SEED = int(os.environ.get("SEED", "1337"))
PORT_RANGE = os.environ.get("PORT_RANGE", "1-10000")
OUT = os.environ.get("OUT", f"ps_hits_{SHARD}.jsonl")
CONC = int(os.environ.get("CONC", "900"))
TO = float(os.environ.get("TO", "1.0"))

MODELMARK = re.compile(
    r'("object"\s*:\s*"list"|"data"\s*:\s*\[|"models"\s*:\s*\[|owned_by'
    r'|"id"\s*:\s*"[^"]*(gpt|qwen|claude|deepseek|llama|glm|minimax|kimi|mistral|gemma|phi))',
    re.I)
AUTHMARK = re.compile(r'(unauthor|api.?key|authenticat|invalid.?token|missing.?key|permission)', re.I)


def ports():
    if "-" in PORT_RANGE and "," not in PORT_RANGE:
        a, b = PORT_RANGE.split("-")
        return list(range(int(a), int(b) + 1))
    return [int(x) for x in PORT_RANGE.split(",")]


def ips():
    pfx = json.load(open(PREFIX_JSON))
    if IP_MODE == "sample":
        random.seed(SEED)
        out = []
        per = max(1, SAMPLE_N // len(pfx))
        for p in pfx:
            try:
                net = ipaddress.ip_network(p, strict=False)
            except Exception:
                continue
            n = net.num_addresses
            if n <= 2:
                continue
            for _ in range(min(per, n - 2)):
                out.append(str(net.network_address + random.randint(1, n - 2)))
        random.shuffle(out)
        return out[:SAMPLE_N]
    return _ips_all(pfx)


def _ips_all(pfx):
    for p in pfx:
        try:
            net = ipaddress.ip_network(p, strict=False)
        except Exception:
            continue
        for ip in net:
            yield str(ip)


fo = None
fl = None
q = None
stat = {"tested": 0, "open": 0, "locked": 0}


async def worker(session):
    while True:
        item = await q.get()
        if item is None:
            q.task_done()
            break
        ip, port = item
        stat["tested"] += 1
        try:
            async with session.get(f"http://{ip}:{port}/v1/models",
                                   timeout=aiohttp.ClientTimeout(total=TO)) as r:
                if r.status == 200:
                    body = (await r.text(errors="ignore"))[:3000]
                    if MODELMARK.search(body):
                        fo.write(json.dumps({"ip": ip, "port": port, "status": 200,
                                             "body": body[:1200], "locked": False}) + "\n")
                        fo.flush()
                        stat["open"] += 1
                        print(f"[OPEN] {ip}:{port}", flush=True)
                elif r.status in (401, 402, 403):
                    body = (await r.text(errors="ignore"))[:1500]
                    if AUTHMARK.search(body) or len(body) < 700:
                        fl.write(json.dumps({"ip": ip, "port": port, "status": r.status,
                                             "body": body[:500], "locked": True}) + "\n")
                        fl.flush()
                        stat["locked"] += 1
        except Exception:
            pass
        q.task_done()


async def main():
    global fo, fl, q
    fo = open(OUT, "a")
    fl = open(OUT + ".locked", "a")
    P = ports()
    iplist = ips()
    if not isinstance(iplist, list):
        iplist = list(iplist)
    # shard IP
    my = [ip for i, ip in enumerate(iplist) if i % SHARDS == SHARD]
    total = len(my) * len(P)
    print(f"[*] shard {SHARD}/{SHARDS} ip={len(my):,} ports={len(P)} targets={total:,}", flush=True)
    q = asyncio.Queue(maxsize=CONC * 8)
    conn = aiohttp.TCPConnector(limit=CONC, ttl_dns_cache=600, force_close=True)
    async with aiohttp.ClientSession(connector=conn, headers={"User-Agent": "Mozilla/5.0"}) as s:
        workers = [asyncio.create_task(worker(s)) for _ in range(CONC)]
        for n, ip in enumerate(my):
            for port in P:
                await q.put((ip, port))
            if (n + 1) % 50 == 0:
                print(f"[*] {n+1}/{len(my)} ip fed tested={stat['tested']:,} open={stat['open']} locked={stat['locked']}", flush=True)
        for _ in workers:
            await q.put(None)
        await asyncio.gather(*workers)
    print(f"[+] DONE shard={SHARD} tested={stat['tested']:,} open={stat['open']} locked={stat['locked']}", flush=True)


asyncio.run(main())
