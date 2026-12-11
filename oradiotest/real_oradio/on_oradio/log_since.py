"""Oradio log lines from a point in time, without ANSI codes, on the Oradio (system python3).
Lines without a timestamp (tracebacks) belong to the line above them."""

import json
import os
import re
import sys
import time

# argv[1]: a time (epoch; 0 = since this boot), or "boot": every line since the Oradio software
# last started (the last startup mark), whatever the clock said. After a power cut the clock can
# be behind until it is synchronised, so the first lines of a new start would look too old.
# argv[2]: where the log is and how a line looks (JSON, from the log contract).
S = json.loads(sys.argv[2])
STARTUP_MARK = S["startup_mark"]
since = 0.0 if sys.argv[1] == "boot" else float(sys.argv[1])
if since == 0 and sys.argv[1] != "boot":
    with open("/proc/uptime", encoding="ascii") as f:
        since = time.time() - float(f.read().split()[0])
d = os.path.expanduser(S["log_dir"])
ansi = re.compile(S["ansi"])
ts = re.compile(S["timestamp"])
out: list[str] = []
for f in S["log_files"]:
    try:
        with open(os.path.join(d, f), encoding="utf-8", errors="replace") as log:
            data = log.read()
    except OSError:
        continue
    keep = False
    for line in data.splitlines():
        line = ansi.sub("", line)
        m = ts.match(line)
        if sys.argv[1] == "boot":
            if STARTUP_MARK in line:
                out = []
            keep = True
        elif m:
            keep = time.mktime(time.strptime(m.group(1), S["timestamp_format"])) >= since - 1
        if keep and line.strip():
            out.append(line)
print("\n".join(out))
