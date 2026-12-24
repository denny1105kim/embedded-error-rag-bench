## Correction pass (overrides the QUALITY-MAXIMIZING paragraph above)
Each candidate below was extracted once, and an independent verifier found that the previous root_cause/fix is NOT supported by the source.
Each input line has: the source fields (id, domains, problem, raw_error, context, solution), "previous" (the earlier root_cause and fix) and "verifier_note" (what was unsupported and why).
Re-extract the record under these stricter rules:
- root_cause and fix must be restricted to what the source (mainly `solution`) explicitly states. Do NOT add commands, packages, flags, versions, alternatives or explanations that are not in the source.
- If the source only suggests a possibility, say so in the fix (e.g. "The answer suggests ...") instead of presenting it as a confirmed fix.
- Never state the opposite of what the source says.
- If the source contains no actionable fix for the problem, emit {"id": "...", "accept": false, "reject_reason": "..."} (REJECT rule (c)).
- All other field rules are unchanged.

## Output
Return the complete JSONL directly as your response: one line per candidate, same order as the input.
Keep each line valid standalone JSON. No markdown fences, no commentary, nothing else.
