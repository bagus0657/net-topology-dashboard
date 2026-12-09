# Monitoring stack (contoh)

Prometheus + Grafana + SNMP exporter untuk memantau perangkat jaringan (contoh: MikroTik).

## Menjalankan

```bash
cd monitoring
docker compose up -d
```

| Layanan | URL |
|---|---|
| Grafana | http://localhost:3000 (admin/admin) |
| Prometheus | http://localhost:9090 |
| SNMP exporter | http://localhost:9116 |

## Menyesuaikan perangkat

1. Edit `prometheus.yml` — ganti `192.0.2.10` dengan IP perangkat Anda.
2. Edit `snmp.yml` — sesuaikan community SNMP (default `public`).
3. Restart: `docker compose restart prometheus snmp-exporter`.

## Dashboard

Dashboard contoh otomatis dimuat dari `grafana/dashboards/`.
Untuk menambah dashboard sendiri:

- **UI**: Grafana → Dashboards → New → Import → paste JSON
- **Provisioning**: taruh file `.json` di `grafana/dashboards/` lalu tunggu 30 detik

## Catatan keamanan

- Ganti `GF_SECURITY_ADMIN_PASSWORD` sebelum dipakai di produksi.
- Jangan buka port 3000/9090 ke internet tanpa autentikasi.
- Gunakan community SNMP read-only.
