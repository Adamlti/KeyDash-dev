# Project rules

- Run `python -m pytest -q` after every change. For failing tests, fix and rerun until green or five attempts total, then stop and report. Never rerun a passing suite without a change. Never weaken or delete a test to make it pass. If a test appears wrong, explain why and ask me.
- Never put real API keys in code, tests or logs. Mock network and keyring access in tests.
- My instructions take precedence over any skill. If a skill makes you pause or blocks work, name the skill and quote the instruction.
- Invoke skills only when I explicitly request them with $skill-name. Never auto-route.

## Checkpoint verification

- At every ⏸ checkpoint, spawn the read-only verifier defined in `.codex/agents/verifier.toml` with fresh context before reporting to Adam. Give it the checkpoint and diff boundaries, without the main agent's conclusions.
- Have the verifier run the gate on the final change. Its pytest run counts as the required run for that change. Do not duplicate a passing suite on unchanged files.
- Report the verifier's verdict, evidence and any decisions escalated to Adam with the verifier's recommendations. The main agent fixes failures and requests fresh verification after changes.
- Adam still approves every phase transition. The verifier reviews the raw output for Adam and has no authority to make reserved decisions.

## Standing report format for Adam

Use this format for every report Adam requests and every checkpoint or phase report. Write for a manager. Use exactly the seven headings below in this order, with no preamble or closing section. Select one status and its matching label for the first heading.

Keep the report to one screen. Lead with bad news. Explain consequences in plain language and include only numbers Adam can act on. Keep implementation details, file names, code and raw output out of the body. Cut detail before cutting caveats. Link longer evidence from the appendix so the full verifier record remains available.

### Report template

```markdown
## Status: 🟢 On track / 🟡 At risk / 🔴 Blocked
Give one line comparing the current position with the plan.

## What works
Use one bullet per proven user-visible capability. Require evidence such as a passing check, screenshot or demo. Never present unproven work as working.

## What doesn't work / not yet
Explicitly distinguish "Broken" (tried and failed), "Not built yet" (missing) and "Built but unproven" (evidence still needed). Put failures first.

## Risks
Rank by likelihood × impact, highest first. Include token and allowance use. Give each risk one line with its likelihood and impact, then → a mitigation or "no mitigation yet". Flag unknown usage instead of guessing.

## Decisions needed from me
Include only decisions reserved for Adam, such as scope, phase transitions, guard changes, dependencies, spending or trade-offs. Give a recommendation and the cost of waiting for each. If there are no decisions, write "none".

## Next
Name the next milestone, its observable completion criteria and a rough effort estimate.

## Evidence appendix
Include the gate summary, verifier verdict, commit hash and screenshot. Identify missing or older evidence explicitly. Put any raw output only here, at the end.
```
