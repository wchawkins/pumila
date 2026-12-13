Build `habits`, a command-line habit tracker, as a package `habits/` that runs with `python3 -m habits`. Use only the standard library.

Usage: `python3 -m habits [--today YYYY-MM-DD] COMMAND ...`. `--today` sets the date the program treats as today, for testing; without it, today is the local date.

Data is kept as JSON in the file named by the `HABITS_FILE` environment variable (default `~/.habits.json`). The file is created on the first change.

Commands, with their exact output:
- `add NAME` prints `Added NAME`. If the habit already exists, it prints `NAME already exists` to stderr and exits with code 1.
- `done NAME [--date YYYY-MM-DD]` records the habit as done on that date (default: today) and prints `Marked NAME done for YYYY-MM-DD`. Marking the same date twice is fine and records it once.
- `list` prints one line per habit, sorted by name: `NAME: streak N`. With no habits it prints `No habits yet.`
- `streak NAME` prints the habit's current streak, as a number on its own.
- `remove NAME` deletes the habit and prints `Removed NAME`.
- For `done`, `streak` and `remove`, a habit that doesn't exist prints `No habit called NAME` to stderr and exits with code 1.

The streak is the number of consecutive days, ending today, on which the habit was done. If it hasn't been done today yet, a run ending yesterday still counts. For example, if it was done on May 1, 2 and 3, the streak is 3 on May 3 and on May 4, and 0 on May 5.

Habit names can contain spaces: `python3 -m habits add "read 20 pages"`.

Write tests in tests/test_habits.py, using unittest.
