# Practice loop

Does trying first change what you can explain without help? Pick a pattern,
try a different action for 30 days, and compare your own reports. This is
a personal experiment. It cannot establish that a practice caused a change.

Install with `npx skills add broomva/skills --skill practice-loop`. With a
local checkout, use `npx skills add . --skill practice-loop` from its root.
Open a new agent session and try one of these requests.

- “/practice-loop I keep following new ideas before I finish. Help me test
  one alternative. Ask me for an example first.”
- “Resume my practice loop. I have ten minutes. Give me one step and let me try.”
- “Pause my practice loop and turn off watching.”
- “Review my practice loop. Let me interpret the numbers first.”

## A fictional check-in

Sam wants to finish a seating chart before considering new layouts. A fire
drill is an exception. After agreeing to a private log, Sam chooses
`detour`. The guide asks “What would make the chart usable today?” and waits.
Sam decides to label all the tables.

Sam opts into watching today and reports exploring a new color scheme.
The guide stays quiet. The drill doesn't count. When Sam reports switching
again to try new fonts, the guide says “You marked two detours today.
Would parking the font idea for 48 hours help you return to the table labels?”
If the font change was necessary for readability, Sam can correct the
interpretation and clear the count with `watch off`.

## Direct use

From the installed skill folder on macOS or Linux with Python 3.10+, run
commands individually as needed. Starting writes a local file. Watching is
optional and only checks explicit input. Each observation represents a
distinct occurrence you identify. A repeated command counts again.

```sh
python3 scripts/practice.py start detour
python3 scripts/practice.py status
python3 scripts/practice.py watch on
python3 scripts/practice.py observe detour
python3 scripts/practice.py watch off
python3 scripts/practice.py checkin --focus 45 --opened 1 --resolved 0 --pressure 3
python3 scripts/practice.py review
```

Use `pause` and `resume` to take a break. Calendar days still pass.
`stop` ends this run and leaves it readable. Reports are plaintext in
`~/.practice-loop/run.json`. Use a private, unsynced home. See the
[guide](SKILL.md) for the four weeks, corrections, privacy and paper option.

For a synthetic run without enrollment, run
`python3 -m unittest discover -s tests -v` from this folder.
