# Sessions

A session is several related requests sent one after another to the same agent, as a person would send them over a morning's work. Each request is checked on its own, so a session scores request by request, not just pass or fail. These are Tracks B and E of the real-work suite. They are kept apart from the ladder (`evals/tasks`), and a plain `pumila eval` doesn't run them.

```bash
pumila eval -m qwen3.5:9b --tasks evals/sessions --trials 3
pumila eval -m qwen3.5:9b --tasks evals/sessions --num-ctx 32768 --out evals/results/sessions-32k
```

| Session | Project | Requests | Recall requests |
|---|---|---|---|
| `ledger-morning` | `evals/projects/ledger` | 8: an `edit` command, tags, tags in `edit`, a bank file that won't import, tags in the web API, tags in the CSV files, no future dates in `edit`, tags on the web page | 3, 7, 8 |
| `pagekit-afternoon` | `evals/projects/pagekit` (about 1,800 lines, three times ledger) | 8: drafts, a `tags` command, `status: draft`, a post missing from its tag page, a feed per tag, related posts, a limit for the tag feeds, `check --drafts` | 3, 7, 8 |

Both projects were written for the eval suite, so no session copies code from a real project. Sessions built from real projects' merged history may come later.

**Recall requests** only make sense with the earlier conversation: "the command you added first", "the same way `list` shows them". They test whether the model keeps track of earlier work as the conversation grows, gets trimmed or is summarised.

## Format

A session is a task folder (see `evals/README.md`) with a `turns/` folder:

```
evals/sessions/<id>/
  task.md              request 1
  meta.toml            as for a task; timeout and max_steps apply to each request;
                       [session] recall = [3, 7] marks the recall requests
  check.sh             the final check, on the last state
  repo/                optional files over the base project
  solution/            the final reference state (all requests' changes)
  turns/1/             check.sh and solution/ for request 1
  turns/<n>/           task.md (request n), check.sh, solution/, hidden/
```

- **Order:** the runner sends request n once request n−1 has ended, however it ended: a timeout or step limit doesn't end the session.
- **Checks:** request n's `check.sh` runs on a copy of the working folder, so its hidden tests never reach the agent. It gets `TURN_DIR`, and `ANSWER_FILE` holds only that request's text. `turn_tests` in `lib.sh` runs `$TURN_DIR/hidden/test_*.py`.
- **Own tests:** a check that runs `repo_tests` stops there when the project's tests fail, so a bug left by an earlier request would fail every later check without testing what that request built. When a check fails, the runner runs it again with `repo_tests` skipped (`EVALS_SKIP_REPO_TESTS`) and records the result as `own_tests_passed`. A request still passes only if its whole check passes.
- **Earlier work stays the agent's:** session checks restore only the files a test needs, such as `tests/helpers.py`, never the whole `tests/` folder. Otherwise they would remove tests the agent was asked to write.
- **Fairness:** `tests/test_eval_sessions.py` applies the requests' reference solutions in order. Request n's check must fail before its solution and pass after it. The final check must fail on the untouched project and pass with `solution/`, which must match where the requests' solutions lead.

`results.jsonl` keeps one line per session, with a `turns` list holding one entry per request: passed, whether its own tests passed, how it ended, steps, seconds, prompt time, the largest prompt, trims, summaries, step-downs and `num_ctx` after it. A step-down halves the context for the rest of the session. The report adds a **Sessions** section.
