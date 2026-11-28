"""Read the ancestry of HEAD using Git's NUL-terminated numstat format."""

from dataclasses import dataclass
from pathlib import Path
import re
import subprocess


@dataclass(frozen=True)
class Actor:
    key: str
    name: str
    email: str
    kind: str


@dataclass(frozen=True)
class Change:
    path: str
    added: int | None
    deleted: int | None
    old_path: str | None = None


@dataclass(frozen=True)
class Commit:
    sha: str
    parents: tuple[str, ...]
    author: Actor
    committer: Actor
    coauthors: tuple[Actor, ...]
    worker: Actor | None
    model: str | None
    time: int
    subject: str
    tasks: tuple[str, ...]
    reverts: str | None
    changes: tuple[Change, ...]


COAUTHOR = re.compile(r"^Co-Authored-By:\s*(.+?)\s*<([^>]+)>\s*$", re.I)
WORKER = re.compile(r"^Author worker:[ \t]*([\w.-]+)(?:[ \t]*\(([^)]+)\))?", re.I)
TASK = re.compile(r"\[([A-Za-z0-9][A-Za-z0-9_-]*)\]")
REVERT = re.compile(r"^This reverts commit ([a-f0-9]{40}|[a-f0-9]{64})(?:\.|,|$)", re.M)
AGENTS = (
    ("codex", "Codex", r"\bcodex\b|\bnoreply@openai\.com$"),
    ("claude", "Claude", r"\bclaude\b|\bnoreply@anthropic\.com$"),
    ("copilot", "Copilot", r"\bcopilot\b"),
    ("cursor", "Cursor", r"\bcursor\b"),
    ("dependabot", "Dependabot", r"\bdependabot\b"),
)


def actor(name: str, email: str, *, worker: bool = False) -> Actor:
    if not worker:
        for key, display, pattern in AGENTS:
            if re.search(pattern, f"{name} {email}", re.I):
                return Actor(f"agent:{key}", display, "", "Agent")
        return Actor(f"human:{email.casefold() or name.casefold()}", name, email, "Human")
    for key, display, pattern in AGENTS:
        if re.search(pattern, name, re.I):
            return Actor(f"agent:{key}", display, "", "Agent")
    return Actor(f"agent:{name.casefold()}", name, "", "Agent")


def parse_commit(fields: list[str], changes: list[Change]) -> Commit:
    sha, parents, name, email, committer, committer_email, time, subject, body = fields
    coauthors = []
    worker = model = None
    for line in body.splitlines():
        if match := COAUTHOR.fullmatch(line):
            coauthors.append(actor(*match.groups()))
        if match := WORKER.match(line):
            worker = actor(match[1], "", worker=True)
            model = match[2]
    revert = REVERT.search(body)
    return Commit(
        sha, tuple(parents.split()), actor(name, email), actor(committer, committer_email),
        tuple(dict.fromkeys(coauthors)), worker, model, int(time), subject,
        tuple(dict.fromkeys(task.upper() for task in TASK.findall(subject))),
        revert[1] if revert else None, tuple(changes),
    )


def decode(data: bytes) -> str:
    return data.decode("utf-8", errors="backslashreplace")


def parse_log(raw: bytes) -> list[Commit]:
    """Read a fixed-width header, then numstat records until the next marker."""
    tokens = iter(raw.split(b"\0"))
    commits = []
    if next(tokens) != b"":
        raise ValueError("Missing Git commit marker")
    for sha in tokens:
        if not sha:
            continue
        if not re.fullmatch(rb"[0-9a-f]{40}|[0-9a-f]{64}", sha):
            raise ValueError("Invalid Git commit header")
        fields = [decode(sha)]
        for _ in range(8):
            field = next(tokens, None)
            if field is None:
                raise ValueError("Truncated Git commit header")
            fields.append(decode(field))
        changes = []
        for token in tokens:
            if token == b"":
                break
            added, deleted, path = token.removeprefix(b"\n").split(b"\t", 2)
            old_path = None
            if not path:
                old_path = decode(next(tokens, b""))
                path = next(tokens, b"")
                if not old_path or not path:
                    raise ValueError("Truncated Git rename record")
            changes.append(Change(
                decode(path), None if added == b"-" else int(added),
                None if deleted == b"-" else int(deleted), old_path,
            ))
        commits.append(parse_commit(fields, changes))
    return commits


def git(repo: Path, *args: str) -> bytes:
    process = subprocess.run(
        ["git", "--no-pager", "-C", str(repo), *args], capture_output=True, check=False,
    )
    if process.returncode:
        raise ValueError(f"Git {args[0]} failed: {decode(process.stderr).strip()}")
    return process.stdout


def repo_root(repo: Path) -> Path:
    return Path(decode(git(repo, "rev-parse", "--show-toplevel").rstrip(b"\r\n"))).resolve()


def read_history(repo: Path) -> list[Commit]:
    return parse_log(git(
        repo, "log", "--date-order", "--reverse", "--no-color", "--no-notes",
        "--no-show-signature", "--no-ext-diff", "--no-textconv", "--diff-merges=off",
        "--find-renames", "--numstat", "-z",
        "--format=format:%x00%H%x00%P%x00%an%x00%ae%x00%cn%x00%ce%x00%ct%x00%s%x00%b%x00",
        "HEAD", "--",
    ))
