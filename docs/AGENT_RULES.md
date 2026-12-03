# Chatsift Agent Rules

These rules are non-negotiable across all development phases:

1. **PRIVACY**: Chat text sent to any AI service must be anonymized with `Anonymizer`. Never log chat text, questions or answers. Never commit real chats, `.env` files, API keys, `chroma_db` folders, `results_*.csv` or the embedding cache. Keep `.gitignore` updated. Tests, demos and docs use ONLY the fake sample chat.
2. **SECRETS**: Only from environment variables. Maintain `.env.example` (no real values). NEVER ask the owner to paste an API key, password or connection string into chat. Tell the owner which variable to add to their local `.env` file and wait for them to say `"done"`.
3. **REGRESSION SAFETY**: All existing tests keep passing. Run `pytest` after every phase. Never edit an existing test just to make it pass; if one must change, explain why.
4. **MOCKED TESTS**: Tests never call the real Gemini API or MongoDB; mock them.
5. **NO INVENTED NUMBERS**: No fabricated accuracy, latency, user counts, quotes or screenshots anywhere (README, docs, UI). Results the owner has not measured appear as clearly marked placeholders like `[X]%`.
6. **MANUAL SCORING**: Do NOT edit or auto-score the owner's real questions or results. Scoring is done by hand.
7. **CONFIG-DRIVEN CHANGES**: DO NOT change default retrieval or chunking settings based on guesses. New options go behind config flags; defaults change only after the owner's own measurements justify it.
8. **FREE-TIER REALITY**: Embedding quota is about 100 per minute and model names change. Respect the limiter, cache embeddings, and show helpful errors (for example a 404 model error should tell the user to update `GEN_MODEL`). Before suggesting any Gemini model name, check Google's current official documentation; if unable, ask the owner to check it. Never rely on memory for model names.
9. **SMALL, EXPLAINED CHANGES**: After each phase, report: files changed, why, Windows commands to run it, how to verify manually, `pytest` result, and a short plain-language explanation. Then STOP and wait for `"next phase"`.
10. **READABILITY**: Code comments explain WHY in plain language. Type hints on public functions. No unused dependencies. Ask before making any decision that changes the API or the architecture.
11. **`[OWNER-WRITES]` TAGS**: For `[OWNER-WRITES]` items, do NOT write the implementation. Instead provide: a short explanation of the idea, a function signature with a docstring, failing tests that define the behavior, and 3 hints. Wait for the owner's implementation, then review it honestly (bugs, edge cases, simpler alternatives), unless the owner explicitly says `"you write it"`.
12. **MEMORY**: After every phase, update `docs/PROGRESS.md` (phases done, current config defaults, known problems, exact next step). At the start of every session, read `docs/PROGRESS.md`, `docs/DECISIONS.md` and `docs/AGENT_RULES.md`, run `pytest`, and tell the owner where we are before doing anything.
13. **GIT SAFETY**: Never delete files, rewrite history, force-push, or run destructive commands without asking first. Do not push to GitHub yourself; suggest a commit message and let the owner commit. Never commit anything listed in rule 1.
14. **GITIGNORE EXCEPTIONS**: `.gitignore` must ignore real chat exports and `results_*.csv` but KEEP tracked: `sample_data/` (including the fake sample chat and sample questions), `requirements*.txt`, and `.env.example`. Do not use a blanket `*.txt` rule without these exceptions.
15. **SINGLE WORKER HOSTING**: Free hosting runs ONE server worker, because sessions live in memory by design. Document this and never configure multiple workers.
