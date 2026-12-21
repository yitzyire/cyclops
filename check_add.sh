#!/bin/sh
# Print the public IP each running container exits from (handy for checking the VPN).
for c in $(docker ps --format '{{.Names}}'); do
  ip=$(docker exec "$c" sh -c 'curl -fsS --max-time 5 https://ipinfo.io/ip 2>/dev/null || wget -qO- -T 5 https://ipinfo.io/ip 2>/dev/null' 2>/dev/null)
  echo "$c: ${ip:-unavailable}"
done
