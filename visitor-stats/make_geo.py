#!/usr/bin/env python3
"""Make geo.csv.gz (address range start -> country) from the npm package
@ip-location-db/geo-whois-asn-country (IP data by the NRO, CC BY 4.0).

    npm pack @ip-location-db/geo-whois-asn-country   (then unpack it)
    python make_geo.py path/to/package
"""
import csv
import gzip
import ipaddress
import sys
from pathlib import Path

src, out = Path(sys.argv[1]), Path(__file__).with_name("geo.csv.gz")
with gzip.GzipFile(out, "wb", mtime=0) as gz:
    for ver, drop in ((4, 0), (6, 64)):
        rows = []  # (start, country), "" where no range covers the address
        end = -1
        with open(src / f"geo-whois-asn-country-ipv{ver}.csv", newline="") as f:
            for a, b, cc in csv.reader(f):
                # Visitors are only looked up to the /64, so IPv6 keeps the top half.
                a, b = int(ipaddress.ip_address(a)) >> drop, int(ipaddress.ip_address(b)) >> drop
                if a > end + 1:
                    rows.append((end + 1, ""))
                if a > end and (not rows or rows[-1][1] != cc):
                    rows.append((a, cc))
                end = max(end, b)
        rows.append((end + 1, ""))
        for a, cc in rows:
            gz.write(f"{ver},{a:x},{cc}\n".encode())
