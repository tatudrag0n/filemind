# Contributing to FileMind

Thanks for your interest. FileMind is a local-first file organizer:
no cloud, no deletion, every move is planned first and undoable.

## Ground rules (the safety contract)

These are not negotiable; PRs that break them will not be merged:

1. **Never delete files.** Duplicates go to `_Duplicates/`, nothing is removed.
2. **Plan before apply.** `plan` must show every move before `apply` runs.
3. **Undo must restore everything** an apply did.
4. **Local only.** Network access stays on `127.0.0.1` (your local LLM server).
   No telemetry, no cloud APIs.

## Development

```bash
git clone https://github.com/tatudrag0n/filemind
cd filemind
python -m filemind doctor   # environment check
python -m pytest tests/     # if pytest is available
```

Python 3.10+. Optional deps (`pyyaml`, `requests`, `Pillow`, `pypdf`)
must stay optional: the tool has to run without them.

## Issues

Bug reports: include your OS, Python version, which local LLM backend
(Strata / Ollama / other), and the exact command you ran.
Feature requests: describe the folder mess you are trying to solve,
not just the feature.

## Pull requests

Small, focused PRs. If you touch move/undo logic, add a test that
proves undo restores the original tree.
