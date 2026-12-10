#!/usr/bin/env python3
"""Weekly status report generator for ClickUp tasks.

Fetches tasks from a ClickUp list via the ClickUp API v2 and renders a
Markdown weekly status report, grouped by status:

    ClickUp status                       -> Report section
    -----------------------------------    ----------------
    closed / done / complete             -> Done this week
    in progress / in development /       -> In Progress
    in review / in design /
    ready for deployment
    on hold                              -> Blocked / Needs attention
    open / prioritized / to do           -> Next week
    anything else                        -> Next week (backlog)

Configuration (no secrets are ever hardcoded):

    Environment variables:
        CLICKUP_API_TOKEN   Personal API token (required)
        CLICKUP_LIST_ID     Default ClickUp list id (optional if --list-id given)
        CLICKUP_SPACE_ID    Optional, recorded in the report header for reference

    CLI flags override the environment variables.

Usage:
    python status_reporter.py --list-id 123456789 --week-start 2026-12-07
    python status_reporter.py --list-id 123456789 --output reports/status-2026-12-07.md

The token is read from the environment at runtime only. Never commit a
real token: see .env.example and keep .env out of version control.
"""

from __future__ import annotations

import argparse
import datetime
import os
import sys
from pathlib import Path

import requests

API_BASE = "https://api.clickup.com/api/v2"
REQUEST_TIMEOUT = 30

# --- Status mapping -------------------------------------------------------
# Keys are normalised ClickUp status names (lowercased, stripped).
# Values are the report section each status belongs to.

DONE_STATUSES = {"closed", "done", "complete", "completed"}
IN_PROGRESS_STATUSES = {
    "in progress",
    "in development",
    "in review",
    "in design",
    "ready for deployment",
    "doing",
}
BLOCKED_STATUSES = {"on hold", "blocked", "waiting"}
NEXT_WEEK_STATUSES = {"open", "prioritized", "to do", "todo", "backlog", "new"}

SECTION_ORDER = ("Done this week", "In Progress", "Blocked / Needs attention", "Next week")
SECTION_TITLES = {
    "Done this week": "Done this week",
    "In Progress": "In Progress",
    "Blocked / Needs attention": "Blocked / Needs attention",
    "Next week": "Next week",
}


def normalise_status(status: str) -> str:
    """Lowercase and strip a ClickUp status string for mapping."""
    return (status or "").strip().lower()


def section_for_status(status: str) -> str:
    """Map a ClickUp status to a report section."""
    s = normalise_status(status)
    if s in DONE_STATUSES:
        return "Done this week"
    if s in IN_PROGRESS_STATUSES:
        return "In Progress"
    if s in BLOCKED_STATUSES:
        return "Blocked / Needs attention"
    # Open / prioritized / to do and anything unrecognised go to Next week
    # (backlog) rather than being silently dropped.
    return "Next week"


def fetch_tasks(list_id: str, token: str) -> list[dict]:
    """Fetch all tasks from a ClickUp list, following pagination.

    GET /api/v2/list/{list_id}/task — returns tasks in pages of up to 100.
    Raises SystemExit with a clear message on auth / API errors.
    """
    headers = {"Authorization": token, "Content-Type": "application/json"}
    tasks: list[dict] = []
    page = 0
    while True:
        try:
            resp = requests.get(
                f"{API_BASE}/list/{list_id}/task",
                headers=headers,
                params={"page": page, "subtasks": "true"},
                timeout=REQUEST_TIMEOUT,
            )
        except requests.RequestException as exc:
            print(f"Error: could not reach the ClickUp API: {exc}", file=sys.stderr)
            sys.exit(1)

        if resp.status_code == 401:
            print(
                "Error: ClickUp rejected the token (HTTP 401). "
                "Check that CLICKUP_API_TOKEN is a valid personal API token.",
                file=sys.stderr,
            )
            sys.exit(1)
        if resp.status_code == 403:
            print(
                "Error: ClickUp denied access to this list (HTTP 403). "
                "Check that the token has access to the list and that "
                "CLICKUP_LIST_ID is correct.",
                file=sys.stderr,
            )
            sys.exit(1)
        if resp.status_code == 404:
            print(
                f"Error: ClickUp list {list_id} was not found (HTTP 404). "
                "Check CLICKUP_LIST_ID / --list-id.",
                file=sys.stderr,
            )
            sys.exit(1)
        if resp.status_code == 429:
            retry_after = resp.headers.get("Retry-After", "60")
            print(
                f"Error: ClickUp rate limit reached (HTTP 429). "
                f"Wait {retry_after}s and try again.",
                file=sys.stderr,
            )
            sys.exit(1)
        if not resp.ok:
            print(
                f"Error: ClickUp API returned HTTP {resp.status_code}: "
                f"{resp.text[:300]}",
                file=sys.stderr,
            )
            sys.exit(1)

        data = resp.json()
        page_tasks = data.get("tasks", [])
        tasks.extend(page_tasks)
        if data.get("last_page", True) or not page_tasks:
            break
        page += 1

    return tasks


def group_tasks(tasks: list[dict]) -> dict[str, list[dict]]:
    """Group raw ClickUp task dicts into report sections."""
    grouped: dict[str, list[dict]] = {section: [] for section in SECTION_ORDER}
    for task in tasks:
        status = (task.get("status") or {}).get("status", "")
        grouped[section_for_status(status)].append(task)
    return grouped


def task_line(task: dict) -> str:
    """One Markdown bullet for a task, with assignees and due date if set."""
    name = task.get("name", "(unnamed task)")
    status = (task.get("status") or {}).get("status", "")
    parts = [name]
    assignees = [
        a.get("username") or a.get("email", "")
        for a in task.get("assignees", [])
        if a.get("username") or a.get("email")
    ]
    if assignees:
        parts.append(f"({', '.join(assignees)})")
    due = task.get("due_date")
    if due:
        try:
            due_date = datetime.datetime.fromtimestamp(
                int(due) / 1000, tz=datetime.timezone.utc
            ).date()
            parts.append(f"due {due_date.isoformat()}")
        except (ValueError, TypeError, OverflowError):
            pass
    if status:
        parts.append(f"[{status}]")
    return "- " + " ".join(parts)


def render_report(
    grouped: dict[str, list[dict]],
    week_start: datetime.date,
    list_id: str,
    space_id: str | None,
) -> str:
    """Render the grouped tasks as a Markdown weekly status report."""
    total = sum(len(v) for v in grouped.values())
    week_end = week_start + datetime.timedelta(days=6)
    generated = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%d %H:%M UTC"
    )

    lines = [
        f"# Weekly Status Report — {week_start.isoformat()} to {week_end.isoformat()}",
        "",
        f"_Generated: {generated} · ClickUp list: `{list_id}`_",
    ]
    if space_id:
        lines.append(f"_ClickUp space: `{space_id}`_")
    lines += [
        "",
        "## Summary",
        "",
        f"- **Total tasks:** {total}",
        f"- **Done this week:** {len(grouped['Done this week'])}",
        f"- **In Progress:** {len(grouped['In Progress'])}",
        f"- **Blocked / Needs attention:** {len(grouped['Blocked / Needs attention'])}",
        f"- **Next week:** {len(grouped['Next week'])}",
        "",
    ]

    for section in SECTION_ORDER:
        tasks = grouped[section]
        lines.append(f"## {SECTION_TITLES[section]}")
        lines.append("")
        if not tasks:
            lines.append("_Nothing here this week._")
        else:
            lines.extend(task_line(t) for t in tasks)
        lines.append("")

    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate a Markdown weekly status report from a ClickUp list."
    )
    parser.add_argument(
        "--list-id",
        default=os.environ.get("CLICKUP_LIST_ID", ""),
        help="ClickUp list id (or set CLICKUP_LIST_ID).",
    )
    parser.add_argument(
        "--space-id",
        default=os.environ.get("CLICKUP_SPACE_ID", ""),
        help="ClickUp space id, shown in the report header (or set CLICKUP_SPACE_ID).",
    )
    parser.add_argument(
        "--week-start",
        default=None,
        help="Monday of the reported week, YYYY-MM-DD (default: this week's Monday).",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Output file path (default: reports/status-YYYY-MM-DD.md).",
    )
    parser.add_argument(
        "--stdout-only",
        action="store_true",
        help="Print the report to stdout only, do not write a file.",
    )
    return parser.parse_args(argv)


def week_monday(week_start: str | None) -> datetime.date:
    if week_start:
        try:
            return datetime.date.fromisoformat(week_start)
        except ValueError:
            print(
                f"Error: --week-start must be a date in YYYY-MM-DD format, "
                f"got {week_start!r}.",
                file=sys.stderr,
            )
            sys.exit(2)
    today = datetime.date.today()
    return today - datetime.timedelta(days=today.weekday())


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    token = os.environ.get("CLICKUP_API_TOKEN", "").strip()
    if not token:
        print(
            "Error: CLICKUP_API_TOKEN is not set.\n"
            "Set it in your environment (or in a local .env file that is never "
            "committed):\n"
            "  export CLICKUP_API_TOKEN='your-personal-api-token'\n"
            "See .env.example for the full configuration.",
            file=sys.stderr,
        )
        return 1

    list_id = (args.list_id or "").strip()
    if not list_id:
        print(
            "Error: no ClickUp list id given.\n"
            "Pass --list-id <id> or set CLICKUP_LIST_ID.",
            file=sys.stderr,
        )
        return 1

    monday = week_monday(args.week_start)
    tasks = fetch_tasks(list_id, token)
    grouped = group_tasks(tasks)
    report = render_report(
        grouped, monday, list_id, args.space_id.strip() or None
    )

    print(report)

    if not args.stdout_only:
        output = Path(args.output) if args.output else (
            Path("reports") / f"status-{monday.isoformat()}.md"
        )
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(report, encoding="utf-8")
        print(f"\nReport written to {output}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
