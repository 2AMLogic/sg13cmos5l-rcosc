Two batch jobs, both ngspice 47. The free-bias job ran from commit `a512430`.
The resistor job that followed it was refused for lack of fleet capacity, so the
campaign was resumed at `869a6d9` (which added the resume path and moved the
resistor decks into the held-bias job). The resume checks that every free-bias
deck and the netlist are byte-identical to what that job simulated. One
held-bias submission was interrupted while launching and was cancelled; no
result here comes from it. `git_commit` in `results.json` is the resume commit.
