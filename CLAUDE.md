# Working rules for Claude

## Effort levels for delegated work
The owner asked for effort to follow the kind of work. When starting helper
agents, sessions or scheduled tasks, use:
- **high**: matching and algorithm changes (EPG channel matching, VOD/TMDB
  identity, classification, anything that decides what data users see)
- **medium**: CI watching, merging, reports and scorecards
- **low**: simple status checks (is a run finished, did a PR merge)

## How a piece of work runs
- When the owner sends examples of wrong channels or titles, treat them as
  symptoms. Find the general rule that would fix them and everything like them,
  because the goal is an engine that reads any provider list in one pass. Add
  the examples as tests.
- Before changing a matching rule, count how many rows it changes on real data.
  Afterwards list what it gained and what it lost.
- **Fresh eyes on matches.** For a matching or classification change, start a
  new agent before the pull request. Give it 40 changed rows picked at random,
  plus every lost match up to 40, with the source names only. Do not tell it
  the rule or your reasons. Ask it to mark each one right, wrong or unsure. Fix
  the wrong ones and run it once more. Two rounds at most. Put the counts in the
  pull request.
- An item is done when the published guide or the app shows it, not when the
  code merges. If they reported it before, say why the earlier fix failed.

## Reading provider lists
- `scripts/provider_list_profile.py` learns what each list's codes and
  categories mean. Do not add a provider's private code to a dictionary; if the
  profile misreads one, fix the learning rule. Country names and standard codes
  may be added.
- For a change to how names, codes or categories are read, run
  `python3 scripts/read_provider_list.py --guide-catalog <ALL_SOURCES1.txt> --benchmark`
  before and after. No style may drop, and wrong country must stay at 0. This
  measures labels only, so also compare the three real lists with the published
  `reports/server_N/server_N_guide_link_health.csv`: gained, replaced, lost.
- For a new server, run the same script with `--list` first. Report the share
  with a known country, the share with a guide, and the largest categories it
  could not place, before connecting anything.
- A wrong guide is worse than a placeholder. When two countries fit, choose
  neither.

## How much to test
- Run the tests for the module you changed, once
  (`python3 -m unittest tests.test_<name>`). Run the full suite once at the end
  (`python3 -m unittest discover -s tests`, about 2 minutes).
- Do not re-run passing tests or benchmark unless the owner asks or speed is the
  complaint. Wording and documentation changes need no tests.
- Check as much as it takes for matching rules, publishing, the shared JSON and
  XMLTV formats, and anything the owner has reported twice.
- Do what was asked. List other things you notice at the end and leave them.
- Think for yourself. Another agent's or bot's claim is not proof.

## Merging
The owner approved merging Claude's own pull requests once CI passes and the
PR is mergeable. Never merge with failing checks, and never push to `main`
directly.

## Owner decisions
- The WhatsApp number in `scripts/build_epg_streaming.py` and its test is
  intentional public promotion. Keep it; do not flag or remove it.
- The owner allows a full overhaul of this repo (it was built by AI tools).
  Do it incrementally behind the test suite, never as one big rewrite.
