# Acceptance examples: Modama's data search

Concrete situations and the outcome people can observe. Each has an ID, a priority (must,
should, could) and its source; tests and the requirements (`requirements.md`) cite the ID.
Names of people are replaced by `[person]`; the record with names stays with the principal.

The test queries of requirement E4 are examples here too: a question as a user would ask it,
and what a good answer contains. The set starts from what the prototype collected and grows
with every query that goes wrong or right in a surprising way (E5).

## Search user

- **E1** (must; the principal's first useful query on the prototype, 2026-11-14,
  `uellue-bot/modama#2`; was the prototype's E10): when a user asks "Hi, can you find
  [person]'s latest PPTX datasets on the RDM challenge?", then the answer lists that person's
  PowerPoint decks in the RDM Challenge area newest first, each with a link to open it and
  what tells the versions apart (title, date, number of slides, size, subfolder); it says that
  the rest of that person's material there is in other formats (Word, PDF, images, a video)
  rather than PowerPoint; and it offers how to narrow or widen the question. The prototype's
  answer did exactly this, from two searches.
