# Repository instructions

Exchainge converts agent plugin marketplaces through a host-neutral IR. Python is
the reference implementation. A Go port is planned, so keep the contract outside
Python.

## Always

- `schema/Ir.pkl` and `conformance/` are the contract. A change to IR shape or
  host behavior updates them in the same change as the code.
- Report losses as findings. A projection never drops a value silently.
- Keep the runtime on the standard library. Development tools live in the `dev`
  dependency group.
- Goldens change only through `EXCHAINGE_UPDATE_GOLDENS=1` and a reviewed diff.
- Host conventions you have not verified against a native host are stated as
  unverified in `docs/evaluation.md`.

## Before handoff

Run `bin/check`. It needs Pkl on `PATH` or in `PKL_BIN`. Report format, lint,
type checking, and tests as passed, failed, skipped, or not run.
