#!/usr/bin/env python3
"""Server topologi live the ISP - ping langsung + API JSON."""

import json
import os
import urllib.request
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE = os.path.dirname(os.path.abspath(__file__))
CFG = os.path.join(BASE, "topology.json")
LAYOUT = os.path.join(BASE, "layout.json")
PORT = 8088
INTERVAL = 10
TOPO_KEY = "ganti-kunci-ini"

_status = {}
_events = []
_gagal = {}
_kuning = {}
_lock = threading.Lock()
_updated = 0.0


def ping(ip):
    if not ip:
        return {"state": "unknown", "latency": None, "loss": None}
    try:
        out = subprocess.run(
            ["ping", "-c", "2", "-W", "1", "-q", ip],
            capture_output=True, text=True, timeout=6).stdout
    except Exception:
        return {"state": "down", "latency": None, "loss": 100.0}

    m = re.search(r"(\d+(?:\.\d+)?)% packet loss", out)
    loss = float(m.group(1)) if m else 100.0
    m2 = re.search(r"rtt min/avg/max/mdev = [\d.]+/([\d.]+)/", out)
    lat = float(m2.group(1)) if m2 else None

    if loss >= 100 or lat is None:
        return {"state": "down", "latency": None, "loss": loss}
    state = "up" if loss == 0 else "warn"
    return {"state": state, "latency": round(lat, 2), "loss": loss}


_ifcache = {}


def snmp_walk(host, comm, oid):
    out = subprocess.run(["snmpbulkwalk", "-v2c", "-c", comm, "-t", "4", "-r", "1",
                          "-On", "-Cr40", host, oid],
                         capture_output=True, text=True, timeout=40).stdout
    return out


def peta_iface(host, comm):
    kunci = (host, comm)
    if kunci in _ifcache:
        return _ifcache[kunci]
    data = {}
    out = snmp_walk(host, comm, "1.3.6.1.2.1.2.2.1.2")
    for line in out.splitlines():
        m = re.match(r"\.([\d.]+)\.2\.2\.1\.2\.(\d+)\s*=\s*(?:STRING:\s*)?\"?([^\"]*)\"?", line)
        if m:
            data[m.group(3).strip()] = m.group(2)
    _ifcache[kunci] = data
    return data


def cek_iface(host, comm, nama):
    peta = peta_iface(host, comm)
    idx = peta.get(nama)
    if not idx:
        for k, v in peta.items():
            if k.lower() == str(nama).lower():
                idx = v
                break
    if not idx:
        return {"state": "unknown", "latency": None, "loss": None}
    out = subprocess.run(["snmpget", "-v2c", "-c", comm, "-t", "4", "-r", "1", "-Ovq",
                          host, "1.3.6.1.2.1.2.2.1.8." + idx],
                         capture_output=True, text=True, timeout=20).stdout.strip()
    m = re.search(r"(\d+)", out)
    if not m:
        return {"state": "unknown", "latency": None, "loss": None}
    kode = int(m.group(1))
    state = {1: "up", 2: "down", 3: "warn"}.get(kode, "unknown")
    return {"state": state, "latency": None, "loss": None}


def cek_tcp(host, port):
    import socket
    t0 = time.time()
    try:
        s = socket.create_connection((host, int(port)), timeout=4)
        s.close()
        return {"state": "up", "latency": round((time.time()-t0)*1000, 1), "loss": 0.0}
    except Exception:
        return {"state": "down", "latency": None, "loss": 100.0}


NOC_API = os.environ.get("NOC_API", "http://NOC-IP:8123/status")


_cache_noc = {"t": 0, "d": {}}


def status_noc():
    sekarang = time.time()
    if sekarang - _cache_noc["t"] < 8 and _cache_noc["d"]:
        return _cache_noc["d"]
    try:
        with urllib.request.urlopen(NOC_API, timeout=25) as r:
            d = json.loads(r.read().decode())
            _cache_noc["t"] = sekarang
            _cache_noc["d"] = d
            return d
    except Exception:
        return _cache_noc["d"] or {}


def baca_cfg():
    with open(CFG, encoding="utf-8") as f:
        return json.load(f)


def poller():
    global _updated
    ex = ThreadPoolExecutor(max_workers=16)
    while True:
        try:
            cfg = baca_cfg()
            def periksa(n):
                ni = n.get("noc_if")
                if ni:
                    st = status_noc().get("_iface", {}).get(ni)
                    if st:
                        return {"state": st, "latency": None, "loss": None}
                nc = n.get("noc_id")
                if nc:
                    st_noc = status_noc()
                    if nc in st_noc:
                        return {"state": st_noc[nc], "latency": None, "loss": None}
                if n.get("state_paksa"):
                    return {"state": n["state_paksa"], "latency": None, "loss": None}
                s = n.get("snmp")
                if s:
                    try:
                        return cek_iface(s["host"], s["community"], s["ifname"])
                    except Exception:
                        return {"state": "unknown", "latency": None, "loss": None}
                daftar = n.get("cek_tcp")
                if daftar:
                    for hp in daftar:
                        host, _, port = hp.partition(":")
                        hasil = cek_tcp(host, port or "80")
                        if hasil["state"] == "up":
                            return hasil
                    return {"state": "down", "latency": None, "loss": 100.0}
                utama = ping(n.get("ping") or n.get("ip"))
                if utama["state"] == "down" and n.get("ip2") and "/" not in str(n["ip2"]):
                    cadangan = ping(n["ip2"])
                    if cadangan["state"] == "up":
                        cadangan["ket_tambahan"] = "via Jakarta"
                        return cadangan
                return utama

            hasil = list(ex.map(periksa, cfg.get("nodes", [])))
            baru = {}
            for n, h in zip(cfg.get("nodes", []), hasil):
                baru[n["id"]] = h
            with _lock:
                # konfirmasi 2x sebelum DOWN (hindari false alarm ICMP)
                for nid, st in list(baru.items()):
                    if st.get("state") == "warn":
                        _kuning[nid] = _kuning.get(nid, 0) + 1
                        if _kuning[nid] < 2:
                            st["state"] = "up"
                    else:
                        _kuning[nid] = 0
                    if st.get("state") == "down":
                        _gagal[nid] = _gagal.get(nid, 0) + 1
                        if _gagal[nid] < 6:
                            st["state"] = "warn"
                            st["ket_tambahan"] = "cek ulang (%d/6)" % _gagal[nid]
                    else:
                        _gagal[nid] = 0
                for n in cfg.get("nodes", []):
                    lama_state = (_status.get(n["id"]) or {}).get("state")
                    baru_state = (baru.get(n["id"]) or {}).get("state")
                    if lama_state and baru_state and lama_state != baru_state:
                        _events.append({
                            "t": time.time(),
                            "label": n.get("label") or n["id"],
                            "id": n["id"],
                            "dari": lama_state,
                            "ke": baru_state,
                        })
                        del _events[:-200]
                _status.clear()
                _status.update(baru)
                _updated = time.time()
        except Exception as e:
            print("poller error:", e, flush=True)
        time.sleep(INTERVAL)


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def kirim(self, code, body, ctype="application/json"):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if self.path.startswith("/api/layout"):
            if self.headers.get("X-Topo-Key") != TOPO_KEY:
                self.kirim(403, json.dumps({"ok": False, "error": "kunci salah"}))
                return
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n) if n else b"{}"
            try:
                data = json.loads(raw.decode("utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("format harus objek")
                with open(LAYOUT, "w", encoding="utf-8") as f:
                    json.dump(data, f)
                self.kirim(200, json.dumps({"ok": True, "jumlah": len(data)}))
            except Exception as e:
                self.kirim(400, json.dumps({"ok": False, "error": str(e)[:80]}))
            return
        self.kirim(404, "{}")

    def do_GET(self):
        jalur = self.path.split("?", 1)[0]
        if jalur.startswith("/api/cekkunci"):
            from urllib.parse import parse_qs
            q = parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
            ok = (q.get("k", [""])[0] == TOPO_KEY)
            self.kirim(200 if ok else 403, json.dumps({"ok": ok}))
            return
        if jalur.startswith("/api/topology"):
            cfg = baca_cfg()
            with _lock:
                st = dict(_status)
                upd = _updated
            nodes = []
            for n in cfg.get("nodes", []):
                d = dict(n)
                d.update(st.get(n["id"], {"state": "unknown", "latency": None, "loss": None}))
                nodes.append(d)
            posisi = {}
            if os.path.exists(LAYOUT):
                try:
                    with open(LAYOUT, encoding="utf-8") as f:
                        posisi = json.load(f)
                except Exception:
                    posisi = {}
            out = {
                "judul": cfg.get("judul"),
                "subjudul": cfg.get("subjudul"),
                "updated": upd,
                "nodes": nodes,
                "links": cfg.get("links", []),
                "posisi": posisi,
                "log": list(_events)[-60:][::-1],
            }
            self.kirim(200, json.dumps(out))
            return
        if jalur in ("/", "/index.html", "/topology"):
            p = os.path.join(BASE, "index.html")
            if os.path.exists(p):
                with open(p, "rb") as f:
                    self.kirim(200, f.read(), "text/html")
            else:
                self.kirim(404, "index.html belum ada", "text/plain")
            return
        self.kirim(404, "{}")


if __name__ == "__main__":
    threading.Thread(target=poller, daemon=True).start()
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), H)
    print("topologi jalan di port", PORT, flush=True)
    srv.serve_forever()
