from agent_trail.ingest_git import Change, parse_log


def test_numstat_binary_rename_and_literal_whitespace():
    sha = b"a" * 40
    raw = b"\0".join([
        b"", sha, b"", b"Maya Chen", b"maya@example.test", b"Maya Chen", b"maya@example.test",
        b"1780011111", b"[trail-2] Move icons [TRAIL-2] [ABC_1]",
        b"Author worker: codex (gpt-6.2-sol).\n\nco-authored-by: Claude <noreply@anthropic.com>\n",
        b"\n1\t2\t", b"icons/old\tname.svg", b"icons/ leading\nname.svg",
        b"-\t-\ticons/chip.bin",
        b"2\t0\t\nstarts with LF.txt", b"",
    ])
    commit, = parse_log(raw)
    assert commit.changes == (
        Change("icons/ leading\nname.svg", 1, 2, "icons/old\tname.svg"),
        Change("icons/chip.bin", None, None), Change("\nstarts with LF.txt", 2, 0),
    )
    assert commit.author.kind == "Human"
    assert [(person.name, person.kind) for person in commit.coauthors] == [("Claude", "Agent")]
    assert commit.worker.name == "Codex"
    assert commit.model == "gpt-6.2-sol"
    assert commit.tasks == ("TRAIL-2", "ABC_1")


def test_merge_followed_by_commit_and_revert_trailer():
    first, second, merge, undo = (bytes([c]) * 40 for c in b"abcd")
    identity = [b"Maya", b"maya@example.test", b"Codex", b"codex@example.test"]
    raw = b"\0".join([
        b"", merge, first + b" " + second, *identity, b"1780011111", b"Merge", b"", b"", b"",
        undo, merge, *identity, b"1780011112", b'Revert "Merge"',
        b"This reverts commit " + merge + b", reversing\nchanges made to " + first + b".\n",
        b"\n0\t3\tpolicy.py", b"",
    ])
    merge_commit, revert = parse_log(raw)
    assert merge_commit.parents == (first.decode(), second.decode())
    assert merge_commit.committer.kind == "Agent"
    assert merge_commit.changes == ()
    assert revert.reverts == merge.decode()
    assert revert.changes == (Change("policy.py", 0, 3),)
