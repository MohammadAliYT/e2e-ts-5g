#!/usr/bin/env python3
"""Delay of the core path I-UPF -> PSA without the radio: GTP-U echo (pilot P3, notes/phase6-joint-controller.md).

Sends GTP-U echo requests (TS 29.281 section 7.2.1) to UDP port 2152 of each peer and measures the time to the
response. Run it in the namespace of the I-UPF:
  ip netns exec e2e-upf gtpu_echo.py --src 10.100.0.11 --peer a=10.100.0.12 --peer b=10.100.0.13 \
    --seconds 10 --interval 0.05 --csv echo.csv
The source port is free (not 2152: the gtp5g socket of the I-UPF uses that port). gtp5g answers in the kernel and
sends the response to the source port of the request (upstream/gtp5g/src/gtpu/encap.c gtp1c_handle_echo_req).
CSV: t (send time, epoch s), exit, seq, rtt_ms (empty = no response within --timeout).
"""
import argparse
import select
import socket
import struct
import sys
import time

PORT = 2152
ECHO_REQUEST, ECHO_RESPONSE = 1, 2
FLAGS = 0x32   # version 1, protocol type GTP, sequence number present (gtp5g include/gtp.h GTPV1, GTPV1_HDR_FLG_SEQ)


def request(seq):
    # flags, type, length (after the 8-byte header: 4 bytes), TEID 0, sequence number, N-PDU number, next header type
    return struct.pack("!BBHIHBB", FLAGS, ECHO_REQUEST, 4, 0, seq, 0, 0)


def response_seq(data):
    """Sequence number of an echo response, or None for another packet."""
    if len(data) < 12 or data[0] >> 4 != 3 or not data[0] & 2 or data[1] != ECHO_RESPONSE:
        return None
    return struct.unpack("!H", data[8:10])[0]


def measure(src, peers, seconds, interval, timeout, port=PORT):
    """peers: {exit: IP address}. Returns rows (send time, exit, seq, rtt in ms or None), in send order."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((src, 0))
    sock.setblocking(False)
    by_ip = {ip: x for x, ip in peers.items()}
    rows, sent = [], {}   # sent: (exit, seq) -> (index in rows, monotonic send time)
    start = time.monotonic()
    k, total = 0, int(round(seconds / interval))
    while True:
        t = time.monotonic()
        if k < total and t >= start + k * interval:
            seq = k % 65536
            for x, ip in peers.items():
                sent[x, seq] = (len(rows), time.monotonic())
                rows.append([time.time(), x, seq, None])
                sock.sendto(request(seq), (ip, port))
            k += 1
            continue
        if k >= total and (t > start + total * interval + timeout or all(r[3] is not None for r in rows)):
            break
        wait = start + k * interval - t if k < total else timeout
        if not select.select([sock], [], [], max(0.0, min(wait, timeout)))[0]:
            continue
        data, addr = sock.recvfrom(2048)
        t = time.monotonic()
        key = (by_ip.get(addr[0]), response_seq(data))
        if key in sent:
            i, t_sent = sent.pop(key)
            if t - t_sent <= timeout:
                rows[i][3] = (t - t_sent) * 1000
    sock.close()
    return rows


def main():
    p = argparse.ArgumentParser(description="GTP-U echo time to each PSA")
    p.add_argument("--src", required=True, help="N9 address of the I-UPF")
    p.add_argument("--peer", action="append", required=True, help="<exit>=<IP address>, for example a=10.100.0.12")
    p.add_argument("--seconds", type=float, default=10)
    p.add_argument("--interval", type=float, default=0.05, help="time between two requests to the same peer (s)")
    p.add_argument("--timeout", type=float, default=1.0, help="a later response counts as lost (s)")
    p.add_argument("--csv", required=True)
    a = p.parse_args()
    rows = measure(a.src, dict(x.split("=", 1) for x in a.peer), a.seconds, a.interval, a.timeout)
    with open(a.csv, "w") as f:
        f.write("t,exit,seq,rtt_ms\n")
        for t, x, seq, rtt in rows:
            f.write(f"{t:.6f},{x},{seq},{'' if rtt is None else f'{rtt:.3f}'}\n")
    return 0 if any(r[3] is not None for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
