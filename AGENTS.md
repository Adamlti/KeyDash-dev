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
