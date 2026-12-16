import http.client
import socket
import ipaddress
import subprocess
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Optional, List

PORT = 8089
TIMEOUT = 1
MAX_THREADS = 100


def get_local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    finally:
        s.close()


def _usable(addr: str) -> Optional[ipaddress.IPv4Address]:
    try:
        ip = ipaddress.IPv4Address(addr)
    except ValueError:
        return None
    return None if ip.is_loopback or ip.is_link_local else ip


def parse_ifconfig(text: str) -> List[ipaddress.IPv4Address]:
    """IPv4 addresses of real interfaces in `ifconfig` output (macOS/BSD).

    Skips loopback and point-to-point (VPN tunnel) interfaces.
    """
    found, skip = [], True
    for line in text.splitlines():
        if line and not line[0].isspace():  # interface header: "en0: flags=8863<UP,...>"
            flags = re.search(r"<([^>]*)>", line)
            names = flags.group(1).split(",") if flags else []
            skip = "LOOPBACK" in names or "POINTOPOINT" in names
            continue
        m = re.match(r"\s+inet (\S+)(.*)", line)
        if m and not skip and "-->" not in m.group(2):
            ip = _usable(m.group(1))
            if ip:
                found.append(ip)
    return found


def parse_ip_addr(text: str) -> List[ipaddress.IPv4Address]:
    """IPv4 addresses of real interfaces in `ip -o -4 addr` output (Linux).

    Skips loopback and point-to-point (VPN tunnel) interfaces: those with a peer or a /32.
    """
    found = []
    for line in text.splitlines():
        m = re.search(r"\binet (\d+\.\d+\.\d+\.\d+)(/\d+)?(\s+peer\b)?", line)
        if not m or m.group(3) or m.group(2) == "/32":
            continue
        ip = _usable(m.group(1))
        if ip:
            found.append(ip)
    return found


def _run(cmd: List[str]) -> str:
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        return result.stdout if result.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def get_active_networks() -> List[ipaddress.IPv4Network]:
    """The /24 around each address on a real interface (no loopback, no VPN tunnels)."""
    addresses = parse_ifconfig(_run(["ifconfig"])) or parse_ip_addr(_run(["ip", "-o", "-4", "addr"]))
    networks = []
    for ip in addresses:
        network = ipaddress.IPv4Network(f"{ip}/24", strict=False)
        if network not in networks:
            networks.append(network)

    # Fallback to common networks if neither command parses
    if not networks:
        local_ip = get_local_ip()
        networks.append(ipaddress.IPv4Network(local_ip + "/24", strict=False))
        for net_str in ["192.168.1.0/24", "192.168.0.0/24"]:
            network = ipaddress.IPv4Network(net_str)
            if network not in networks:
                networks.append(network)

    return networks


def answers_http(ip: str, port: int = PORT, timeout: float = 3) -> bool:
    """True if the host returns an HTTP response. A VPN gateway can accept TCP but reset HTTP."""
    conn = http.client.HTTPConnection(ip, port, timeout=timeout)
    try:
        conn.request("GET", "/")
        conn.getresponse()
        return True
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def scan_host(ip):
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(TIMEOUT)
            sock.connect((ip, PORT))
    except OSError:
        return None
    return ip if answers_http(ip) else None


def find_device():
    networks_to_scan = get_active_networks()
    
    # Sort networks to prioritize 192.168.x ranges
    def network_priority(network):
        network_str = str(network.network_address)
        if network_str.startswith('192.168.'):
            return 0  # Highest priority
        elif network_str.startswith('10.'):
            return 1  # Lower priority
        else:
            return 2  # Lowest priority
    
    networks_to_scan.sort(key=network_priority)
    
    for network in networks_to_scan:
        print(f"🔍 Scanning {network} for port {PORT}...")
        
        with ThreadPoolExecutor(max_workers=MAX_THREADS) as executor:
            futures = {executor.submit(scan_host, str(ip)): ip for ip in network.hosts()}
            for future in as_completed(futures):
                ip = future.result()
                if ip:
                    print(f"✅ Found open port {PORT} on {ip}")
                    return ip
    
    print("❌ No device found on port", PORT)
    return None