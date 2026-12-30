#!/usr/bin/env python3
"""Mutation proof for sprint's selftest: each mutant is a small edit of a scratch copy, and the named check must go red.

Nothing installed is touched. Usage: python3 mutants.py"""
import concurrent.futures, os, subprocess, sys, tempfile

SOURCE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sprint")

# name: (find, replace, part of the check that must fail)
MUTANTS = {
    "start-on-open-work": ('if progress.stage == "WAITS":\n        refuse(', 'if False:\n        refuse(', "a run on open work"),
    "one-parent-is-enough": ("and all(p in progress", "and any(p in progress", "the open gate alone is not enough"),
    "self-review": ("if progress.agent() == args.agent:", "if False:", "the builder may not review"),
    "high-does-not-hold": ('"fix" and f["level"] in "HM"', '"fix" and f["level"] in "M"', "last review fixed a high stays open"),
    "medium-does-not-hold": ('"fix" and f["level"] in "HM"', '"fix" and f["level"] in "H"', "last review fixed a medium stays open"),
    "toss-holds": ('if f["verdict"] == "fix" and', "if", "a tossed medium does not hold"),
    "toss-without-reason": ('if match[1] == "toss" and not', "if False and not", "a toss needs a reason"),
    "close-without-review": ('("REVIEWED", "RUNNING"))', '("BUILD", "REVIEWED", "RUNNING"))', "closes only after a review"),
    "close-mid-round": ('("REVIEWED", "RUNNING"))', '("REVIEW", "REVIEWED", "RUNNING"))', "in the middle of a round"),
    "reviewer-sees-rounds": ("            if args.slug:\n", "            if False:\n", "but no rounds"),
    "lost-durations": ('node.steps[-1]["ended"] = event["at"]', "pass", "when every step of a task began and ended"),
    "empty-proof": ("if not args.proof.strip():", "if False:", "a proof may not be empty"),
    "graph-not-locked": ("if graph_of(self.plan) != locked:", "if False:", "a moved arrow is refused"),
    "silent-edits": ("        if edited:", "        if False:", "an edit that is not recorded"),
    "closed-text-changes": ('if args.slug != "plan" and sprint.node(args.slug)[1].done():', "if False:", "the text of a closed task stays"),
    "closed-reopens": ("if progress.done():\n        refuse(", "if False:\n        refuse(", "a closed task never opens again"),
    "ended-reopens": ("        if self.ended:\n            refuse(", "        if False:\n            refuse(", "a closed sprint never opens again"),
    "no-lock": ("fcntl.flock(self.lock, fcntl.LOCK_EX)", "pass", "leave 30 lines in the history"),
    "touches-ignored": ("            if both:", "            if False:", "side by side in one folder"),
    "touches-parts-ignored": ('(outer + "/", outer + ":")', '(outer + "/",)', "side by side in one part of a file"),
    "closed-still-clashes": ("[s for s in nodes if s not in closed]", "list(nodes)", "what a closed task touched is free again"),
    "circle-allowed": ("    if circle:", "    if False:", "a circle"),
    "two-ends": ("if len(ends) > 1:", "if len(ends) > 9:", "a second end"),
    "end-of-any-kind": ('elif nodes[ends[0]].kind != "task":', "elif False:", "an end that is no task"),
    "double-arrow": ("            if through:", "            if False:", "an arrow that is there already"),
    "unmerged-run": ("len(tasks) > 1:", "len(tasks) > 9:", "a run on two unmerged tasks"),
    "silent-merge": ("if kind in REVIEWED and len(after) > 1 and", "if False and", "a merge that does not say"),
    "page-breaks": ('.replace("</", "<\\\\/")', "", "does not break the page"),
    "early-close": ("    if left:\n        refuse(", "    if False:\n        refuse(", "cannot close early"),
}


def is_caught(name):
    """Return what went wrong, or an empty string if the selftest caught this mutant at the right check."""
    find, replace, check = MUTANTS[name]
    source = open(SOURCE).read()
    if source.count(find) != 1:
        return f"its text stands {source.count(find)} times in sprint, not once"
    with tempfile.TemporaryDirectory() as folder:
        copy = os.path.join(folder, "sprint")
        with open(copy, "w") as file:
            file.write(source.replace(find, replace))
        out = subprocess.run([sys.executable, copy, "--selftest"], capture_output=True, text=True)
    red = [line for line in out.stdout.splitlines() if "✗" in line]
    return "" if any(check in line for line in red) else f"survived. Red: {red[:3]} {out.stderr[-200:]}"


if __name__ == "__main__":
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        results = dict(zip(MUTANTS, pool.map(is_caught, MUTANTS)))
    for name, problem in results.items():
        print(f"  {'✗' if problem else '✓'} {name}{': ' + problem if problem else ''}")
    sys.exit(any(results.values()))
