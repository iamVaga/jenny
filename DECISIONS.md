# Decisions

- Use a standard-library local server and SQLite for the first runnable workflow so Python alone can run the demo.
- Recompute all five checks after each import. Preserve test version and calculation options in persisted snapshots.
- Keep manual uploads and deterministic calculations independent of external credentials.
