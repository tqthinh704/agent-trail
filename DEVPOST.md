# Agent Trail

## Inspiration

Coding agents can each leave clean commits and passing checks, yet the next person still has to reconstruct which check covered which change. We wanted a reviewer to go from “this file looks risky” to the commit, agent, and test evidence in a few clicks.

## What it does

Agent Trail turns Git history and JUnit or JSON reports into a local provenance graph. It surfaces unverified changes, traces a file's blast radius, ranks who can answer questions about a file, returns a JSON handoff for the next agent, and shows which agent-attributed commits had passing coverage or were reverted.

In the checkout demo, the policy test passes after Claude fixes the cart and passes again after the merge. The receipt change still has a failing test, and the later audit change has no matching coverage. The graph makes all three states visible in the same repository.

## How we built it

Python reads NUL-delimited Git numstat records so filenames and renames keep their original structure. The ingestion layer connects authors, co-authors, tasks, files, merge parents, reverts, and test evidence with parameterized Cypher. Relate stores the graph in one embedded `.rl` file. Verification traverses Git ancestry and follows the specific passing result's coverage edges. We export the same query results to a dependency-free SVG viewer that highlights the evidence behind each answer. Agents can call the same queries through Agent Trail's stdio MCP server, backed by Relate's read-only connection.

## Challenges

A passing test somewhere in the repository is easy to find. Determining whether it backs a particular change means checking which snapshot ran, how it relates to the change, and which files the passing case covers. We model each result so evidence from a newer test or another branch cannot silently inherit the wrong coverage.

## What's next

Import measured coverage alongside JUnit from CI, surface conflicting file changes across branches, and produce an evidence-backed review brief when a pull request is ready for a teammate or another agent.
