# Ledger: how the work on Modama's data search is done

The backlog for how the work is done, not for the work itself: proposals with their decisions,
and what did not fit in the kaizen skills, so that rough edges come up at the next debrief.
Started 2026-12-09.

## Skill friction

- 2026-12-09, `kaizen:requirements`: the skill has `[record]` items confirmed one by one; the
  principal confirmed a predecessor's whole requirements document in bulk ("they hold, and are
  questioned again when built"). Recorded as `[answered, in bulk]`, a marker the skill does
  not name. Also: the skill's default location `design/` clashes with this repository's
  `DESIGN.md` (the UI design system); used `docs/search/`.

## Deviations from the standing instructions

- 2026-12-09, edits not made with the Edit tool: renames with `sed` and test removal with an
  AST script while porting to modama-formats; the rewrite of the AI mode loop in
  `python/search/src/modama_search/agent.py` with an inline Python script; a new
  `mgmtinterface-ui/src/api/search.ts` written with a shell heredoc; test references
  switched with `sed`. Each change was reviewed by its tests and, for the AI mode loop, by an
  agent that did not write it. Lean: the Edit and Write tools from here on, also for larger
  rewrites.
- 2026-12-10, again: the test queries E15–E21 appended to
  `python/search/src/modama_search/queries.toml` with a shell heredoc, and their `own_words`
  added with an inline Python script. Checked by the tests that read them (the check of
  `own_words` caught one wrong value). The lean above did not hold when the change looked
  mechanical.
