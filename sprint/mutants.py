#!/usr/bin/env python3
"""Mutation proof for sprint's selftest: each mutant is a small edit of a scratch copy, and the named check must go red.

Nothing installed is touched. Usage: python3 mutants.py"""
import concurrent.futures, os, subprocess, sys, tempfile

SOURCE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sprint")

# name: (find, replace, part of the check that must fail)
MUTANTS = {
    # what may start, and who may review
    "bad-plan-starts": ("    refuse_a_bad_plan(sprint)\n    sprint.record(", "    sprint.record(", "and does not start"),
    "start-on-open-work": ('if progress.stage == "WAITS":\n        refuse(', 'if False:\n        refuse(', "a run on open work"),
    "one-parent-is-enough": ("and all(p in progress", "and any(p in progress", "the open gate alone is not enough"),
    "closed-reopens": ('if progress.stage == "DONE":\n        refuse(', "if False:\n        refuse(", "a closed task never opens again"),
    "build-during-review": ('if progress.stage == "REVIEW":\n        refuse(', "if False:\n        refuse(", "nobody builds during a review"),
    "run-on-unreviewed-fix": ("if node.kind not in BUILDS and progress.reason_to_review():", "if False:", "a run does not go again"),
    "review-of-nothing": ('if progress.stage not in ("WORK", "REVIEW", "REVIEWED", "STOPPED"):', "if False:", "a review of nothing"),
    "self-review": ("if args.agent in progress.worked_on_it:", "if False:", "the builder may not review"),
    "takeover-forgets-the-builder": ('(set() if node.stage == "REVIEWED" else node.worked_on_it)', "set()", "the builder before may not review"),
    "stop-forgets-the-builder": ('set() if node.stage == "REVIEWED"', 'set() if node.stage in ("REVIEWED", "STOPPED")', "who was stopped may not review"),
    "stop-of-nothing": ('if progress.stage not in ("WORK", "REVIEW"):', "if False:", "what nobody holds cannot be stopped"),
    "stop-waits-for-the-edit": ("_, progress = sprint.node(args.slug)", "_, progress = sprint.unedited_node(args.slug)", "an edit does not hold up a stop"),
    "stopped-review-is-forgotten": ("        if self.is_review_unfinished:", "        if False:", "a run does not go again after a stopped review"),
    "silent-stop": ('if progress.stage in ("REVIEWED", "STOPPED"):', 'if progress.stage == "REVIEWED":', "check-open says why nobody holds it"),
    "fixer-may-review": ('False, {node.agent()}', 'False, set()', "the one who fixed may not review"),
    # rounds
    "round-nobody-opened": ('if progress.stage != "REVIEW":', "if False:", "a round that nobody opened"),
    "repeated-level-is-lost": ('nargs="+", action="extend", required', 'nargs="+", required', "a review closes with counts"),
    "repeated-proof-is-lost": ("if getattr(namespace, self.dest) is not None:", "if False:", "typed twice is not half lost"),
    "toss-without-reason": ('if match[1] == "toss" and not', "if False and not", "a toss needs a reason"),
    "high-does-not-hold": ('"fix" and f["level"] in "HM"', '"fix" and f["level"] in "M"', "last review fixed a high stays open"),
    "medium-does-not-hold": ('"fix" and f["level"] in "HM"', '"fix" and f["level"] in "H"', "last review fixed a medium stays open"),
    "toss-holds": ('if f["verdict"] == "fix" and', "if", "a tossed medium does not hold"),
    "unread-text-closes": ("if self.is_changed_since_review:", "if False:", "a text that no reviewer read"),
    "review-end-clears-the-change": ('node.stage, node.is_review_unfinished, node.worked_on_it = "REVIEWED", False, {', 'node.is_changed_since_review, node.stage, node.is_review_unfinished, node.worked_on_it = False, "REVIEWED", False, {', "a text that no reviewer read"),
    "lost-durations": ('node.steps[-1]["ended"] = event["at"]', "pass", "when every step of a task began and ended"),
    # closing
    "close-without-review": ("if progress.reason_to_review() and not minh_said:", "if False:", "closes only after a review"),
    "minhs-word-ignored": ("if progress.reason_to_review() and not minh_said:", "if progress.reason_to_review():", "Minh may skip a review"),
    "minhs-word-not-needed": ("if minh_said and not progress.reason_to_review():", "if False:", "when no review is due"),
    "minhs-word-for-runs": ("if minh_said and node.kind not in BUILDS:", "if False:", "Minh's word is not for runs"),
    "close-mid-round": ('if progress.stage not in ("WORK", "REVIEWED"):', "if False:", "in the middle of a round"),
    "old-run-is-proof": ('if node.kind not in BUILDS and progress.stage == "REVIEWED":', "if False:", "the old run is no proof"),
    "empty-words": ("if not text.strip():", "if False:", "a proof may not be empty"),
    "early-close": ("    if left:\n        refuse(", "    if False:\n        refuse(", "cannot close early"),
    "old-statement": ('    if "plan" in sprint.edited:', "    if False:", "does not close on an old statement"),
    "ended-reopens": ("    if sprint.ended:\n        refuse(f\"{name} was", "    if False:\n        refuse(f\"{name} was", "a closed sprint never opens again"),
    "silent-debt": ('if sprint.plan.sections["Debt"]:', "if False:", "and the debt"),
    "silent-plan-change": ("    if sprint.plan_changes:", "    if False:", "what changed in the plan"),
    # the history is the plan
    "files-are-the-plan": ("self.recorded if self.started else self.drafts", "self.drafts", "whatever the files say"),
    "silent-edits": ("        if unrecorded:", "        if False:", "an edit stops nothing else"),
    "silent-stranger": ("            if strangers:", "            if False:", "a file that came later does not count"),
    "edited-node-goes-on": ("        if slug in self.edited:", "        if False:", "an edit has to be recorded"),
    "closed-file-counts": (" and s not in self.closed()]", "]", "its file means nothing any more"),
    "edit-stops-readers": ("        sprint.node(args.slug)\n", "        sprint.unedited_node(args.slug)\n", "an edit does not stop a reader"),
    "closed-text-changes": ("elif slug in sprint.closed():", "elif False:", "the text of a closed task stays"),
    "graph-not-locked": ("if (old.kind, set(old.after)) != (new.kind, set(new.after)):", "if False:", "a moved arrow is refused"),
    "new-node": ("if slug not in sprint.recorded:", "if False:", "a new node is refused"),
    "stale-goal": ('if plan.sections["Close statement"] !=', "if False and None !=", "a new close statement is a new goal"),
    "no-lock": ("fcntl.flock(self.lock, fcntl.LOCK_EX)", "pass", "leave 30 lines in the history"),
    # the graph
    "touches-ignored": ("            if both:", "            if False:", "side by side in one folder"),
    "touches-parts-ignored": ('(outer + "/", outer + ":")', '(outer + "/",)', "side by side in one part of a file"),
    "touches-spelling": ('.replace("`", "").lower()', "", "spelled in another way"),
    "touches-path-spelling": ("posixpath.normpath(t.strip())", "t.strip()", "spelled in another way"),
    "touches-on-two-lines": ('if listed.endswith(","):', "if False:", "a list of touches that goes on below"),
    "touches-pattern": (r'r"[\s*]"', r'r"[\s]"', "a pattern in touches"),
    "touches-remark": (r'r"[\s*]"', r'r"[*]"', "a remark in touches"),
    "for-minh-missing": ("if len(for_minh) != 1:", "if False:", "a node that says nothing for Minh"),
    "for-minh-is-cut": (r"""(\S.*[.?!]["')”’]?)""", r"(\S.*)", "a sentence for Minh that goes on below"),
    "for-minh-in-quotes": (r"""[.?!]["')”’]?)""", r"[.?!])", "a good plan holds"),
    "silent-review": ('p.reason_to_review() if p.stage == "REVIEWED" else ""', '""', "the page says why it needs a review"),
    "touches-missing": ("if len(lines) != 1:", "if len(lines) > 1:", "does not say what it touches"),
    "touches-twice": ("if len(lines) != 1:", "if not lines:", "a second line of touches"),
    "touches-from-the-disk": ('touched.startswith(("/", "~", ".."))', "False", "a path from the root of the disk"),
    "closed-still-clashes": ("[s for s in nodes if s not in closed]", "list(nodes)", "what a closed task touched is free again"),
    "circle-allowed": ("    if circle:", "    if False:", "a circle"),
    "two-ends": ("if len(ends) > 1:", "if len(ends) > 9:", "a second end"),
    "end-of-any-kind": ('elif nodes[ends[0]].kind != "task":', "elif False:", "an end that is no task"),
    "double-arrow": ("            if through:", "            if False:", "an arrow that is there already"),
    "unmerged-run": ("len(unmerged) > 1:", "len(unmerged) > 9:", "a run on two unmerged tasks"),
    "unmerged-behind-a-gate": ("                todo += self.nodes[parent].after\n        return sorted(", "                pass\n        return sorted(", "unmerged behind a gate"),
    # the texts
    "silent-merge": ("if kind in BUILDS and len(after) > 1 and", "if False and", "a merge that does not say"),
    "double-parent": ("if len(set(after)) < len(after):", "if False:", "a parent that is named twice"),
    "empty-section": ("if not sections.get(title):", "if False:", "a node without a proof"),
    "double-section": ("if found.count(title) > 1]", "if False]", "a section that stands there twice"),
    "unread-file": ('texts["nodes/" + file] = ""', "pass", "a file that is no node"),
    "unread-line": ("    if stray:", "    if False:", "a line that nobody would read"),
    "one-fault-at-a-time": ("    if lost or not nodes:\n        return problems + lost", "    if problems or not nodes:\n        return problems\n    if lost:\n        return lost", "beside another fault"),
    # what it shows
    "closed-looks-current": ('print(f"{REFERENCE_ONLY}\\nClosed', 'print(f"Closed', "says that a closed task is only for reference"),
    "open-looks-closed": ('        if progress.stage == "DONE":\n            print(f"{REF', '        if True:\n            print(f"{REF', "an open task is not only for reference"),
    "reviewer-sees-rounds": ("sprint.started and not args.slug and not args.no_history", "sprint.started", "gives no stages, rounds"),
    "tossed-is-hidden": ('elif f["verdict"] == "toss" and', "elif False and", "gives what was turned down"),
    "silent-waits": ('        if progress.stage == "WAITS":\n            print(', "        if False:\n            print(", "what the rest waits for"),
    "goal-without-the-briefing": ("Its commands are sprint check-open {name}, and", "Its command is", "what to do on the way"),
    "draft-looks-started": ('state = f"not started', 'state = f"running', "the page says that nothing has begun"),
    "page-without-a-time": (", as of {show_minute(until)}", "", "the page says when it was drawn"),
    "noisy-pipe": ("signal.signal(signal.SIGPIPE, signal.SIG_DFL)", "pass", "a reader that leaves early"),
    "page-breaks": ('.replace("<", "\\\\u003c")', "", "does not break the page"),
    "ls-trips-over-a-file": ("if not os.path.isdir(sprint_dir(name)):\n            continue", "if False:\n            continue", "ls says how each one stands"),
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
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count() // 2) as pool:
        results = dict(zip(MUTANTS, pool.map(is_caught, MUTANTS)))
    for name, problem in results.items():
        print(f"  {'✗' if problem else '✓'} {name}{': ' + problem if problem else ''}")
    sys.exit(any(results.values()))
