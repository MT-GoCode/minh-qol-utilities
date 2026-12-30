# sprint

Hold the plan of a big job as a graph, and refuse the steps that would break it.

For agents that run a project with many parts. The agent writes the plan, `sprint plan` checks it, and `sprint start`
locks the graph. From then on `sprint` keeps the history, and says no to what a prompt can only ask for:

- starting a node before everything it stands on is closed
- a review by an agent that worked on the task since its last review
- closing a task while its last review still had to fix a high or a medium, or while no reviewer has read its text as it is
  now. Only Minh's own words skip that, and they are kept
- two nodes that can run side by side and touch the same file or machine. It compares only the words behind `Touches:`, so
  each thing is one word, and paths go from the root of the repo. With several repos they begin with the name of the repo.
  `tests/test_live.py:training` is one part of a file
- a node without its line `For Minh:`, one sentence that says what it gives him. The page shows it
- a graph that changes after the start, or a description that changes without a reason

Before the start the files are the plan. After it the history is, and the files are only drafts: an edit counts once
`sprint change` has recorded it. Until then every command says that it does not count, and its node cannot go on. It can
still be read and stopped. The file of a closed node means nothing any more.

It knows the graph and nothing about the work. Judgement stays with the agent.

    sprint create first-model                               makes plan.md and nodes/ in ~/.sprint/first-model
    sprint plan first-model                                 lists everything that is wrong with the plan
    sprint print-plan first-model                           all of it, with its progress
    sprint print-plan first-model store                     what an agent needs for one node
    sprint print-plan first-model --no-history              all nodes without the rounds, for a reviewer of the whole
    sprint start first-model                                locks the graph, prints a goal for irreproachable
    sprint check-open first-model                           what can start, what nobody holds, what is in hand
    sprint start-subtask first-model store A                agent A builds
    sprint start-subtask-review first-model store B         agent B reviews
    sprint stop-subtask first-model store --why "the format moves"          nobody holds it now, whatever went on
    sprint close-subtask-review first-model store \
        --H none --M "fix: a row was lost" --L "toss: a long name because it is exact"
    sprint close-subtask first-model store --proof "41 of 41 green on 3f2a9c1"
    sprint close-subtask first-model store --proof "41 of 41 green on 3f2a9c1" --minh-said "skip the last review"
    sprint open-gate first-model in-time --proof "p99 142 ms, the line is 170 ms"
    sprint change first-model store viewer --why "Minh wants the old games too"
    sprint change first-model plan --why "ten games are enough"
    sprint visualize first-model                            draws the graph as a page that can be clicked
    sprint close first-model
    sprint give-up first-model --why "the gate cannot open"
    sprint ls

## The nodes

| kind | what it is | how it ends |
| :- | :- | :- |
| `task` | builds something | reviewed in rounds, then closed with a proof |
| `loop` | a task that repeats inside itself, such as autoresearch | like a task |
| `gate` | a question whose answer may be no | `open-gate`, or `give-up` |
| `run` | executes finished code, such as a training run | closed with what came out. Reviewed only if code had to change for it |

The graph has one end, and it is a task. When the work of several tasks reaches a gate or a run, one task has to merge it
first, so that the merge is reviewed before anything runs on it.

When a gate or a run shows a bug in closed code, the fix is reviewed there, in rounds like those of a task. Until a round
fixes no high or medium, the node can neither go again nor close. After that it starts again, and closes on the new run.

Whoever was stopped in a build may not review it, and a review that was stopped is still due.

## Files

```
sprint           the tool, one Python file (3.9 or newer, nothing to install)
install.sh       copies it to ~/.local/bin
uninstall.sh     removes it, and keeps ~/.sprint
mutants.py       plants bugs, one by one, and checks that the selftest catches each
```

`sprint --selftest` drives this copy through a whole sprint in a home folder of its own. It checks the data that the page
gets, but not how the page looks: after a change to the page, open it.

Every state is read from `~/.sprint/<name>/history.jsonl`, which only grows. The page is a
snapshot, says when it was drawn, and needs the internet to load Mermaid.
