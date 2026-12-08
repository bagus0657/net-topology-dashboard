#!/usr/bin/env python3
"""Cek perangkat yang hanya terjangkau dari NOC, untuk topologi."""
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8123

# id -> (jenis, host, community/None, port)
TARGET = {
    "switch_a": ("snmp", "192.0.2.58:161", "COMMUNITY-PUBLIC"),
    "router_b": ("snmp", "192.0.2.50:161", "COMMUNITY-NOC"),
    "router_c": ("ping", "192.0.2.166", None),
    "olt_a": ("tcp", "192.0.2.162:2334", None),
    "client_probe_a": ("ping", "192.0.2.54", None),
    "pop_a_olt": ("snmp", "192.0.2.58:1163", "COMMUNITY-OLT"),
    "pop_a_switch": ("snmp", "192.0.2.58:1162", "COMMUNITY-PUBLIC"),
}





IFACE = {
    "metro_ln": "vlan-746_METRO-A",
    "metro_fs": "sfp1-B-TRANSIT-B",
    "metro_c": "sfp2-A-TRANSIT-C",
    "iptx_fs": "sfp1-B-TRANSIT-B",
    "transit_a": "sfp1-A-TRANSIT-A",
    "iiX_cyber": "vlan1702-IX-A",
}
IFACE_HOST = "192.0.2.1"
IFACE_COMM = "COMMUNITY-CACTI"
_peta_if = {}


def peta_iface():
    if _peta_if:
        return _peta_if
    try:
        out = subprocess.run(["snmpbulkwalk", "-v2c", "-c", IFACE_COMM, "-t", "4", "-r", "1",
                              "-On", "-Cr40", IFACE_HOST, "1.3.6.1.2.1.2.2.1.2"],
                             capture_output=True, text=True, timeout=30).stdout
        import re
        for line in out.splitlines():
            m = re.search(r"\.2\.2\.1\.2\.(\d+)\s*=\s*STRING:\s*\"?([^\"]*)\"?", line)
            if m:
                _peta_if[m.group(2).strip()] = m.group(1)
    except Exception:
        pass
    return _peta_if


def status_iface(nama):
    try:
        idx = peta_iface().get(nama)
        if not idx:
            return None
        out = subprocess.run(["snmpget", "-v2c", "-c", IFACE_COMM, "-t", "4", "-r", "1", "-Ovq",
                              IFACE_HOST, "1.3.6.1.2.1.2.2.1.8." + idx],
                             capture_output=True, text=True, timeout=10).stdout.strip()
        import re
        m = re.search(r"(\d+)", out)
        if not m:
            return None
        return "up" if int(m.group(1)) == 1 else "down"
    except Exception:
        return None


def ping_lewat_core(ip):
    import re
    try:
        import librouteros
        env = {}
        for ln in open("/etc/wanctl/creds/192.0.2.1.env"):
            ln = ln.strip()
            if not ln or ln.startswith("#") or "=" not in ln:
                continue
            k, v = ln.split("=", 1)
            env[k.strip()] = v.strip()
        api = librouteros.connect(host="192.0.2.1", port=int(env.get("API_PORT", 8728)),
                                  username=env.get("API_USER"), password=env.get("API_PASS"),
                                  timeout=8)
        try:
            res = list(api.rawCmd("/ping", "=address=" + ip, "=count=4"))
        finally:
            api.close()
        waktu = []
        for r in res:
            v = r.get("time")
            if not v:
                continue
            m = re.match(r"(?:(\d+)ms)?(?:(\d+)us)?$", str(v))
            if m:
                waktu.append(int(m.group(1) or 0) + int(m.group(2) or 0) / 1000.0)
        if waktu:
            return {"ms": round(sum(waktu) / len(waktu), 2), "loss": 0.0}
        return {"ms": None, "loss": 100.0}
    except Exception:
        return {"ms": None, "loss": 100.0}


def ukur_latensi(ip):
    import re
    try:
        r = subprocess.run(["ping", "-c", "3", "-W", "2", "-q", ip],
                           capture_output=True, text=True, timeout=12)
        out = r.stdout
        m = re.search(r"(\d+(?:\.\d+)?)% packet loss", out)
        loss = float(m.group(1)) if m else 100.0
        m2 = re.search(r"rtt min/avg/max/mdev = [\d.]+/([\d.]+)/", out)
        ms = float(m2.group(1)) if m2 else None
        return {"ms": ms, "loss": loss}
    except Exception:
        return {"ms": None, "loss": 100.0}


def snmp_ok(host, comm):
    try:
        r = subprocess.run(["snmpget", "-v2c", "-c", comm, "-t", "4", "-r", "1",
                            "-Ovq", host, "1.3.6.1.2.1.1.5.0"],
                           capture_output=True, text=True, timeout=8)
        return r.returncode == 0 and len(r.stdout.strip()) > 0
    except Exception:
        return False


def ping_ok(host):
    try:
        r = subprocess.run(["ping", "-c", "2", "-W", "1", "-q", host],
                           capture_output=True, text=True, timeout=6)
        return r.returncode == 0
    except Exception:
        return False


def tcp_ok(hostport):
    import socket
    host, _, port = hostport.partition(":")
    try:
        s = socket.create_connection((host, int(port)), timeout=4)
        s.close()
        return True
    except Exception:
        return False


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        hasil = {}
        for nama, (jenis, host, comm) in TARGET.items():
            if jenis == "snmp":
                ok = snmp_ok(host, comm)
            elif jenis == "tcp":
                ok = tcp_ok(host)
            else:
                ok = ping_ok(host)
            hasil[nama] = "up" if ok else "down"

        iface = {}
        for nama, ifname in IFACE.items():
            iface[nama] = status_iface(ifname)
        hasil["_iface"] = iface

        # gabungan perangkat POP POP-A
        if "pop_a_olt" in hasil and "pop_a_switch" in hasil:
            olt = hasil["pop_a_olt"]
            sw = hasil["pop_a_switch"]
            hasil["pop_a"] = "up" if (olt == "up" and sw == "up") else (
                "warn" if (olt == "up" or sw == "up") else "down")
        body = json.dumps(hasil).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    print("topo-noc jalan di", PORT, flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
