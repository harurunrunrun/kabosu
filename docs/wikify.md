# wikify

kabosu's equivalent of Rime's `wikify` and `wikify_full`: it posts test
status reports to a PukiWiki page. It is not a statement-to-wiki converter.

```toml
[reports.wikify]
publisher = "pukiwiki"
url = "https://wiki.example.invalid/index.php"
page = "Contest/Status"
style = "summary"            # or "full"
encoding = "utf-8"           # e.g. "euc-jp" for old wikis
credential_ref = "env:KABOSU_WIKI_CREDENTIALS"   # USER:PASSWORD (HTTP basic)

# problem kabosu.toml
[wiki]
page = "Contest/A"
assignees = ["alice", "bob"]
requires_custom_judge = true
```

```
kabosu wikify build          # no network: report.json, summary.pukiwiki, full.pukiwiki
kabosu wikify publish        # post a built report
kabosu wikify run            # clean, test, build, publish (--skip-clean skips only clean)
```

## Content

The summary is Rime's table: problem link `[[title>page]]`, assignees,
solutions `correct+incorrect`, inputs, outputs `agreed/correct`, validator
and custom judge. It uses Rime's thresholds: at least 2 correct solutions,
and at least 20 cases. These are display rules, not quality guarantees. A
second table shows the execution mode, whether every expectation held,
and whether a statement and editorial were built.

The full style adds a case × solution table: verdict or time, input and
answer sizes, a 7-digit MD5 shown for Rime compatibility, and the case
comment. `report.json` holds full SHA-256 values.

`build` refuses test results whose fingerprint does not match the current
test data, so an old run is never reported against new data. User and host
names are not included.

## Publishing

1. Read the page source (`cmd=source`). If it already equals the report,
   nothing is posted.
2. If the page changed since kabosu last published it, report a conflict
   instead of overwriting. `kabosu wikify publish --force` overrides this.
3. Parse the edit form (`cmd=edit`) with an HTML parser. The digest is the
   one inside the form whose `cmd=edit` and `page` match; arbitrary 32-hex
   strings elsewhere are ignored.
4. Post the report, then read the source back and compare it.

Authentication failures, collisions and HTTP 200 error pages are reported
as such. Page names and contents are encoded with the configured encoding.
Tested against a fake PukiWiki with UTF-8 and EUC-JP pages.
