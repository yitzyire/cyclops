# Cyclops — Docker Media Stack 📦

A self-hosted media stack run with Docker Compose. It wires up **Jellyfin**, **Sonarr**, **Radarr**, **Prowlarr**, **qBittorrent**, **NZBGet** and **Jellyseerr** on one private bridge network, with all config and media stored on NFS, plus a small Flask dashboard (**IP Checker**) to keep an eye on them.

An optional VPN variant routes the download and indexer containers through Gluetun.

---

## 🔧 Services

| Service         | Purpose                                         | Port   |
|-----------------|-------------------------------------------------|--------|
| **Jellyfin**    | Media server for streaming movies and TV        | `8096` |
| **Jellyseerr**  | Request UI linked to Jellyfin                   | `5055` |
| **Sonarr**      | Tracks and organises TV series                  | `8989` |
| **Radarr**      | Tracks and organises movies                     | `7878` |
| **Prowlarr**    | Indexer manager for Sonarr/Radarr               | `9696` |
| **qBittorrent** | Download client                                 | `8080` |
| **NZBGet**      | Usenet download client                          | `6789` |
| **IP Checker**  | Dashboard: container stats, logs, restart, exit-IP map | `5000` |

All services share the `media_net` bridge, so they reach each other by container name (for example `http://jellyfin:8096`).

---

## 📁 Layout

```
cyclops/
├── docker-compose.yml   # Main stack (no VPN)
├── .env.example         # Copy to .env and fill in
├── check_add.sh         # Prints each container's public IP
├── ip-checker/          # Flask dashboard (built locally)
│   ├── app.py
│   ├── Dockerfile
│   ├── requirements.txt
│   └── templates/index.html
└── vpn/
    ├── main.yaml        # Same stack, downloads routed via Gluetun (WireGuard)
    ├── layer3tun.yaml   # WIP: macvlan + L3 VPN gateway instead of Gluetun
    └── README.md
```

---

## 🗂️ Storage (NFS)

Everything persists on NFS, attached in two ways:

| Method | Used by | Requires |
|--------|---------|----------|
| Docker NFS volumes (`driver_opts`, NFSv4) | Jellyfin config/cache, qBittorrent, NZBGet config/queue, Jellyseerr, and the shared `movies` / `series` volumes | `NFS_SERVER_IP` in `.env`, and exports named `/movies`, `/series`, `/jellyfin_config`, etc. on the server |
| Host bind mounts under `${CONFIG_DIR}` | Prowlarr, Sonarr, Radarr config | The NFS share already mounted on the host, and `CONFIG_DIR` pointing at it |

> If `CONFIG_DIR` is unset, Compose substitutes an empty string and those configs land in `/prowlarr/config` etc. at the host's root, not on NFS.

---

## ⚙️ Environment

Copy `.env.example` to `.env` and fill it in. `.env` is git-ignored — never commit it.

| Variable | Used by | Notes |
|----------|---------|-------|
| `PUID`, `PGID` | all | User/group the containers run as |
| `TZ` | all | e.g. `Europe/London` |
| `NFS_SERVER_IP` | Docker NFS volumes | Address of the NFS server |
| `CONFIG_DIR` | Prowlarr, Sonarr, Radarr | Host path where the NFS share is mounted |
| `JELLYFIN_API_KEY` | Jellyseerr | Create in Jellyfin → Dashboard → API Keys |
| `DASHBOARD_USER`, `DASHBOARD_PASSWORD` | IP Checker | Basic-auth login. The stack won't start without a password |
| `DASHBOARD_CONTAINERS` | IP Checker | Optional comma-separated list; defaults to every container in the stack |
| `WIREGUARD_PRIVATE_KEY` | VPN variant only | From your VPN provider |
| `COUNTRY_LOCATION`, `COUNTRY_CITY`, `COUNTRY_NUMBER` | VPN variant only | Gluetun server selection |
| `FIREWALL_OUTBOUND_SUBNETS` | VPN variant only | LAN subnets allowed to bypass the tunnel |

---

## 🚀 Quickstart

1. **Mount the NFS share on the host** at the path you'll use for `CONFIG_DIR`.

2. **Clone and configure**
   ```bash
   git clone https://github.com/yitzyire/cyclops.git
   cd cyclops
   cp .env.example .env
   nano .env
   ```

3. **Start the stack**
   ```bash
   docker compose up --build -d
   ```

4. **Open the dashboard** at [http://localhost:5000](http://localhost:5000), or Jellyfin at [http://localhost:8096](http://localhost:8096).

### VPN variant

To route qBittorrent, NZBGet, Prowlarr, Sonarr and Radarr through Gluetun (WireGuard) instead:

```bash
docker compose -f vpn/main.yaml --env-file .env up -d
```

Those containers use `network_mode: service:gluetun`, so their ports are published on the `gluetun` container. Gluetun also joins `media_net`, so Jellyseerr and Jellyfin can still reach Sonarr and Radarr at `http://gluetun:8989` and `http://gluetun:7878` (not `sonarr`/`radarr`). The VPN variant doesn't include IP Checker. See [vpn/README.md](vpn/README.md).

How a download flows, using Eweka as the Usenet provider:

```mermaid
flowchart LR
  subgraph host["Docker host"]
    subgraph lan["media_net (LAN side)"]
      jellyseerr[Jellyseerr]
      jellyfin[Jellyfin]
    end
    subgraph vpn["Gluetun network namespace"]
      arr["Sonarr / Radarr<br/>pick a release"]
      prowlarr["Prowlarr<br/>searches indexers"]
      nzbget["NZBGet<br/>downloads articles"]
    end
  end
  proton["ProtonVPN server<br/>WireGuard tunnel exit"]
  indexers["Usenet indexers<br/>provide NZB files"]
  eweka["Eweka<br/>NNTP over TLS :563"]
  nfs[("NFS server<br/>movies, series, configs")]

  jellyseerr -->|"request via gluetun:8989 / :7878"| arr
  arr --> prowlarr
  arr -->|"send NZB"| nzbget
  prowlarr --> proton
  nzbget --> proton
  proton --> indexers
  proton --> eweka
  nzbget -->|"write files"| nfs
  nfs -->|"stream"| jellyfin
```

Everything inside the Gluetun namespace leaves through the WireGuard tunnel, so Eweka and the indexers only see the ProtonVPN server's IP. Jellyfin and Jellyseerr stay on the LAN. In the main stack (no Gluetun), NZBGet connects to Eweka directly from your home IP. Port 563 TLS still hides the content from your ISP, but Eweka sees your real IP.

Check where each container's traffic exits:

```bash
./check_add.sh
```

---

## ⚠️ Notes
- No content is bundled or suggested. The stack manages media you already have.
- IP Checker mounts `/var/run/docker.sock`, which gives it full control of Docker on the host. It's behind a login, but still don't expose port `5000` beyond your LAN.
- `vpn/layer3tun.yaml` is a work in progress: its interface names and subnets are specific to one host.

---

## 📜 License
MIT
