"""Escolha do IP da rede local que vai no QR code."""

from __future__ import annotations

import ipaddress
import re
import socket
from collections.abc import Iterable

# Adaptadores que o celular não alcança (VPN, máquina virtual, contêiner).
_VIRTUAL = re.compile(
    r"vpn|virtual|vethernet|vmware|vmnet|vbox|hyper-v|wsl|docker|^br-|^veth|virbr|\btap\b|tap-|"
    r"\btun\d*\b|utun|wintun|wireguard|^wg\d|tailscale|zerotier|^zt|hamachi|loopback|bluetooth",
    re.IGNORECASE,
)


def list_ipv4() -> list[tuple[str, str]]:
    """Pares (nome do adaptador, IPv4) de todas as interfaces."""
    try:
        import ifaddr  # vem junto com o aioice (dependência do aiortc)
    except ImportError:
        return []
    return [
        (str(adapter.nice_name), ip.ip)
        for adapter in ifaddr.get_adapters()
        for ip in adapter.ips
        if ip.is_IPv4
    ]


def default_route_ip() -> str | None:
    """IP de saída da rota padrão. O connect em UDP não envia pacote nenhum."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
        except OSError:
            return None


def _score(name: str, ip: str, default: str | None) -> int:
    address = ipaddress.IPv4Address(ip)
    if address in ipaddress.IPv4Network("192.168.0.0/16"):
        score = 40
    elif address in ipaddress.IPv4Network("10.0.0.0/8"):
        score = 30
    elif address in ipaddress.IPv4Network("172.16.0.0/12"):
        score = 20
    elif address.is_link_local:
        score = 1
    elif address in ipaddress.IPv4Network("100.64.0.0/10"):  # CGNAT, usado por VPNs
        score = 2
    else:
        score = 10
    # A rota padrão desempata, mas não vence a faixa doméstica: VPN costuma roubá-la.
    if ip == default:
        score += 15
    if _VIRTUAL.search(name):
        score -= 100
    return score


def rank_ips(candidates: Iterable[tuple[str, str]], default: str | None) -> list[str]:
    """IPs utilizáveis, do mais provável ao menos provável."""
    usable = [
        (name, ip)
        for name, ip in candidates
        if not ipaddress.IPv4Address(ip).is_loopback and ip != "0.0.0.0"
    ]
    if default and not ipaddress.IPv4Address(default).is_loopback:
        if all(ip != default for _, ip in usable):
            usable.append(("", default))
    usable.sort(key=lambda item: _score(item[0], item[1], default), reverse=True)
    return list(dict.fromkeys(ip for _, ip in usable))


def lan_ips() -> list[str]:
    return rank_ips(list_ipv4(), default_route_ip())
