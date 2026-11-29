"""Summarize stored agent evidence for review and CI."""

from html import escape
import re

from .queries import answer, run_query


# At the named blast-radius query's default 3 hops, other File nodes are
# reached in two TOUCHES hops. Count these directly for all recent files.
TOP_BLAST_RADIUS = """
    MATCH (change:Commit)
    WHERE change.active
    WITH change ORDER BY change.ordinal DESC LIMIT $since_commits
    MATCH (change)-[:TOUCHES]->(file:File)
    WITH DISTINCT file
    OPTIONAL MATCH (file)<-[:TOUCHES]-(other:Commit)-[:TOUCHES]->(related:File)
    WHERE other.active AND related <> file
    RETURN file.path AS file, count(DISTINCT related) AS related_files
    ORDER BY related_files DESC, file LIMIT 10
"""


def build_report(db, since_commits):
    return {
        "unverified_changes": answer(db, "unverified"),
        "agent_trust": answer(db, "trust"),
        "since_commits": since_commits,
        "blast_radius": run_query(db, {
            "statement": TOP_BLAST_RADIUS, "parameters": {"since_commits": since_commits},
        }),
    }


def markdown_cell(value):
    text = " ".join(str(value).splitlines())
    # Escape HTML and Markdown from commit subjects and file paths.
    return re.sub(r"[\\`*_\[\]~|@]", lambda match: f"&#{ord(match[0])};", escape(text, quote=False))


def table(headers, rows, empty):
    if not rows:
        return [empty]
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join(["---"] * len(headers)) + " |"]
    lines.extend("| " + " | ".join(map(markdown_cell, row)) + " |" for row in rows)
    return lines


def render_markdown(summary):
    unverified = summary["unverified_changes"]
    lines = ["## Agent Trail", "", f"### Unverified agent changes ({len(unverified)})", ""]
    lines.extend(table(
        ("File", "Commit", "Agent(s)", "Subject"),
        [(row["file"], row["commit"][:8], ", ".join(row["agents"]), row["subject"])
         for row in unverified[:20]],
        "No unverified agent changes.",
    ))
    if len(unverified) > 20:
        lines.extend(["", f"Showing 20 of {len(unverified)} changes. See the JSON report for all rows."])

    lines.extend(["", "### Agent trust", ""])
    lines.extend(table(
        ("Agent", "Commits", "Verified", "Unverified", "Reverted", "Verified share"),
        [(row["agent"], row["commits"], row["verified"], row["unverified"], row["reverted"],
          f'{row["verified_share"]:.0%}') for row in summary["agent_trust"]],
        "No agent commits.",
    ))

    lines.extend(["", f"### Top blast-radius files (last {summary['since_commits']} commits)", ""])
    lines.extend(table(
        ("Changed file", "Related files"),
        [(row["file"], row["related_files"]) for row in summary["blast_radius"]],
        "No files changed in this window.",
    ))
    return "\n".join(lines)
