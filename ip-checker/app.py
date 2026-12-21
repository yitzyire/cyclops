"""Cyclops dashboard: container stats, logs, restart and exit-IP geolocation."""
import hmac
import json
import os
import socket
import threading
import time
from datetime import datetime, timezone

import docker
import psutil
from docker.errors import DockerException, NotFound
from flask import Flask, Response, abort, jsonify, render_template, request

app = Flask(__name__)
client = docker.from_env()

DASHBOARD_USER = os.environ.get("DASHBOARD_USER", "admin")
DASHBOARD_PASSWORD = os.environ.get("DASHBOARD_PASSWORD")
if not DASHBOARD_PASSWORD:
    raise RuntimeError("DASHBOARD_PASSWORD must be set")

GEO_TTL = int(os.environ.get("GEO_CACHE_SECONDS", "600"))
_geo_cache = {}
_geo_lock = threading.Lock()

# Prime psutil so later cpu_percent(interval=None) calls return a real value without blocking.
psutil.cpu_percent(interval=None)


@app.before_request
def require_auth():
    auth = request.authorization
    ok = (
        auth is not None
        and hmac.compare_digest(auth.username or "", DASHBOARD_USER)
        and hmac.compare_digest(auth.password or "", DASHBOARD_PASSWORD)
    )
    if not ok:
        return Response("Authentication required", 401, {"WWW-Authenticate": 'Basic realm="Cyclops"'})


def managed_containers():
    """Containers shown on the dashboard.

    CONTAINERS (comma-separated) overrides; otherwise every container in this
    dashboard's own Compose project, excluding the dashboard itself.
    """
    configured = [c.strip() for c in os.environ.get("CONTAINERS", "").split(",") if c.strip()]
    if configured:
        return configured
    try:
        me = client.containers.get(socket.gethostname())
        project = me.labels.get("com.docker.compose.project")
        if project:
            found = client.containers.list(all=True, filters={"label": f"com.docker.compose.project={project}"})
            return sorted(c.name for c in found if c.id != me.id)
    except DockerException:
        pass
    return sorted(c.name for c in client.containers.list(all=True))


def get_container(name):
    if name not in managed_containers():
        abort(404)
    try:
        return client.containers.get(name)
    except NotFound:
        abort(404)


def humanize_since(start):
    seconds = int(time.time() - start)
    if seconds < 0:
        return "N/A"
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes = seconds // 60
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def started_at(container):
    raw = container.attrs["State"].get("StartedAt", "")
    try:
        # Docker gives nanosecond precision; trim to microseconds for fromisoformat.
        trimmed = raw[:26].rstrip("Z") + "+00:00"
        return datetime.fromisoformat(trimmed).timestamp()
    except ValueError:
        return None


@app.route("/")
def index():
    info = client.info()
    host = {
        "name": info.get("Name", "unknown"),
        "cpus": info.get("NCPU"),
        "cpu": psutil.cpu_percent(interval=None),
        "memory": psutil.virtual_memory().percent,
        "uptime": humanize_since(psutil.boot_time()),
        "containers_running": info.get("ContainersRunning"),
    }
    return render_template("index.html", containers=managed_containers(), host=host)


@app.route("/api/logs/<name>")
def logs(name):
    container = get_container(name)
    output = container.logs(tail=100, timestamps=False)
    return Response(output.decode(errors="ignore"), mimetype="text/plain")


@app.route("/api/geoip/<name>")
def geoip(name):
    container = get_container(name)
    now = time.time()
    with _geo_lock:
        cached = _geo_cache.get(name)
        if cached and now - cached[0] < GEO_TTL:
            return jsonify(cached[1])

    # Ask from inside the container so the answer reflects its own route (VPN or not).
    cmd = [
        "sh", "-c",
        "curl -fsS --max-time 5 https://ipinfo.io/json 2>/dev/null"
        " || wget -qO- -T 5 https://ipinfo.io/json 2>/dev/null",
    ]
    try:
        result = container.exec_run(cmd)
        geo = json.loads(result.output.decode())
        data = {
            "ip": geo.get("ip", "N/A"),
            "city": geo.get("city", "Unknown"),
            "country": geo.get("country", "Unknown"),
            "loc": geo.get("loc", "0,0"),
            "org": geo.get("org", "Unknown"),
        }
    except (DockerException, ValueError) as e:
        data = {"error": f"lookup failed: {e}", "ip": "N/A", "city": "Unknown",
                "country": "Unknown", "loc": "0,0", "org": "Unknown"}
        return jsonify(data)

    with _geo_lock:
        _geo_cache[name] = (now, data)
    return jsonify(data)


@app.route("/api/resources/<name>")
def resources(name):
    container = get_container(name)
    if container.status != "running":
        return jsonify({"cpu": "0", "memory": "0", "pids": "0", "uptime": "stopped"})
    s = container.stats(stream=False)
    cpu = 0.0
    cpu_delta = s["cpu_stats"]["cpu_usage"]["total_usage"] - s["precpu_stats"]["cpu_usage"]["total_usage"]
    sys_delta = s["cpu_stats"].get("system_cpu_usage", 0) - s["precpu_stats"].get("system_cpu_usage", 0)
    cpus = s["cpu_stats"].get("online_cpus") or 1
    if sys_delta > 0 and cpu_delta > 0:
        cpu = cpu_delta / sys_delta * cpus * 100
    mem = s.get("memory_stats", {})
    usage = mem.get("usage", 0) - mem.get("stats", {}).get("inactive_file", 0)
    limit = mem.get("limit") or 1
    start = started_at(container)
    return jsonify({
        "cpu": f"{cpu:.1f}",
        "memory": f"{usage / limit * 100:.1f}",
        "pids": str(s.get("pids_stats", {}).get("current", "N/A")),
        "uptime": humanize_since(start) if start else "N/A",
    })


@app.route("/api/stats/<name>")
def stats(name):
    container = get_container(name)
    ports = container.attrs["NetworkSettings"].get("Ports") or {}
    bindings = [f"{p}->{b[0]['HostPort']}" for p, b in ports.items() if b]
    network_mode = container.attrs["HostConfig"].get("NetworkMode", "")
    start = started_at(container)
    return jsonify({
        "status": container.status,
        "started": container.attrs["State"].get("StartedAt", "N/A"),
        "uptime": humanize_since(start) if start and container.status == "running" else "N/A",
        "ports": ", ".join(bindings) or (f"via {network_mode}" if network_mode.startswith("container:") else "none"),
        "image": container.attrs["Config"].get("Image", "N/A"),
    })


@app.route("/api/restart/<name>", methods=["POST"])
def restart(name):
    # Custom header forces a CORS preflight, so other sites can't trigger restarts
    # using the browser's cached Basic Auth credentials.
    if request.headers.get("X-Requested-With") != "cyclops":
        abort(403)
    container = get_container(name)
    container.restart(timeout=30)
    with _geo_lock:
        _geo_cache.pop(name, None)
    return jsonify({"restarted": name})


if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=5000)
