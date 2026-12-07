"""Summarise a showdown run as Markdown and CSV.

    python scripts/showdown_report.py shared/showdown/pilot-1
"""

import csv
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import showdown  # noqa: E402


def load(folder):
    rows = {}
    for line in (folder / "data" / "results.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        transcript = folder / "data" / "transcripts" / f"{row['task']}__{row['contender']}.jsonl"
        if transcript.exists() and row["contender"] in showdown.CONTENDERS:  # Apply the current flagging rules.
            row["violations"] = showdown.parse_transcript(transcript, row["contender"])["violations"]
        elif transcript.exists() and row["contender"] == showdown.DESKTOP:
            row["violations"] = showdown.parse_session(transcript)["violations"]
        rows[row["task"], row["contender"]] = row  # A rerun of the same cell replaces the earlier one.
    return list(rows.values())


# USD per million tokens. The headless runs report both cost and token counts, and these rates
# reproduce every one of their costs exactly, so they also price a run that reports tokens only.
RATES = {"input": 2.0, "output": 10.0, "cache_read": 0.10, "cache_write": 4.0}


def cost(row):
    """Return the run's cost and whether it had to be worked out from its token counts."""
    if row.get("cost_usd") is not None:
        return row["cost_usd"], False
    if row.get("tokens"):
        return sum(row["tokens"][kind] * rate for kind, rate in RATES.items()) / 1e6, True
    return None, False


def money(value, estimated=False):
    return "n/a" if value is None else f"{'~' if estimated else ''}${value:.2f}"


def seconds(value):
    return "n/a" if value is None else f"{value:.0f} s"


def total_tokens(row):
    tokens = row.get("tokens")
    return sum(tokens.values()) if tokens else None


def summarise(rows, contender, kind=None):
    mine = [row for row in rows if row["contender"] == contender and (kind is None or row["kind"] == kind)]
    walls = [row["wall_s"] for row in mine if row.get("wall_s") is not None]
    costs = [cost(row)[0] for row in mine if cost(row)[0] is not None]
    tokens = [total_tokens(row) for row in mine if total_tokens(row) is not None]
    calls = [row["tool_calls"] for row in mine if row.get("tool_calls") is not None]
    return {
        "runs": len(mine), "passed": sum(bool(row["passed"]) for row in mine),
        "wall_total": sum(walls) if walls else None, "wall_median": statistics.median(walls) if walls else None,
        "calls": sum(calls) if calls else None, "cost": sum(costs) if costs else None,
        "tokens": sum(tokens) if tokens else None,
        "violations": sum(len(row.get("violations") or []) for row in mine),
        "estimated": any(cost(row)[1] for row in mine),
    }


def main(folder):
    rows = load(folder)
    run = json.loads((folder / "data" / "run.json").read_text())
    tasks = list(dict.fromkeys([task["id"] for task in run["tasks"]] + [row["task"] for row in rows]))
    prompts = {task["id"]: task for task in showdown.TASKS} | {task["id"]: task for task in run["tasks"]}
    contenders = [name for name in dict.fromkeys(row["contender"] for row in rows)]
    lines = [f"# Showdown: {folder.name}", "",
             f"Model `{next((row['model'] for row in rows if row.get('model')), run['model'])}` at effort "
             f"`{run['effort']}`, on `{run['target']}`. One run per cell. Limit {run['limit_s']} s per run.", "",
             "## Totals", "",
             "| Contender | Passed | Total time | Median time | Tool calls | Tokens | Cost | Rule flags |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for name in contenders:
        total = summarise(rows, name)
        lines.append(f"| {name} | {total['passed']}/{total['runs']} | {seconds(total['wall_total'])} | "
                     f"{seconds(total['wall_median'])} | {total['calls'] if total['calls'] is not None else 'n/a'} | "
                     f"{format(total['tokens'], ',') if total['tokens'] is not None else 'n/a'} | {money(total['cost'], total['estimated'])} | "
                     f"{total['violations']} |")
    if any(total["estimated"] for total in (summarise(rows, name) for name in contenders)):
        lines += ["", "`~` marks a cost worked out from token counts at the rates the other runs were billed at; "
                  "the run itself was not billed per token."]
    kinds = list(dict.fromkeys(row["kind"] for row in rows))
    lines += ["", "## By kind of task", "", "Each cell: passed, total time.", "",
              "| Contender | " + " | ".join(kinds) + " |", "| --- |" + " ---: |" * len(kinds)]
    for name in contenders:
        parts = [summarise(rows, name, kind) for kind in kinds]
        lines.append(f"| {name} | " + " | ".join(f"{part['passed']}/{part['runs']}, {seconds(part['wall_total'])}"
                                                 if part["runs"] else "not run" for part in parts) + " |")
    lines += ["", "## Every run", "", "Each cell: result, wall time, tool calls, cost.", "",
              "| Task | " + " | ".join(contenders) + " |", "| --- |" + " --- |" * len(contenders)]
    cells = {(row["task"], row["contender"]): row for row in rows}
    for task in tasks:
        parts = []
        for name in contenders:
            row = cells.get((task, name))
            if row is None:
                parts.append("not run")
                continue
            verdict = "PASS" if row["passed"] else ("TIMEOUT" if row.get("timed_out") else "FAIL")
            calls = row.get("tool_calls")
            parts.append(f"{verdict}, {seconds(row.get('wall_s'))}, {calls if calls is not None else 'n/a'} calls, "
                         f"{money(*cost(row))}")
        lines.append(f"| {task} | " + " | ".join(parts) + " |")
    lines += ["", "## Failed checks", ""]
    failed = [row for row in rows if not row["passed"]]
    for row in failed:
        missed = [label for label, good in (row.get("checks") or {}).items() if not good]
        reason = row.get("harness_error") or ("timed out; " if row.get("timed_out") else "") + "; ".join(missed)
        lines.append(f"- **{row['task']} / {row['contender']}**: {reason}. "
                     f"Answer: {' '.join((row.get('answer') or 'none').split())[:260]}")
    if not failed:
        lines.append("None.")
    lines += ["", "## Rule flags", "",
              "Calls that reach files, settings or the system without the user interface. Flags on `execute_script` "
              "are a keyword match and need a read of the script.", ""]
    flagged = [row for row in rows if row.get("violations")]
    for row in flagged:
        for violation in row["violations"]:
            lines.append(f"- **{row['task']} / {row['contender']}**: `{' '.join(violation.split())[:300]}`")
    if not flagged:
        lines.append("None.")
    described = folder / "data" / "contenders.json"
    if described.exists():
        lines += ["", "## Contenders", "", "| Contender | Version | Tools | Tool definitions | How it ran |",
                  "| --- | --- | ---: | ---: | --- |"]
        for name, about in json.loads(described.read_text()).items():
            lines.append(f"| {name} | {about['version']} | {about['tools']} | {about['schema']} | {about['ran']} |")
    notes = folder / "notes.md"
    if notes.exists():
        lines += ["", "## Notes", "", notes.read_text(encoding="utf-8").strip()]
    lines += ["", "## Tasks", ""]
    for task in (prompts[name] for name in tasks):
        lines.append(f"- **{task['id']}** ({task['kind']}, {task['skill']}): {' '.join(task['prompt'].split())}")
    (folder / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    with (folder / "data" / "results.csv").open("w", newline="", encoding="utf-8") as out:
        writer = csv.writer(out)
        writer.writerow(["task", "kind", "contender", "passed", "timed_out", "wall_s", "agent_ms", "api_ms", "turns",
                         "tool_calls", "images", "result_chars", "input_tokens", "output_tokens", "cache_read_tokens",
                         "cache_write_tokens", "cost_usd", "cost_estimated", "rule_flags", "access_requests", "recording",
                         "failed_checks"])
        for task in tasks:
            for name in contenders:
                row = cells.get((task, name))
                if row is None:
                    continue
                tokens = row.get("tokens") or {}
                writer.writerow([row["task"], row["kind"], name, row["passed"], row.get("timed_out"), row.get("wall_s"),
                                 row.get("agent_ms"), row.get("api_ms"), row.get("turns"), row.get("tool_calls"),
                                 row.get("images"), row.get("result_chars"), tokens.get("input"), tokens.get("output"),
                                 tokens.get("cache_read"), tokens.get("cache_write"),
                                 None if cost(row)[0] is None else round(cost(row)[0], 4), cost(row)[1],
                                 len(row.get("violations") or []), len(row.get("permissions") or []),
                                 row.get("recording"),
                                 "; ".join(label for label, good in (row.get("checks") or {}).items() if not good)])
    print("\n".join(lines))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
