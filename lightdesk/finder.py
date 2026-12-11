"""Finding lights on the network by their hardware ID, so a changed address (the router hands out
addresses and sometimes moves them) never breaks a light. WLED lights answer on /json/info with their MAC.
Cheapest first: the Pi's own neighbour table (find_wled_nearby: a file read, then one request to each address it
names), then a sweep of every address (find_wled)."""
import json
import socket
from pathlib import Path

from . import housefiles

PARALLEL = 16   # addresses asked at once by find_wled
# The kernel's neighbour table (Linux): the addresses this machine has lately heard from, by MAC. Read as a file, so
# looking costs no traffic on the Wi-Fi the show shares. Elsewhere (the laptop, Windows tests) it isn't there.
NEIGHBOURS = Path("/proc/net/arp")
ATF_COM = 0x2   # the table's "complete" flag: the MAC is known (entries still being asked about have 0x0, no MAC)


def local_ip() -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect((housefiles.fact("gateway"), 80))   # sends nothing; picks the network card in use (the router's)
        return s.getsockname()[0]


def mac_at(ip: str, seconds: float = 0.8) -> str | None:
    """The MAC (lowercase, no separators) of the WLED light answering /json/info at ip, or None (nothing, or not WLED).
    One small request: the one probe both ways of finding use."""
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://{ip}/json/info", timeout=seconds) as r:
            info = json.loads(r.read())
        return norm_mac(str(info.get("mac", ""))) or None
    except Exception:  # noqa: BLE001 - most addresses won't answer
        return None


def from_neighbours(macs, path: Path | None = None) -> dict[str, list[str]]:
    """Where the neighbour table last saw each of these MACs: MAC (lowercase, no separators) -> its addresses (a list:
    a light that just moved can be listed at its old address too, until the kernel lets that go). Only complete
    entries. Empty where there's no table (not Linux) or it can't be read. A pure read of a file: no traffic."""
    want = {norm_mac(m) for m in macs}
    try:
        lines = (path or NEIGHBOURS).read_text(encoding="ascii", errors="replace").splitlines()[1:]   # (a header)
    except OSError:
        return {}
    found: dict[str, list[str]] = {}
    for line in lines:
        cols = line.split()          # IP address, HW type, Flags, HW address, Mask, Device
        if len(cols) < 4:
            continue
        try:
            complete = int(cols[2], 16) & ATF_COM
        except ValueError:
            continue
        mac = norm_mac(cols[3])
        if complete and mac in want and cols[0] not in found.setdefault(mac, []):
            found[mac].append(cols[0])
    return {m: ips for m, ips in found.items() if ips}


def find_wled_nearby(lost: dict[str, str], skip=(), seconds: float = 0.8) -> dict[str, str]:
    """Look for WLED lights (lost: each one's MAC -> the address it isn't answering at) where the neighbour table
    last saw them (from_neighbours), asking each address it names once, but the ones in skip (lights answering
    where they are) and the light's own (where it isn't answering): MAC -> address, for each one that answered as
    itself. Only its own: one lost light's old address can be another's new one (6 Dec, the two islands). The table
    can be out of date (an address handed on since), so its word is never taken without the light's own. Costs
    nothing when the table names none of them; a light only off at the wall is listed (if at all) at its own
    address, so it's never asked."""
    skip = set(skip)
    own = {norm_mac(m): ip for m, ip in lost.items()}
    found: dict[str, str] = {}
    for mac, ips in from_neighbours(own).items():
        for ip in ips:
            if ip not in skip and ip != own[mac] and mac_at(ip, seconds) == mac:
                found[mac] = ip
                break
    return found


def find_wled(macs, skip=(), seconds: float = 0.8) -> dict[str, str]:
    """Look for WLED lights with these MACs on our part of the network (asks every address for /json/info but
    the ones in skip, lights answering where they are; PARALLEL at a time, about 15 s): MAC (lowercase, no
    separators) -> address, for each one found. Only used when WLED lights have stopped answering at their
    addresses and the neighbour table (find_wled_nearby) didn't find them; one sweep looks for all of them. Gently:
    it shares the Wi-Fi with the show's frames, and asking 64 addresses at once (each a broadcast to find it first)
    made the bulbs flash (23 Nov)."""
    import concurrent.futures
    want = {norm_mac(m) for m in macs}
    base = local_ip().rsplit(".", 1)[0]
    skip = set(skip)

    def probe(i: int) -> tuple[str, str] | None:
        ip = f"{base}.{i}"
        mac = mac_at(ip, seconds)
        return (mac, ip) if mac in want else None

    found: dict[str, str] = {}
    if want:
        with concurrent.futures.ThreadPoolExecutor(PARALLEL) as pool:
            for hit in pool.map(probe, [i for i in range(1, 255) if f"{base}.{i}" not in skip]):
                if hit:
                    found[hit[0]] = hit[1]
    return found


def norm_mac(mac: str) -> str:
    return mac.replace(":", "").replace("-", "").lower()
