"""Optional second HTTP listener on this Mac's Tailscale IPv4 address."""

import asyncio
import json
import os
import subprocess
from ipaddress import IPv4Address, IPv4Network
from urllib.parse import urlsplit

from aiohttp import web

TAILNET = IPv4Network("100.64.0.0/10")


def bypass_model_proxy(base):
    """Keep private model traffic direct without putting personal IPs in the launcher."""
    try:
        address = IPv4Address(urlsplit(base).hostname or "")
    except ValueError:
        return
    if address not in TAILNET:
        return
    exclusions = ("NO_PROXY", "no_proxy")
    hosts = [str(address)]
    for key in exclusions:
        hosts.extend(os.environ.get(key, "").split(","))
    value = ",".join(dict.fromkeys(h.strip() for h in hosts if h.strip()))
    for key in exclusions:
        os.environ[key] = value


def _ipv4(node):
    for value in node.get("TailscaleIPs") or []:
        if (
            isinstance(value, str)
            and ":" not in value
            and IPv4Address(value) in TAILNET
        ):
            return value
    return None


def addresses(status, owner):
    """Fail closed on profile changes. Tagged nodes have a separate identity."""
    me = status.get("Self") or {}
    if (
        status.get("BackendState") != "Running"
        or not owner
        or me.get("UserID") != owner
        or me.get("Tags")
        or not (host := _ipv4(me))
    ):
        return None, set()
    allowed = {host}
    for peer in (status.get("Peer") or {}).values():
        if peer.get("UserID") == owner and not peer.get("Tags") and (ip := _ipv4(peer)):
            allowed.add(ip)
    return host, allowed


def _status():
    result = subprocess.run(
        ["tailscale", "status", "--json"],
        capture_output=True,
        stdin=subprocess.DEVNULL,
        timeout=5,
        check=True,
    )
    return json.loads(result.stdout)


class Tailnet:
    def __init__(self, owner):
        self.owner = owner
        self.host = None
        self.allowed = set()
        self.site = None

    def permits(self, host, remote):
        return host == self.host and remote in self.allowed

    async def refresh(self, runner, port):
        try:
            host, allowed = addresses(await asyncio.to_thread(_status), self.owner)
        except (
            OSError,
            subprocess.SubprocessError,
            ValueError,
            TypeError,
            AttributeError,
        ):
            host, allowed = None, set()

        if host != self.host:
            # Revoke existing keep-alive connections before replacing the socket.
            self.host, self.allowed = None, set()
            if self.site:
                await self.site.stop()
                self.site = None
            if host:
                site = web.TCPSite(runner, host, port)
                try:
                    await site.start()
                except OSError:
                    # The VPN may still be assigning its address at login.
                    await site.stop()
                    return
                self.site = site
        self.host, self.allowed = host, allowed


TAILNET_KEY = web.AppKey("tailnet", Tailnet)
