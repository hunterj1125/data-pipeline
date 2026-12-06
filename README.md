# Automated CSV Data Pipeline

A config-driven pipeline that watches an inbox folder for messy CSV files,
validates and cleans them against a schema you define, keeps a full audit
trail of every change, quarantines anything that fails, and emails a run
summary — plus an immediate alert with the log attached when something breaks.

This is the "senior" version of a CSV cleanup script: not a one-off fix, but a
small system a business can depend on. Everything a new client deployment
needs to change — folders, columns, rules, email — lives in `config.toml`.
The code does not change between clients.

## What it does, step by step

For every CSV dropped into `data/inbox/`:

1. **Fingerprint** — the file's SHA-256 is checked against a registry.
   The exact same file dropped in twice is skipped, never double-processed.
2. **Load** — an unparseable file is quarantined and an alert goes out.
3. **Structure check** — a missing required column is fatal: the whole file
   is quarantined (its data can't be trusted), and an alert goes out.
4. **Clean** — column names normalised; whitespace trimmed; case rules
   applied (emails lowercased, names title-cased, states uppercased);
   dates parsed from common formats into ISO `YYYY-MM-DD`; numbers coerced;
   exact duplicates and duplicates on `unique` columns removed.
   **Every single change is written to the audit log** with the file, row,
   column, before value, after value, and the rule that fired.
5. **Row validation** — rows that still fail (missing required value, invalid
   email, value outside the allowed list, number out of bounds) are separated
   into a *rejected* file with a plain-English reason per row. Good rows are
   never held hostage by bad ones.
6. **Outputs** — cleaned file to `data/processed/`, rejected rows (if any) to
   `data/quarantine/`, the original archived to `data/archive/`.
7. **Report** — a run summary is printed/logged and emailed (if enabled).
   On failure, an alert email goes out immediately with the run log attached.

## Quick start (VS Code)

1. Open this folder in VS Code (`File > Open Folder`).
2. Open a terminal in VS Code (`Terminal > New Terminal`) and create an
   environment:
   ```
   python -m venv .venv
   .venv\Scripts\activate        (Windows)   |   source .venv/bin/activate  (Mac/Linux)
   pip install -r requirements.txt
   ```
3. Try the demo: copy the sample into the inbox and run once:
   ```
   copy samples\customers_messy.csv data\inbox\     (Windows)
   cp samples/customers_messy.csv data/inbox/       (Mac/Linux)
   python run.py
   ```
4. Look at `data/processed/` (cleaned file), `data/quarantine/` (rejected
   rows + reasons), and `logs/audit.jsonl` (every change, traced).

Verified demo result on the bundled sample: **13 rows in → 6 clean rows out,
5 rows rejected with reasons, 2 duplicate rows dropped, 41 changes audited.**

## Run modes

| Command | Behaviour |
|---|---|
| `python run.py` | Process the inbox once. Exit 0 = fine, 1 = a file failed, 2 = inbox empty. |
| `python run.py --watch` | Keep scanning the inbox on the configured interval — hands-off mode. |
| `python run.py --config other.toml` | Run with a different configuration (one per client). |

For a paying client, schedule `python run.py` with Windows Task Scheduler or
cron. The exit codes let the scheduler react to failures, and the email alert
means you hear about a break before the client does.

## Configuration (`config.toml`)

- `[pipeline]` — the four folders, file pattern, duplicate protection,
  watch interval.
- `[[schema.columns]]` — one block per column: `type`
  (`string | email | date | int | float`), `required`, `unique`, `case`
  (`lower | upper | title`), `min`/`max` for numbers, `allowed` value lists.
  Adapting to a new client's file = editing these blocks, nothing else.
- `[email]` — SMTP host/port, sender, recipients, and the two switches:
  `send_summary_on_success`, `alert_on_failure`.

## Email setup

Credentials are read from environment variables only — never from files:

```
PIPELINE_SMTP_USER=you@example.com
PIPELINE_SMTP_PASSWORD=xxxx   (an app password, not your real password)
```

Set `enabled = true` in the `[email]` section of `config.toml` and set the
recipients. With `enabled = false` (the default), the pipeline logs
"would have sent" lines instead — safe for development and demos.

## Tests

```
python -m pytest tests/ -q
```

Three tests cover the full lifecycle: end-to-end on the messy sample
(counts, spot-checked cleaned values, rejection reasons, audit trail),
duplicate-file protection, and quarantine of a structurally bad file.

## Project layout

```
run.py                  entry point (once / --watch / --config)
config.toml             ALL client-specific settings live here
pipeline/
  config.py             loads + validates config.toml
  ingest.py             inbox scanning, SHA-256 duplicate registry
  validate.py           structure (fatal) + row-level validation
  clean.py              transformations, each one audited
  audit.py              run log (rotating) + JSONL audit trail
  notify.py             summary + failure-alert emails (stdlib SMTP)
  orchestrator.py       per-file lifecycle, run summary, exit codes
samples/                the messy demo file
tests/                  pytest suite
data/                   inbox / processed / quarantine / archive
logs/                   pipeline.log, audit.jsonl, processed_registry.json
```

## The service model (why it's built this way)

A one-off cleanup script is a single payment. This is built to be a
**monthly service**: it runs itself, proves what it did (audit trail),
tells you when it breaks (alert + log), and keeps your upkeep to reviewing
the emailed summaries. Maintenance is a quick review, not re-running code —
and every client's rules live in one config file you can adjust without
touching the engine.
