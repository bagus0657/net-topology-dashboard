# Topologi Jaringan — Live Network Topology Dashboard

Dashboard topologi jaringan yang menampilkan status perangkat secara **live** (ping / SNMP / TCP), lengkap dengan log kejadian, alarm suara, dan tautan cepat ke Grafana.

Dibuat untuk kebutuhan operasional NOC: satu layar untuk melihat kondisi backbone, metro link, dan perangkat pelanggan.

![Topology dashboard](screenshots/topology.png)

## Fitur

- Status live per node: **online / warning / down / belum dipantau**
- Tiga metode pengecekan:
  - `ping` (ICMP) untuk perangkat yang menjawab ping
  - `SNMP ifOperStatus` untuk link metro / interface router
  - `TCP connect` untuk perangkat yang memblokir ICMP
- **Anti false alarm**: warning harus 2x berturut, down harus 6x berturut (60 detik)
- **Log kejadian** + **alarm suara** saat node down / pulih
- **Failover check**: kalau IP utama mati, coba IP kedua (jalur cadangan)
- Tata letak otomatis (layered) dan bisa digeser manual lalu disimpan
- Warna jalur berbeda: jalur biasa, jalur metro, jalur revisi, jalur down
- Tombol ke dashboard Grafana (kiosk mode)
- Mode hanya-lihat dan mode admin dengan kunci
- Skala ringan: Python standard library + SVG/JS tanpa framework

## Arsitektur

```
                    ┌───────────────────────────┐
   Browser  ───────▶│  app.py (HTTP server)     │
   (SVG + JS)       │  - /            halaman    │
                    │  - /api/topology  data     │
                    │  - /api/layout    simpan   │
                    └────────────┬──────────────┘
                                 │
                    ┌────────────▼──────────────┐
                    │  poller (thread)          │
                    │  ping / snmpget / socket  │
                    └────────────┬──────────────┘
                                 │ HTTP
                    ┌────────────▼──────────────┐
                    │  topo_noc.py (opsional)   │
                    │  cek perangkat yang hanya │
                    │  terjangkau dari NOC      │
                    └───────────────────────────┘
```

`app.py` berjalan di server monitoring. Jika ada perangkat yang hanya bisa dijangkau dari server NOC (di balik NAT / ACL), jalankan `topo_noc.py` di NOC dan hubungkan lewat field `noc_id` / `noc_if` pada `topology.json`.

## Tampilan monitoring

![Traffic dashboard](screenshots/traffic.png)

## Struktur berkas

```
app.py                  server HTTP + poller
index.html              tampilan (SVG + vanilla JS)
topo_noc.py             pengecek tambahan di sisi NOC
topology.example.json   contoh konfigurasi (IP disamarkan)
systemd/topology.service
systemd/topo-noc.service
```

## Konfigurasi

Salin contoh lalu sesuaikan:

```bash
cp topology.example.json topology.json
```

Contoh node:

```json
{
  "id": "core_a",
  "label": "EDGE-A",
  "kind": "router",
  "ip": "192.0.2.10",
  "ket": "edge router",
  "x": 200,
  "y": 220
}
```

Jenis node (`kind`): `cloud`, `metro`, `router`, `switch`, `client`.

Metode cek tambahan pada node:

```json
{ "snmp":   { "host": "192.0.2.10", "community": "public", "ifname": "sfp1" } }
{ "cek_tcp": ["192.0.2.10:8291", "192.0.2.11:8728"] }
{ "noc_id": "switch_core" }
{ "noc_if": "metro_ln" }
{ "state_paksa": "up" }
```

> `noc_id` / `noc_if` mengambil status dari layanan `topo_noc.py` (port 8123).

## Menjalankan

```bash
python3 app.py          # default port 8088
```

Buka `http://IP-SERVER:8088/`.

Mode hanya-lihat (default) dan mode admin:

```
http://IP-SERVER:8088/                      -> hanya lihat
http://IP-SERVER:8088/?admin=KUNCI-ANDA     -> bisa geser & simpan
```

Kunci disimpan di `app.py` (`TOPO_KEY`) dan diverifikasi di server saat menyimpan tata letak.

## Systemd

```bash
sudo cp systemd/topology.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now topology
```

## Catatan keamanan

- Ganti `TOPO_KEY` sebelum dipakai.
- Jangan commit `topology.json` asli (berisi IP dan nama pelanggan) — gunakan `.gitignore`.
- Batasi akses port 8088 / 8123 dengan firewall.
- Kredensial SNMP sebaiknya read-only dan disimpan di luar repo.

## Lisensi

MIT — lihat [LICENSE](LICENSE).
