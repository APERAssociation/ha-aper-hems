"""The addresses, in the home, of the devices of the page "Mes appareils" of the Cockpit that ask for one, so that the member does not have
to look for them in their Internet box. Nothing is searched here: Home Assistant already keeps the list of what is on the network (its "dhcp"
and "zeroconf" integrations). Each device is recognised by its name on the network, the maker of its network card (IEEE prefixes) or what it
announces; only those of the list below, and only their private addresses, leave the home. Without Home Assistant, so that it is tested on its
own. Every device of cockpit/devices.json of the site that needs an address must be here (test_network.py).
"""
from __future__ import annotations

import ipaddress
import re

# key of cockpit/devices.json: (its name on the network, the prefixes of its card, the services it announces)
SIGNS: dict[str, tuple[str, tuple[str, ...], tuple[str, ...]]] = {
    "enphase": (r"envoy", ("001dc0",), ("_enphase-envoy._tcp.local.",)),
    "fronius": (r"fronius", ("0003ac",), ()),
    # Followed by its number: "smart-tv" is not one
    "sma": (r"sma[-_]?\d", ("0015bb",), ()),
    "kostal": (r"kostal|plenticore", ("240bb1", "f07f0c"), ()),
    "goodwe": (r"goodwe", ("f0c1ce",), ()),
    "victron": (r"venus|victron|cerbo|ekrano", ("0020c9", "c0619ab"), ()),
    "goe": (r"go-e(?![a-z])|go-?echarger", ("98fc841", "d455ad"), ()),
    "tesla-wall": (r"teslawallconnector", (), ()),
    "whatwatt": (r"whatwatt", (), ()),
    "homewizard": (r"homewizard", ("5c2faf", "3c39e72"), ("_hwenergy._tcp.local.", "_homewizard._tcp.local.")),
    "mystrom": (r"mystrom", (), ()),
    "shelly": (r"shelly", ("8400ec",), ("_shelly._tcp.local.",)),
    "daikin": (r"daikin", ("04ed62", "00804f", "644eeb", "601803"), ("_dkapi._tcp.local.",)),
}
SERVICES = tuple(sorted({s for _, _, services in SIGNS.values() for s in services}))
MOST = 12


def private(address) -> str | None:
    """The address when it is one of a home network (IPv4), else None."""
    try:
        ip = ipaddress.IPv4Address(str(address))
    except ValueError:
        return None
    return str(ip) if ip.is_private and not (ip.is_loopback or ip.is_link_local or ip.is_unspecified) else None


def neighbours(table: str) -> list[tuple[str, str, str]]:
    """The hosts of /proc/net/arp, as (address, "", card): those the Internet box gives no name to."""
    hosts = []
    for line in table.splitlines()[1:]:
        cells = line.split()
        if len(cells) >= 4 and cells[2] != "0x0" and cells[3] != "00:00:00:00:00:00":
            hosts.append((cells[0], "", cells[3]))
    return hosts


def find(hosts, announced=()) -> dict[str, list[str]]:
    """hosts: (address, name, card); announced: (service, address). The addresses of each device of the list, in order."""
    found: dict[str, set[str]] = {}
    for address, name, card in hosts:
        ip = private(address)
        if ip is None:
            continue
        name, card = str(name or "").lower(), re.sub(r"[^0-9a-f]", "", str(card or "").lower())
        for key, (names, prefixes, _) in SIGNS.items():
            if re.match(names, name) or any(card.startswith(p) for p in prefixes):
                found.setdefault(key, set()).add(ip)
                break
    for service, address in announced:
        ip = private(address)
        for key, (_, _, services) in SIGNS.items():
            if ip is not None and service in services:
                found.setdefault(key, set()).add(ip)
    return {key: sorted(ips, key=ipaddress.IPv4Address)[:MOST] for key, ips in sorted(found.items())}


def services(zeroconf) -> list[tuple[str, str]]:
    """What Home Assistant's zeroconf has heard, for the services of the list: read in its memory, nothing is asked."""
    from zeroconf import ServiceInfo  # noqa: PLC0415 - comes with Home Assistant

    heard = []
    for service in SERVICES:
        for record in zeroconf.cache.get_all_by_details(service, 12, 1):  # PTR, IN
            info = ServiceInfo(service, record.alias)
            if info.load_from_cache(zeroconf):
                heard += [(service, address) for address in info.parsed_addresses()]
    return heard
