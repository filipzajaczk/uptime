#!/bin/bash
# Port 5432 na VM1 przyjmuje ruch tylko z samej VM1. Workery na VM3 używają API.
# Reszta DOCKER-USER bez zmian.
#
# MSS: eth0 na VM może mieć MTU 1450, a sieci Dockera 1500. Kontener zgłasza wtedy za duży MSS i część
# serwerów odsyła pakiety, które giną po drodze: TLS staje
# na uzgadnianiu. Przycinamy MSS połączeń z kontenerów do MTU trasy.
set -euo pipefail

for _ in $(seq 1 30); do
  iptables -L DOCKER-USER >/dev/null 2>&1 && break
  sleep 1
done
iptables -L DOCKER-USER >/dev/null 2>&1 || exit 0

install_chain() {
  local parent="$1"
  local chain="$2"
  iptables -N "$chain" 2>/dev/null || true
  iptables -F "$chain"
  if ! iptables -C "$parent" -j "$chain" 2>/dev/null; then
    iptables -I "$parent" 1 -j "$chain"
  fi
  if [ -n "${DB_BIND_IP:-}" ]; then
    # Po DNAT Dockera celem jest adres kontenera. conntrack pamięta oryginalny adres.
    local match="-p tcp -m conntrack --ctstate NEW --ctorigdst $DB_BIND_IP --ctorigdstport 5432"
    iptables -A "$chain" $match -s 192.168.1.31/32 -j RETURN
    iptables -A "$chain" $match -j DROP
  fi
  iptables -A "$chain" -j RETURN
}

# docker-proxy przyjmuje port na hoście (INPUT). Ruch mostka idzie przez DOCKER-USER.
install_chain INPUT UPTIME-INPUT
install_chain DOCKER-USER UPTIME-FW

iptables -t mangle -N UPTIME-MSS 2>/dev/null || true
iptables -t mangle -F UPTIME-MSS
iptables -t mangle -A UPTIME-MSS -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu
if ! iptables -t mangle -C FORWARD -j UPTIME-MSS 2>/dev/null; then
  iptables -t mangle -I FORWARD 1 -j UPTIME-MSS
fi
