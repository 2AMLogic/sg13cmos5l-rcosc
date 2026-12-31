# Work Plan

Backlog snapshot from current GitHub label state, maintained by the Guide role.

The body below is a snapshot of GitHub label state as of the last merged docs-maintenance PR — it may lag live labels until the next one merges. The `_Generated:` stamp at the top of the generated region dates the snapshot; `git log -1 -- WORK_PLAN.md` finds the merge that wrote it.

<!-- Maintained automatically by the Guide triage agent. Manual edits are fine but may be overwritten. -->

<!-- guide:plan-body:start -->
_Generated: 2026-12-31T15:45:51Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

_None._

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

_None._

## Important

`loom:important`; taken before unlabelled work.

- **#1**: Ratify the draft target specification through EE and market review *(held)*
- **#19**: Replace the ideal timing capacitor with the real metal capacitor and re-centre 16 MHz *(held)*

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

_None._

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

_None._

## In Progress

Issues currently being built (`loom:building`).

_None._

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

_None._

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides), and PRs marked `*(draft: not queued)*` are drafts the Champion queue skips.

_None._

## Proposed

Issues carrying `loom:curated`.

- **#1**: Ratify the draft target specification through EE and market review *(curated)* *(held)*
- **#19**: Replace the ideal timing capacitor with the real metal capacitor and re-centre 16 MHz *(curated)* *(held)*
- **#23**: Move the trim bank onto the undivided oscillator core *(curated)* *(held)*
- **#28**: Decide whether to drop the unused local-only raw-evidence mode from the sim harness *(curated)* *(held)*
- **#44**: Add a disable bench and record standby current (R10) and disabled output level (R13) *(curated)* *(held)*

## Proposed (Architect / Hermit)

- **#10**: Share the PDK commit and ngspice minimum between setup and preflight *(hermit)* *(held)*
- **#12**: Retire the unused extra_subckts hook from the oscillator runner *(hermit)* *(held)*
- **#28**: Decide whether to drop the unused local-only raw-evidence mode from the sim harness *(hermit)* *(held)*
- **#39**: Remove the orphaned passed_report check and test submit() resubmission directly *(hermit)*
- **#40**: Capture the density bench current before appending the RC load *(hermit)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 0 |
| Very important | 0 |
| Important | 2 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 0 |
| In Progress (`loom:building`) | 0 |
| Held, no other bucket | 0 |
| PRs awaiting review | 0 |
| Approved PRs awaiting merge | 0 |
| Curated | 5 |
| Architect / Hermit proposals | 5 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
