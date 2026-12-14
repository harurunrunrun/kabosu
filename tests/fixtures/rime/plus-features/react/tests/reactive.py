#!/usr/bin/env python3
# KUPC-style reactive: argv[1] is "'<solution command>'".
import shlex
import subprocess
import sys

cmd = shlex.split(sys.argv[1].strip("'"))
n = int(sys.stdin.read())
p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
out, _ = p.communicate(f"{n}\n")
print("OK" if out.strip() == str(n * 2) else "NG")
