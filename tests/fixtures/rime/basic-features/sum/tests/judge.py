#!/usr/bin/python3
# Rime checker ABI: --infile --difffile --outfile; exit 0 = AC
import argparse

p = argparse.ArgumentParser()
p.add_argument('--infile'); p.add_argument('--difffile'); p.add_argument('--outfile')
a = p.parse_args()
got = open(a.outfile).read().split()
exp = open(a.difffile).read().split()
raise SystemExit(0 if got == exp else 1)
