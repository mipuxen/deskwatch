"""Tests for the servers panel."""

import io

from rich.console import Console

from deskwatch.panels import servers as sv
from deskwatch.panels.servers import Listener, ServersData, ServersPanel

PROC_TCP = """  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode
   0: 0100007F:1F90 00000000:0000 0A 00000000:00000000 00:00000000 00000000  1000        0 11111 1 0000 100 0 0 10 0
   1: 00000000:0016 00000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 22222 1 0000 100 0 0 10 0
   2: 0100007F:D431 0100007F:1F90 01 00000000:00000000 00:00000000 00000000  1000        0 33333 1 0000 100 0 0 10 0
"""
PROC_TCP6 = """  sl  local_address                         remote_address                        st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode
   0: 00000000000000000000000001000000:0BB8 00000000000000000000000000000000:0000 0A 00000000:00000000 00:00000000 00000000  1000        0 44444 1 0000 100 0 0 10 0
   1: 00000000000000000000000000000000:0050 00000000000000000000000000000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 55555 1 0000 100 0 0 10 0
"""


def test_parse_proc_net_listening_only():
    rows = sv.parse_proc_net(PROC_TCP)
    assert rows == [("127.0.0.1", 8080, 11111), ("0.0.0.0", 22, 22222)]  # the established socket is skipped
    rows6 = sv.parse_proc_net(PROC_TCP6)
    assert rows6 == [("::1", 3000, 44444), ("::", 80, 55555)]


def test_parse_proc_net_ignores_garbage():
    assert sv.parse_proc_net("header\nnot a row\n1: zz:zz zz 0A x x x x x x 1") == []


def test_exposed_means_reachable_from_outside():
    assert not Listener(1, "127.0.0.1").exposed
    assert not Listener(1, "::1").exposed
    assert not Listener(1, "::ffff:127.0.0.1").exposed
    assert Listener(1, "0.0.0.0").exposed and Listener(1, "::").exposed
    assert Listener(1, "192.168.1.5").exposed and Listener(1, "*").exposed


def test_parse_lsof():
    text = "p123\ncnode\nf20\nn*:3000\nn[::1]:3000\np456\ncpostgres\nn127.0.0.1:5432\n"
    got = sv.parse_lsof(text)
    assert [(x.port, x.address, x.process, x.pid) for x in got] == [
        (3000, "*", "node", 123), (3000, "::1", "node", 123), (5432, "127.0.0.1", "postgres", 456),
    ]


def test_ipv4_and_ipv6_listeners_are_shown_once_and_exposure_wins():
    rows = sv._tidy([Listener(3000, "127.0.0.1", "node", 1), Listener(3000, "::", "node", 1), Listener(22, "0.0.0.0", "sshd", 2)])
    assert [(r.port, r.exposed) for r in rows] == [(22, True), (3000, True)]


def render(panel, data, w=70, h=10):
    c = Console(width=w, record=True, file=io.StringIO())
    c.print(panel.render(data, w - 4, h))
    return c.export_text()


def test_render_status_and_hostile_process_names():
    panel = ServersPanel()
    data = ServersData([Listener(80, "0.0.0.0", "ngi\x1b[31mnx"), Listener(5432, "127.0.0.1", "postgres")])
    out = render(panel, data)
    assert "nginx" not in out and "\x1b" not in out and "ngi[31mnx" in out
    assert "postgres" in out and "exposed" in out and "local" in out
    assert "2" in panel.status(data).plain and "1 exposed" in panel.status(data).plain


def test_render_empty_and_unavailable_and_long_lists():
    panel = ServersPanel()
    assert "nothing is listening" in render(panel, ServersData([]))
    assert "cannot read" in render(panel, ServersData([], "unavailable"))
    many = ServersData([Listener(1000 + i, "127.0.0.1", "p") for i in range(30)])
    assert "more" in render(panel, many, h=8)


def test_collect_reads_this_machine_without_crashing():
    data = ServersPanel().collect()
    assert all(isinstance(x.port, int) for x in data.listeners)


def test_every_port_is_counted_even_past_the_rows_that_fit():
    many = [Listener(1000 + i, "127.0.0.1", "app", i) for i in range(80)] + [Listener(9999, "0.0.0.0", "db", 99)]
    data = ServersData(sv._tidy(many))
    assert ServersPanel().summary(data) == "81 ports open, 1 exposed"
    assert sum(1 for x in data.listeners if x.exposed) == 1
