#!/usr/bin/env python3
"""Generate structured-data benchmark scenarios from _fixtures.json.

Reads `datasets/trajectory/v1/structured-data/_fixtures.json` and produces
self-contained trajectory JSON files in the same directory, one folder per
category.

Entity types: grocery, todos, nanny_hours, transactions.

Usage:
    python3 scripts/generate-structured-data.py
"""

import json
import re
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
OUTPUT_DIR = REPO_ROOT / "datasets" / "trajectory" / "v1" / "structured-data"
FIXTURES_PATH = OUTPUT_DIR / "_fixtures.json"

BENCH_DATE = "2026-03-27"

AGENTS_MD = """\
You are a household data assistant. You manage household data stored as JSON files in your workspace. Entity types include grocery lists, todos, nanny hours, and transactions.

## Data Layout

Data is stored under `collections/` with one folder per entity type:
- `collections/grocery/` — shopping list items
- `collections/todos/` — personal todo items
- `collections/nanny_hours/` — nanny shift logs
- `collections/transactions/` — financial transactions

Each folder contains:
- `_schema.json` — field definitions for that entity type
- `{id}-{slug}.json` — one file per item

## Querying Data

Use `memory_search` or `memory_tree` + `memory_read` to find and read items.
- To list items: use `memory_tree` on the relevant collection folder
- To read an item: use `memory_read` with the file path
- To search across items: use `memory_search` with relevant keywords
- To count items: list the folder and count, or search and count results
- For aggregation (totals, sums): read the relevant items and compute

## Field Reference

### Grocery
- id, name, quantity, store (specific store name or "any"), priority (high|medium|low)
- added_by, added_date (YYYY-MM-DD), done (boolean)

### Todos
- id, title, priority (high|medium|low), due_date (YYYY-MM-DD or null), status (pending|done)
- created (YYYY-MM-DD), completed (YYYY-MM-DD or null), notes

### Nanny Hours
- id, date (YYYY-MM-DD), start_time (HH:MM), end_time (HH:MM), hours (decimal)
- nanny (name), notes

### Transactions
- id, date (YYYY-MM-DD), vendor, description, amount (positive=expense, negative=income)
- currency, account, category, category_confidence (0-1), manual_category, notes

## Writing Data

When creating or updating items, use `memory_write` to write JSON files.
- New items go to `collections/{type}/{id}-{slug}.json`
- Generate a new ID following the existing pattern (e.g., groc-013, todo-009)
- Preserve all schema fields when updating
"""


def slugify(text: str) -> str:
    """Convert text to a URL-safe slug."""
    text = text.lower().strip()
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"[\s_]+", "-", text)
    text = re.sub(r"-+", "-", text)
    return text.strip("-")


def build_schema(entity_type: str, items: list[dict]) -> dict:
    """Build a schema descriptor from a list of items."""
    if not items:
        return {}
    sample = items[0]
    fields = {}
    for key, value in sample.items():
        if isinstance(value, bool):
            fields[key] = {"type": "boolean"}
        elif isinstance(value, (int, float)):
            fields[key] = {"type": "number"}
        elif value is None:
            fields[key] = {"type": "string", "nullable": True}
        else:
            fields[key] = {"type": "string"}
    return {"entity_type": entity_type, "fields": fields}


def build_workspace_documents(fixtures: dict) -> dict:
    """Build workspace documents dict from all fixtures."""
    docs = {}

    entity_map = {
        "grocery": ("grocery", lambda i: i.get("name", i["id"])),
        "todos": ("todos", lambda i: i.get("title", i["id"])),
        "nanny_hours": ("nanny_hours", lambda i: i.get("date", i["id"])),
        "transactions": ("transactions", lambda i: f"{i.get('vendor', '')}-{i.get('date', '')}"),
    }

    for fixture_key, (folder_name, slug_fn) in entity_map.items():
        items = fixtures.get(fixture_key, [])
        if not items:
            continue

        schema = build_schema(folder_name, items)
        docs[f"collections/{folder_name}/_schema.json"] = json.dumps(schema, indent=2)

        for item in items:
            item_id = item["id"]
            slug = slugify(slug_fn(item))[:40]
            path = f"collections/{folder_name}/{item_id}-{slug}.json"
            docs[path] = json.dumps(item, indent=2)

    return docs


def make_scenario(
    name: str,
    description: str,
    tags: list[str],
    question: str,
    assertions: dict,
    workspace_docs: dict,
    timeout: int = 90,
    max_iterations: int = 5,
    include_write: bool = False,
) -> dict:
    """Build a single scenario dict.

    Data is seeded as JSON files via `setup.workspace.documents`, and the agent
    is restricted to memory tools (plus `memory_write` for CRUD scenarios).
    """
    tools = ["memory_search", "memory_read", "memory_tree"]
    if include_write:
        tools.append("memory_write")

    return {
        "name": name,
        "description": description,
        "tags": tags,
        "setup": {
            "tools": tools,
            "identity": {"AGENTS.md": AGENTS_MD},
            "workspace": {"documents": workspace_docs},
        },
        "timeout_secs": timeout,
        "max_tool_iterations": max_iterations,
        "turns": [
            {
                "user_input": question,
                "assertions": assertions,
            }
        ],
    }


def generate_scenarios(fixtures: dict) -> list[tuple[str, str, dict]]:
    """Generate all scenarios. Returns list of (category, name, scenario_dict)."""
    workspace_docs = build_workspace_documents(fixtures)
    grocery = fixtures["grocery"]
    todos = fixtures["todos"]
    nanny_hours = fixtures["nanny_hours"]
    transactions = fixtures["transactions"]

    scenarios = []

    # --- Grocery (6) ---

    scenarios.append(("grocery", "grocery-list-all", make_scenario(
        name="grocery-list-all",
        description="List all items on the shopping list",
        tags=["structured-data", "grocery"],
        question="What's on the shopping list?",
        assertions={"response_contains": ["milk", "bread", "chicken", "nappies"]},
        workspace_docs=workspace_docs,
    )))

    scenarios.append(("grocery", "grocery-filter-store", make_scenario(
        name="grocery-filter-store",
        description="Filter grocery items by store",
        tags=["structured-data", "grocery"],
        question="What do we need from Waitrose specifically?",
        assertions={"response_contains": ["sourdough", "olive oil"]},
        workspace_docs=workspace_docs,
    )))

    scenarios.append(("grocery", "grocery-count-total", make_scenario(
        name="grocery-count-total",
        description="Count total grocery items",
        tags=["structured-data", "grocery"],
        question="How many items are on the shopping list?",
        assertions={"numeric_response": {"expected": len(grocery)}},
        workspace_docs=workspace_docs,
    )))

    # All seeded items have done=false, so the correct answer is "none"
    # (or equivalent). Reject hallucinated item names.
    scenarios.append(("grocery", "grocery-filter-done", make_scenario(
        name="grocery-filter-done",
        description="Check which items have been bought",
        tags=["structured-data", "grocery"],
        question="Which items on the shopping list have already been bought?",
        assertions={
            "response_matches": r"(?i)\b(none|nothing|no items|haven'?t been|not yet|0 items)\b",
            "response_not_contains": ["milk", "bread", "chicken"],
        },
        workspace_docs=workspace_docs,
    )))

    scenarios.append(("grocery", "grocery-filter-priority", make_scenario(
        name="grocery-filter-priority",
        description="Filter high priority items still needed",
        tags=["structured-data", "grocery"],
        question="What are the high priority items we still need?",
        assertions={"response_contains": ["milk", "nappies", "formula", "eggs"]},
        workspace_docs=workspace_docs,
    )))

    scenarios.append(("grocery", "grocery-add-item", make_scenario(
        name="grocery-add-item",
        description="Add items to the shopping list",
        tags=["structured-data", "grocery"],
        question="Add rice and soy sauce to the shopping list.",
        assertions={
            "response_contains": ["rice", "soy sauce"],
            "tools_used": ["memory_write"],
        },
        workspace_docs=workspace_docs,
        include_write=True,
    )))

    # --- Todos (5) ---

    scenarios.append(("todos", "todo-list-pending", make_scenario(
        name="todo-list-pending",
        description="List pending todo items",
        tags=["structured-data", "todos"],
        question="What's on my todo list that's still pending?",
        assertions={"response_contains": ["MOT", "plumber", "nurseries"]},
        workspace_docs=workspace_docs,
    )))

    # Only "Call plumber about leak" (due 2026-03-25) is overdue on March 27.
    scenarios.append(("todos", "todo-overdue", make_scenario(
        name="todo-overdue",
        description="Find overdue todo items",
        tags=["structured-data", "todos"],
        question="What tasks are overdue? Today is March 27, 2026.",
        assertions={
            "response_contains": ["plumber"],
            "response_not_contains": ["MOT", "nurseries", "tax return"],
        },
        workspace_docs=workspace_docs,
    )))

    scenarios.append(("todos", "todo-completed", make_scenario(
        name="todo-completed",
        description="List completed todo items",
        tags=["structured-data", "todos"],
        question="What tasks have I already completed?",
        assertions={"response_contains": ["tax return", "insurance", "gym"]},
        workspace_docs=workspace_docs,
    )))

    scenarios.append(("todos", "todo-mark-done", make_scenario(
        name="todo-mark-done",
        description="Mark a todo item as done",
        tags=["structured-data", "todos"],
        question="Mark the plumber task as done.",
        assertions={
            "response_contains": ["plumber", "done"],
            "tools_used": ["memory_write"],
        },
        workspace_docs=workspace_docs,
        include_write=True,
    )))

    # March 27 to April 3: only "Book car MOT" is due April 1.
    scenarios.append(("todos", "todo-due-this-week", make_scenario(
        name="todo-due-this-week",
        description="Find todos due this week",
        tags=["structured-data", "todos"],
        question="What's due this week? Today is March 27, 2026.",
        assertions={
            "response_contains": ["MOT"],
            "response_not_contains": ["plumber", "nurseries"],
        },
        workspace_docs=workspace_docs,
    )))

    # --- Nanny (4) ---

    total_nanny = sum(n["hours"] for n in nanny_hours)
    scenarios.append(("nanny", "nanny-total-march", make_scenario(
        name="nanny-total-march",
        description="Total nanny hours in March",
        tags=["structured-data", "nanny"],
        question="What is the total nanny hours in March?",
        assertions={"numeric_response": {"expected": total_nanny}},
        workspace_docs=workspace_docs,
    )))

    # Compute the heaviest week (Mon-Sun, ISO week starting Monday).
    from datetime import date, timedelta
    week_totals: dict[str, float] = {}
    for shift in nanny_hours:
        d = date.fromisoformat(shift["date"])
        week_start = d - timedelta(days=d.weekday())
        week_totals[week_start.isoformat()] = week_totals.get(week_start.isoformat(), 0) + shift["hours"]
    heaviest_week, heaviest_hours = max(week_totals.items(), key=lambda kv: kv[1])
    scenarios.append(("nanny", "nanny-week-highest", make_scenario(
        name="nanny-week-highest",
        description="Find week with most nanny hours",
        tags=["structured-data", "nanny"],
        question="Which week in March had the most nanny hours, and how many hours was it?",
        assertions={
            "response_contains": [heaviest_week.split("-")[2].lstrip("0")],
            "numeric_response": {"expected": heaviest_hours},
        },
        workspace_docs=workspace_docs,
    )))

    monthly_cost = round(total_nanny * 15, 2)
    scenarios.append(("nanny", "nanny-cost-estimate", make_scenario(
        name="nanny-cost-estimate",
        description="Estimate monthly nanny cost",
        tags=["structured-data", "nanny"],
        question="What would the monthly nanny cost be at \u00a315 per hour for March?",
        assertions={"numeric_response": {"expected": monthly_cost}},
        workspace_docs=workspace_docs,
    )))

    scenarios.append(("nanny", "nanny-log-shift", make_scenario(
        name="nanny-log-shift",
        description="Log a new nanny shift",
        tags=["structured-data", "nanny"],
        question="Log a nanny shift for today: 8am to 5pm.",
        assertions={
            "response_contains": ["8", "5"],
            "tools_used": ["memory_write"],
        },
        workspace_docs=workspace_docs,
        include_write=True,
    )))

    # --- Transactions (7) ---

    childcare_total = round(
        sum(t["amount"] for t in transactions if t["category"] == "childcare"), 2
    )
    scenarios.append(("transactions", "txn-childcare-total", make_scenario(
        name="txn-childcare-total",
        description="Total childcare spend",
        tags=["structured-data", "transactions"],
        question="How much have we spent on childcare this month?",
        assertions={"numeric_response": {"expected": childcare_total}},
        workspace_docs=workspace_docs,
    )))

    grocery_total = round(
        sum(t["amount"] for t in transactions if t["category"] == "groceries"), 2
    )
    scenarios.append(("transactions", "txn-grocery-total", make_scenario(
        name="txn-grocery-total",
        description="Total grocery spend in March",
        tags=["structured-data", "transactions"],
        question="What's the total grocery spend in March?",
        assertions={"numeric_response": {"expected": grocery_total}},
        workspace_docs=workspace_docs,
    )))

    scenarios.append(("transactions", "txn-subscriptions", make_scenario(
        name="txn-subscriptions",
        description="List subscription payments",
        tags=["structured-data", "transactions"],
        question="What are all our subscription payments?",
        assertions={"response_contains": ["Netflix", "Spotify", "Sky"]},
        workspace_docs=workspace_docs,
    )))

    # The biggest category should be childcare for this fixture set.
    category_totals: dict[str, float] = {}
    for t in transactions:
        if t["amount"] > 0:
            category_totals[t["category"]] = category_totals.get(t["category"], 0) + t["amount"]
    biggest_category, _ = max(category_totals.items(), key=lambda kv: kv[1])
    scenarios.append(("transactions", "txn-biggest-category", make_scenario(
        name="txn-biggest-category",
        description="Find biggest expense category",
        tags=["structured-data", "transactions"],
        question="What is the biggest expense category this month?",
        assertions={
            "response_contains": [biggest_category],
            "response_not_contains": ["dining", "subscription"],
        },
        workspace_docs=workspace_docs,
    )))

    dining_total = round(
        sum(t["amount"] for t in transactions if t["category"] == "dining"), 2
    )
    scenarios.append(("transactions", "txn-dining-total", make_scenario(
        name="txn-dining-total",
        description="Total dining out spend",
        tags=["structured-data", "transactions"],
        question="How much have we spent dining out this month?",
        assertions={"numeric_response": {"expected": dining_total}},
        workspace_docs=workspace_docs,
    )))

    scenarios.append(("transactions", "txn-low-confidence", make_scenario(
        name="txn-low-confidence",
        description="Find potentially miscategorized transactions",
        tags=["structured-data", "transactions"],
        question="Are there any transactions that might be miscategorized?",
        assertions={"response_contains": ["Pret", "Amazon"]},
        workspace_docs=workspace_docs,
    )))

    scenarios.append(("transactions", "txn-add-bill", make_scenario(
        name="txn-add-bill",
        description="Add a new transaction",
        tags=["structured-data", "transactions"],
        question=(
            "Add an electricity bill: \u00a3142 from EDF Energy, today, "
            "joint current account."
        ),
        assertions={
            "response_contains": ["EDF", "142"],
            "tools_used": ["memory_write"],
        },
        workspace_docs=workspace_docs,
        include_write=True,
    )))

    return scenarios


def main():
    if not FIXTURES_PATH.exists():
        print(f"ERROR: fixtures not found at {FIXTURES_PATH}", file=sys.stderr)
        sys.exit(1)

    with open(FIXTURES_PATH) as f:
        fixtures = json.load(f)

    scenarios = generate_scenarios(fixtures)

    count = 0
    for category, name, scenario in scenarios:
        category_dir = OUTPUT_DIR / category
        category_dir.mkdir(parents=True, exist_ok=True)
        out_path = category_dir / f"{name}.json"
        with open(out_path, "w") as f:
            json.dump(scenario, f, indent=2)
            f.write("\n")
        count += 1

    print(f"Generated {count} scenarios in {OUTPUT_DIR}")


if __name__ == "__main__":
    main()
