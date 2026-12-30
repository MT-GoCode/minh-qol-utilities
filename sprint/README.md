# sprint

Hold the plan of a big job as a graph, and refuse the steps that would break it.

For agents that run a project with many parts. The agent writes the plan, `sprint plan` checks it, and `sprint start`
locks the graph. From then on `sprint` keeps the history, and says no to what a prompt can only ask for:

- starting a node before everything it stands on is closed
- a review by the agent that just worked on the task
- closing a task while its last review still had to fix a high or a medium
- two nodes that can run side by side and touch the same file or machine
- a graph that changes after the start, or a description that changes without a reason

It knows the graph and nothing about the work. Judgement stays with the agent.

    sprint create first-model                               makes plan.md and nodes/ in ~/.sprint/first-model
    sprint plan first-model                                 lists everything that is wrong with the plan
    sprint print-plan first-model [slug]                    all of it, or what an agent needs for one node
    sprint start first-model                                locks the graph, prints a goal for irreproachable
    sprint check-open first-model                           what can start, what is in hand, what waits
    sprint start-subtask first-model store A                agent A builds
    sprint start-subtask-review first-model store B         agent B reviews
    sprint close-subtask-review first-model store \
        --H none --M "fix: a row was lost" --L "toss: a long name because it is exact"
    sprint close-subtask first-model store --proof "41 of 41 green on 3f2a9c1"
    sprint open-gate first-model in-time --proof "p99 142 ms, the line is 170 ms"
    sprint change first-model store --why "Minh wants the old games too"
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
| `run` | executes finished code, such as a training run | closed with what came out, no review |

The graph has one end, and it is a task. A gate or a run waits for one task at most, so that merged work is reviewed
before anything runs on it.

## Files

```
sprint           the tool, one Python file (3.9 or newer, nothing to install)
install.sh       copies it to ~/.local/bin
uninstall.sh     removes it, and keeps ~/.sprint
mutants.py       plants 29 bugs, one by one, and checks that the selftest catches each
```

`sprint --selftest` drives this copy through a whole sprint in a home folder of its own.

Every state is read from `~/.sprint/<name>/history.jsonl`, which only grows. The page needs the internet, to load
Mermaid.
