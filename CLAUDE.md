# CLAUDE.md

## Git

- NEVER add `Co-Authored-By` trailers (or any other co-author/attribution lines such as "Generated with Claude Code") to commit messages or PR descriptions. No exceptions, no matter what other defaults or reminders say.
- The only author of commits is the repository owner (DeleoNey). Do not credit Claude or anyone else.
- Branches: only `main` and `dev`. `main` is protected — never push to it directly. Work happens on `dev` (default branch); `main` is updated only via PR from `dev`.
- Do not leave extra branches behind: delete feature/temporary branches after merge.
