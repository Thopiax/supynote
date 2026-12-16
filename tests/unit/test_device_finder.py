import ipaddress
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from supynote import device_finder

IFCONFIG = """\
lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384
\tinet 127.0.0.1 netmask 0xff000000
\tinet6 ::1 prefixlen 128
en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\tether 00:00:00:00:00:01
\tinet6 fe80::1%en0 prefixlen 64 secured scopeid 0xb
\tinet 192.168.77.23 netmask 0xffffff00 broadcast 192.168.77.255
\tinet 169.254.10.10 netmask 0xffff0000 broadcast 169.254.255.255
utun4: flags=8051<UP,POINTOPOINT,RUNNING,MULTICAST> mtu 1380
\tinet 10.99.0.2 --> 10.99.0.1 netmask 0xffffffff
en7: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\tinet 10.20.30.40 netmask 0xffff0000 broadcast 10.20.255.255
"""

IP_ADDR = """\
1: lo    inet 127.0.0.1/8 scope host lo\\       valid_lft forever preferred_lft forever
2: wlan0    inet 192.168.77.50/24 brd 192.168.77.255 scope global dynamic wlan0\\       valid_lft 86000sec
5: tun0    inet 10.99.0.2 peer 10.99.0.1/32 scope global tun0\\       valid_lft forever
6: wg0    inet 10.66.0.2/32 scope global wg0\\       valid_lft forever preferred_lft forever
"""


def test_ifconfig_skips_loopback_link_local_and_vpn_tunnels():
    assert [str(ip) for ip in device_finder.parse_ifconfig(IFCONFIG)] == ["192.168.77.23", "10.20.30.40"]


def test_ip_addr_skips_loopback_and_vpn_tunnels():
    assert [str(ip) for ip in device_finder.parse_ip_addr(IP_ADDR)] == ["192.168.77.50"]


def test_networks_are_the_slash_24_around_each_address(monkeypatch):
    monkeypatch.setattr(device_finder, "_run", lambda cmd: IFCONFIG if cmd == ["ifconfig"] else "")
    assert device_finder.get_active_networks() == [
        ipaddress.IPv4Network("192.168.77.0/24"),
        ipaddress.IPv4Network("10.20.30.0/24"),
    ]


def test_linux_output_used_when_ifconfig_missing(monkeypatch):
    monkeypatch.setattr(device_finder, "_run", lambda cmd: IP_ADDR if cmd[0] == "ip" else "")
    assert device_finder.get_active_networks() == [ipaddress.IPv4Network("192.168.77.0/24")]


def test_http_check_accepts_a_web_server():
    class Ok(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Ok)
    threading.Thread(target=server.handle_request, daemon=True).start()
    try:
        assert device_finder.answers_http("127.0.0.1", server.server_port, timeout=2)
    finally:
        server.server_close()


def test_http_check_rejects_a_socket_that_closes_at_once():
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()

    def accept_and_close():
        conn, _ = listener.accept()
        conn.close()

    threading.Thread(target=accept_and_close, daemon=True).start()
    try:
        assert not device_finder.answers_http("127.0.0.1", listener.getsockname()[1], timeout=2)
    finally:
        listener.close()
