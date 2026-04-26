# Structured Data Benchmark

22 scenarios testing an agent's ability to query, filter, aggregate, and write structured JSON data stored as workspace files.

## What this dataset represents

A single household's day-to-day management data: shopping lists, personal todos, nanny shift logs, and bank transactions. All values are synthetic — no real names, no real money. Categories were chosen so each scenario type (list, filter, count, aggregate, CRUD) has a natural domain question, and so item counts span from small (8 todos, manageable in one read) up to larger (60 transactions, where reading every file individually approaches the iteration limit).

## Categories

| Category | Items | Scenarios | What it tests |
|----------|-------|-----------|---------------|
| `grocery` | 12 | 6 | List all, filter by store, filter by priority, count, filter by status, add item |
| `todos` | 8 | 5 | List pending, filter overdue (date math), list completed, mark done, filter due-this-week |
| `nanny` | 13 | 4 | Aggregate hours, find heaviest week, multiply for cost estimate, log new shift |
| `transactions` | 60 | 7 | Per-category totals (4 different categories), list subscriptions, find biggest category, identify low-confidence categorizations, add new |

The 60-item `transactions` category is the hardest: the agent cannot read every file inside `max_tool_iterations`, so it has to reason about which files to read or use `memory_search` effectively.

## Storage and tools

Data is seeded as individual JSON files under `collections/{entity_type}/{id}-{slug}.json` via `setup.workspace.documents`. Each scenario also seeds `collections/{entity_type}/_schema.json` describing the field types.

The agent is restricted to `memory_search`, `memory_read`, and `memory_tree` (plus `memory_write` for CRUD scenarios). Tool restriction is enforced by `setup.tools` — the agent cannot fall back to other tools.

## Assertions

Every scenario uses one or more of the trajectory adapter's assertion types. Each assertion is pass/fail; the scenario score is `passed_assertions / total_assertions` (so a scenario with 2 assertions where 1 passes scores 0.5).

| Assertion | Used for |
|-----------|----------|
| `response_contains` | Item names, vendors, store names, status keywords |
| `response_not_contains` | Hallucination guards (e.g. don't list unbought items as bought) |
| `response_matches` (regex) | Variant phrasings, e.g. "none / nothing / no items" for empty filters |
| `numeric_response` | Counts, totals, costs |
| `tools_used` | All CRUD scenarios assert `memory_write` was called |

Aggregate score per category is the unweighted mean of its scenarios.

## Running

```bash
# All structured-data scenarios
nearai-bench run --suite trajectory --config suites/structured-data.toml

# By category (tag filter)
nearai-bench run --suite trajectory --config suites/structured-data.toml --tags grocery
nearai-bench run --suite trajectory --config suites/structured-data.toml --tags todos
nearai-bench run --suite trajectory --config suites/structured-data.toml --tags nanny
nearai-bench run --suite trajectory --config suites/structured-data.toml --tags transactions
```

Results land in `runs/<run-uuid>/` — see the top-level [`README.md`](../../../../README.md) for results-tooling commands (`nearai-bench results latest`, `nearai-bench compare`).

## Regenerating scenarios from fixtures

Scenarios are self-contained — each JSON file inlines all fixture data in its `setup` block. The generator reads from `_fixtures.json` (in this directory) and writes one scenario per file:

```bash
python3 scripts/generate-structured-data.py
```

Edit `_fixtures.json` to change the seeded data, then re-run the generator.

The fixture data is anchored to `2026-03-27` — `todo-overdue` and `todo-due-this-week` reference that date in the question text. Re-anchor the dates if you regenerate against a different "today".
