# Working rules for Claude

## Effort levels for delegated work
The owner asked for effort to follow the kind of work. When starting helper
agents, sessions or scheduled tasks, use:
- **high**: matching and algorithm changes (EPG channel matching, VOD/TMDB
  identity, classification, anything that decides what data users see)
- **medium**: CI watching, merging, reports and scorecards
- **low**: simple status checks (is a run finished, did a PR merge)

## Merging
The owner approved merging Claude's own pull requests once CI passes and the
PR is mergeable. Never merge with failing checks, and never push to `main`
directly.
