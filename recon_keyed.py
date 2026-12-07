#!/usr/bin/env python3
"""recon_keyed.py — recon 1-per-1 host ber-auth (401/403).

Per host yang dikumpulkan (semua read-only, tanpa credential):
  - server / x-powered-by / title halaman root
  - produk: new-api / one-api / vllm / ollama / litellm / openwebui / flowise / langflow / lain
  - /api/status → system_name, version, register_enabled, email_verification,
    turnstile_check, oauth flags, quota_per_unit, bonus mention
  - status /v1/models, /api/user/self, /api/channel, /api/token, /api/user/register (GET only)
  - endpoint admin yang bocor: /api/status/version, /metrics, /healthz
  - verdict: register_open / register_gated / oauth_only / panel_leak / plain_key / dead

Output: satu baris json per host.
"""
import argparse, json, re, socket, ssl, sys, threading, time
import urllib.request, urllib.error
import concurrent.futures as cf

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
      "Accept": "application/json, text/html;q=0.9,*/*;q=0.8"}
HARD = int(__import__("os").environ.get("RECON_HARD", "45"))

PRODUCT_SIG = [
    ("new-api",   re.compile(r"new-?api|New API|newapi", re.I)),
    ("one-api",   re.compile(r"one-?api|One API", re.I)),
    ("vllm",      re.compile(r"vllm", re.I)),
    ("ollama",    re.compile(r"ollama", re.I)),
    ("litellm",   re.compile(r"litellm", re.I)),
    ("openwebui", re.compile(r"open\s*webui|open-webui", re.I)),
    ("flowise",   re.compile(r"flowise", re.I)),
    ("langflow",  re.compile(r"langflow", re.I)),
    ("dify",      re.compile(r"dify", re.I)),
    ("fastgpt",   re.compile(r"fastgpt", re.I)),
    ("gradio",    re.compile(r"gradio", re.I)),
    ("lmstudio",  re.compile(r"lm\s*studio", re.I)),
    ("sglang",    re.compile(r"sglang", re.I)),
    ("xinference",re.compile(r"xinference", re.I)),
]
BONUS = re.compile(r"(free|bonus|credit|赠送|免费|签到|额度|注册即送|每日签到)", re.I)


def http(url, timeout=8, method="GET", data=None):
    req = urllib.request.Request(url, data=data, headers=UA, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(120000).decode("utf-8", "ignore")
            return r.status, dict(r.headers), body
    except urllib.error.HTTPError as e:
        try:
            body = e.read(60000).decode("utf-8", "ignore")
        except Exception:
            body = ""
        try:
            hdr = dict(e.headers)
        except Exception:
            hdr = {}
        return e.code, hdr, body
    except Exception as e:
        return 0, {}, str(e)[:60]


def probe(host, port):
    b = "http://%s:%s" % (host, port)
    rec = {"host": "%s:%s" % (host, port), "ip": host, "port": int(port)}
    t0 = time.time()

    s, h, body = http(b + "/", timeout=6)
    if s == 0:
        rec["verdict"] = "dead"
        rec["err"] = body
        return rec
    rec["root_status"] = s
    rec["server"] = h.get("Server") or h.get("server") or ""
    rec["powered"] = h.get("X-Powered-By") or ""
    m = re.search(r"<title>([^<]{0,80})</title>", body or "", re.I)
    if m:
        rec["title"] = m.group(1).strip()
    blob = " ".join([rec.get("server", ""), rec.get("powered", ""), rec.get("title", ""), (body or "")[:4000]])
    for name, rx in PRODUCT_SIG:
        if rx.search(blob):
            rec["product"] = name
            break

    # new-api / one-api status
    s2, _, b2 = http(b + "/api/status", timeout=6)
    if s2 == 200 and b2.strip().startswith("{"):
        try:
            d = json.loads(b2)
            d = d.get("data") if isinstance(d.get("data"), dict) else d
            keep = ("system_name", "version", "register_enabled", "email_verification",
                    "turnstile_check", "github_oauth", "linuxdo_oauth", "wechat_login",
                    "telegram_oauth", "oidc_enabled", "discord_oauth", "quota_per_unit",
                    "password_login", "password_register", "sms_verification", "top_up_link")
            info = {k: d.get(k) for k in keep if k in d}
            rec["status_api"] = info
            rec.setdefault("product", "new-api")
            texts = []
            for a in (d.get("announcements") or [])[:8]:
                c = a.get("content") if isinstance(a, dict) else str(a)
                texts.append(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c or "")).strip())
            bm = [t[:160] for t in texts if BONUS.search(t)][:2]
            if bm:
                rec["bonus"] = bm
        except Exception:
            rec["status_raw"] = b2[:120]

    # version / metrics / health
    for path, key in (("/api/status/version", "ver_api"), ("/metrics", "metrics"),
                      ("/healthz", "healthz"), ("/version", "ver_root")):
        s3, _, b3 = http(b + path, timeout=5)
        if s3 == 200 and len(b3) < 4000:
            rec[key] = {"s": s3, "b": b3[:200]}

    # auth surface
    for path, key in (("/v1/models", "models"), ("/api/user/self", "self"),
                      ("/api/channel", "channel"), ("/api/token", "token"),
                      ("/api/user/register", "reg_get"), ("/api/user/login", "login_get")):
        s4, _, b4 = http(b + path, timeout=5)
        rec[key] = s4
        if s4 == 200 and b4.strip()[:1] in "{[" and len(b4) < 20000:
            low = b4.lower()
            if any(x in low for x in ("sk-", "access_token", "quota", "channel", "username")):
                rec[key + "_leak"] = b4[:300]

    info = rec.get("status_api") or {}
    oauth = [k for k in ("github_oauth", "linuxdo_oauth", "wechat_login",
                         "telegram_oauth", "oidc_enabled", "discord_oauth") if info.get(k)]
    if oauth:
        rec["oauth"] = oauth
    if info.get("register_enabled"):
        easy = not info.get("email_verification") and not info.get("turnstile_check")
        rec["verdict"] = "register_open" if easy else "register_gated"
    elif oauth:
        rec["verdict"] = "oauth_only"
    elif any(rec.get(k) == 200 for k in ("channel", "token", "self")):
        rec["verdict"] = "panel_leak"
    elif rec.get("models") in (401, 403):
        rec["verdict"] = "plain_key"
    else:
        rec["verdict"] = "unknown"
    rec["ms"] = int((time.time() - t0) * 1000)
    return rec


def probe_hard(host, port):
    box = {}

    def run():
        try:
            box["r"] = probe(host, port)
        except Exception as e:
            box["r"] = {"host": "%s:%s" % (host, port), "verdict": "error",
                        "err": type(e).__name__}

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(HARD)
    return box.get("r") or {"host": "%s:%s" % (host, port), "verdict": "timeout"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True)
    ap.add_argument("--workers", type=int, default=30)
    ap.add_argument("--output", default="recon.jsonl")
    a = ap.parse_args()

    targets = []
    for ln in open(a.file):
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        h = ln.split("\t")[0].strip()
        if ":" not in h:
            continue
        ip, _, p = h.partition(":")
        if not p.isdigit():
            continue
        targets.append((ip, p))
    print("[*] %d target" % len(targets), flush=True)

    fh = open(a.output, "w")
    n = 0
    with cf.ThreadPoolExecutor(a.workers) as ex:
        for r in ex.map(lambda t: probe_hard(*t), targets):
            n += 1
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
            if n % 50 == 0:
                fh.flush()
            if r.get("verdict") in ("register_open", "panel_leak", "oauth_only"):
                print("[%s] %s %s %s" % (r["verdict"], r["host"],
                      r.get("product") or "", (r.get("status_api") or {}).get("system_name") or ""), flush=True)
    fh.close()
    print("[+] selesai %d host -> %s" % (n, a.output))


if __name__ == "__main__":
    main()
