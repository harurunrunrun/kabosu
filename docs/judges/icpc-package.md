# ICPC legacy problem package

`kabosu export icpc-package` writes the DOMjudge package layout
(`problem.yaml`, `data/`, `output_validators/`, `input_validators/`,
`problem_statement/`, `submissions/`) without `domjudge-problem.ini`. The
legacy format has no fixed time limit, so kabosu writes the configured one
to `kabosu-time-limit.txt` and reports it as adapted. This adapter is
export-only; uploading is reported as unsupported.
