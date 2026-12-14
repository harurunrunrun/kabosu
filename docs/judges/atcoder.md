# AtCoder

AtCoder's problem-setter tools are not public. kabosu provides:

- **The `atcoder-rime` pack profile**: the layout produced by Rime
  `46b39bc`'s AtCoder plugin. It is `in/<case>` and `out/<case>`, plus
  `etc/output_checker.cpp` (testlib), `etc/reactive.cpp` (interactive; no
  `out/`) and `etc/score.txt` (subtasks; default `All(100): *`). This is a
  compatibility profile, not a claim about every current AtCoder
  environment.
- **An uploader backend**: kabosu runs the uploader script that AtCoder
  provides to authorised problem setters.

```toml
[judges.atcoder]
adapter = "atcoder"
uploader = "tools/upload.php"        # relative to the project root, normalised once
# uploader_command = ["php"]         # default

[targets.atcoder]
task_id = "abc001_a"                 # or spare = true (Rime task_id=None)
```

`kabosu upload atcoder --non-interactive` runs
`php <uploader> <task_id> <pack dir>` with the project root as working
directory, and appends its output to `kabosu-out/uploads/<name>/<problem>.log`.
Exit 0 is reported as "uploaded (uploader exit 0; remote content not
verified)", never as verified. The uploader path is resolved once and used
both for the existence check and for execution, which fixes Rime issue
#94.

Not covered by the pack: statements, editorials, limits and communication
problems. The reactive ABI also needs confirming against the official
backend. The pack and upload are tested only with a stand-in uploader.
