# Cyclops 👁️

self-hosted dashboard for monitoring your Docker containers — complete with real-time logs, container stats, geo-location mapping

---

## 🔍 Features

- Live per-container CPU, memory, PIDs and uptime
- Exit-IP geolocation on a Leaflet map (cached for 10 minutes), so you can see which containers go through the VPN
- Last 100 log lines per container
- Restart button per container
- Docker host summary
- Basic-auth login

Containers are discovered automatically from the dashboard's own Compose project. Set `CONTAINERS` (comma-separated) to override.

---

## 🐳 Running

It's built and started as part of the main stack; see the [main README](../README.md). It needs `DASHBOARD_PASSWORD` set in `.env`.

---

## ⚙️ Configuration

| Variable | Default | Purpose |
|----------|---------|---------|
| `DASHBOARD_USER` | `admin` | Login user |
| `DASHBOARD_PASSWORD` | — (required) | Login password |
| `CONTAINERS` | all in this Compose project | Comma-separated list of containers to show |
| `GEO_CACHE_SECONDS` | `600` | How long exit-IP lookups are cached |

---

## 🛠 Tech Stack
- Python, Flask and Gunicorn
- Docker SDK for Python, via `/var/run/docker.sock`
- Leaflet.js and OpenStreetMap

---

## 🧪 Dev Mode
```bash
cd ip-checker
pip install -r requirements.txt
DASHBOARD_PASSWORD=dev python app.py
```
Runs on `http://127.0.0.1:5000` and needs access to a Docker socket.
