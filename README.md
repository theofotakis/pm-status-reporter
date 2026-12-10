# pm-status-reporter

A small CLI that pulls tasks from a [ClickUp](https://clickup.com) list via the
ClickUp API v2 and renders a **Markdown weekly status report** — counts plus
Done / In Progress / Blocked / Next week sections — so a weekly update can be
pasted into a meeting note, email or chat in one step.

## What it does

1. Fetches tasks from one ClickUp list (`GET /api/v2/list/{list_id}/task`,
   paginated, subtasks included).
2. Groups them by status into four report sections.
3. Writes `reports/status-YYYY-MM-DD.md` and prints the report to stdout.

### Status mapping

| ClickUp status | Report section |
|---|---|
| `Closed`, `done`, `complete` | Done this week |
| `in progress`, `in development`, `in review`, `in design`, `ready for deployment` | In Progress |
| `on hold`, `blocked` | Blocked / Needs attention |
| `Open`, `prioritized`, `to do` (and anything unrecognised) | Next week |

Unrecognised statuses fall into **Next week** (backlog) rather than being
silently dropped. The mapping lives in `status_reporter.py`
(`DONE_STATUSES`, `IN_PROGRESS_STATUSES`, `BLOCKED_STATUSES`,
`NEXT_WEEK_STATUSES`) — edit it there if your space uses different names.

## Setup

Requires **Python 3.11+**.

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## Configuration

The script reads everything from the environment or CLI flags. **No token or
ID is hardcoded anywhere in this repo.**

| Variable | Required | Purpose |
|---|---|---|
| `CLICKUP_API_TOKEN` | Yes | Your ClickUp personal API token |
| `CLICKUP_LIST_ID` | Yes (or `--list-id`) | The ClickUp list to report on |
| `CLICKUP_SPACE_ID` | No | Shown in the report header for reference |

Copy the template and fill in your own values (the file is git-ignored):

```bash
cp .env.example .env
# edit .env with your token and list id
export $(grep -v '^#' .env | xargs)   # or use direnv / your shell of choice
```

> **Security:** the token is read from the environment at runtime only. It is
> never written to a file by this tool and must never be committed. `.env` is
> listed in `.gitignore`; only `.env.example` (placeholders) is tracked.

The ClickUp space used with this tool is called **"Fotakis projects"** and the
list **"Q1 2027"** — those are names, not secrets. Their IDs still come from
`CLICKUP_SPACE_ID` / `CLICKUP_LIST_ID`, never from the code.

## Usage

```bash
# Report on this week's Monday, using CLICKUP_LIST_ID from the environment
python status_reporter.py

# Explicit list and week
python status_reporter.py --list-id 123456789 --week-start 2026-12-07

# Print only, don't write a file
python status_reporter.py --list-id 123456789 --stdout-only

# Write to a custom path
python status_reporter.py --list-id 123456789 --output my-report.md
```

### Flags

| Flag | Default | Description |
|---|---|---|
| `--list-id` | `$CLICKUP_LIST_ID` | ClickUp list id |
| `--space-id` | `$CLICKUP_SPACE_ID` | ClickUp space id (header only) |
| `--week-start` | This week's Monday | Monday of the reported week, `YYYY-MM-DD` |
| `--output` | `reports/status-YYYY-MM-DD.md` | Output file path |
| `--stdout-only` | off | Print to stdout, don't write a file |

## Report structure

See [`example-report.md`](example-report.md) for a sample. Every report has:

- **Header** — week range, generation timestamp, list id.
- **Summary** — total task count and per-section counts.
- **Done this week** — tasks closed during the week.
- **In Progress** — tasks currently being worked on.
- **Blocked / Needs attention** — on-hold tasks that need a decision or help.
- **Next week** — open / prioritised backlog items planned next.

Each task line shows its name, assignees and due date (when set), plus its
original ClickUp status in brackets.

## Errors

- Missing `CLICKUP_API_TOKEN` → clear error, exit code 1.
- HTTP 401 → token rejected; 403 → token can't access the list; 404 → list id
  wrong; 429 → ClickUp rate limit (100 req/min per token), wait and retry.
- Network failures exit with a message instead of a traceback.

## License

MIT — see [LICENSE](LICENSE).
