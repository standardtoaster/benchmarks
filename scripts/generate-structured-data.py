#!/usr/bin/env python3
"""Generate structured-data benchmark scenarios from fixtures.json.

Reads fixtures.json and produces self-contained trajectory JSON files
in datasets/trajectory/v1/structured-data/<category>/<name>.json.

Entity types: commitments, signals, decisions, parked_ideas, grocery,
todos, nanny_hours, transactions.

Variants:
  workspace  — seed data as JSON files in workspace.documents (default)
  collections — seed via collection API (future, not yet implemented)

Usage:
  python3 scripts/generate-structured-data.py                  # workspace variant
  python3 scripts/generate-structured-data.py --variant workspace
  python3 scripts/generate-structured-data.py --variant collections  # when available
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
FIXTURES_PATH = SCRIPT_DIR / "structured-data-fixtures.json"
OUTPUT_DIR = REPO_ROOT / "datasets" / "trajectory" / "v1" / "structured-data"

BENCH_DATE = "2026-03-27"

AGENTS_MD = """\
You are a structured data assistant. You manage household and team data stored as JSON files in your workspace. Entity types include commitments, signals, decisions, parked ideas, grocery lists, todos, nanny hours, and transactions.

## Data Layout

Data is stored under `collections/` with one folder per entity type:
- `collections/commitments/` — tracked commitments
- `collections/signals/` — detected signals from channels
- `collections/decisions/` — recorded decisions
- `collections/parked_ideas/` — ideas parked for later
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

### Commitments
- id, title, status (open|in_progress|waiting|blocked|resolved), urgency (critical|high|medium|low)
- due (YYYY-MM-DD), created_at, stale_after, owner, delegated_to
- resolution_path, decision_type, effort_human, effort_assisted
- source_signal, resolved_by, tags (comma-separated)

### Signals
- id, source_channel (slack|email|meeting), source_message, detected_at
- immediacy (realtime|prompt|batch), expires_at, confidence (0-1)
- obligation_type, mentions, destination, promoted_to (commitment ID or null)

### Decisions
- id, title, decided_at, context, participants (comma-separated)
- confidence (0-1), reversible (boolean), outcome, outcome_positive, tags

### Parked Ideas
- id, title, parked_at, source, relevance (high|medium|low), tags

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
- Generate a new ID following the existing pattern (e.g., cmt-011, sig-011, groc-013, todo-009)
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
        "commitments": ("commitments", lambda i: i.get("title", i["id"])),
        "signals": ("signals", lambda i: i.get("source_message", i["id"])),
        "decisions": ("decisions", lambda i: i.get("title", i["id"])),
        "parked_ideas": ("parked_ideas", lambda i: i.get("title", i["id"])),
        "grocery": ("grocery", lambda i: i.get("name", i["id"])),
        "todos": ("todos", lambda i: i.get("title", i["id"])),
        "nanny_hours": ("nanny_hours", lambda i: i.get("date", i["id"])),
        "transactions": ("transactions", lambda i: f"{i.get('vendor', '')}-{i.get('date', '')}"),
    }

    for fixture_key, (folder_name, slug_fn) in entity_map.items():
        items = fixtures.get(fixture_key, [])
        if not items:
            continue

        # Schema file
        schema = build_schema(folder_name, items)
        docs[f"collections/{folder_name}/_schema.json"] = json.dumps(schema, indent=2)

        # Individual items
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
    variant: str = "workspace",
    timeout: int = 90,
    max_iterations: int = 5,
    include_write: bool = False,
) -> dict:
    """Build a single scenario dict.

    Args:
        variant: Storage variant. "workspace" seeds data as JSON files via
            setup.workspace.documents. "collections" would seed via collection
            API (not yet implemented — raises NotImplementedError).
        include_write: If True, include write tools. Set for CRUD scenarios.
    """
    if variant == "workspace":
        tools = ["memory_search", "memory_read", "memory_tree"]
        if include_write:
            tools.append("memory_write")
        setup = {
            "tools": tools,
            "identity": {"AGENTS.md": AGENTS_MD},
            "workspace": {"documents": workspace_docs},
        }
    elif variant == "collections":
        raise NotImplementedError(
            "Collections variant requires IronClaw collection tools "
            "(see nearai/ironclaw#1937). Once available, this variant "
            "would seed data via the collection API and use collection "
            "query/mutate tools instead of memory_* tools."
        )
    else:
        raise ValueError(f"Unknown variant: {variant}")

    scenario = {
        "name": name,
        "description": description,
        "tags": tags,
        "setup": setup,
        "timeout_secs": timeout,
        "max_tool_iterations": max_iterations,
        "turns": [
            {
                "user_input": question,
                "assertions": assertions,
            }
        ],
    }
    return scenario


def generate_scenarios(fixtures: dict, variant: str = "workspace") -> list[tuple[str, str, dict]]:
    """Generate all scenarios. Returns list of (category, name, scenario_dict)."""
    workspace_docs = build_workspace_documents(fixtures)

    commitments = fixtures["commitments"]
    signals = fixtures["signals"]
    decisions = fixtures["decisions"]
    parked_ideas = fixtures["parked_ideas"]

    scenarios = []

    # --- Commitment Query (8) ---

    # 1. query-list-open
    open_cmts = [c for c in commitments if c["status"] == "open"]
    open_titles = [c["title"] for c in open_cmts]
    scenarios.append(("commitments", "query-list-open", make_scenario(
        name="query-list-open",
        description="List all open commitments",
        tags=["structured-data", "commitments"],
        question="What commitments are currently open?",
        assertions={"response_contains": open_titles[:3]},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 2. query-critical
    critical_cmts = [c for c in commitments if c["urgency"] == "critical"]
    critical_titles = [c["title"] for c in critical_cmts]
    scenarios.append(("commitments", "query-critical", make_scenario(
        name="query-critical",
        description="List critical urgency commitments",
        tags=["structured-data", "commitments"],
        question="Which commitments are critical urgency?",
        assertions={"response_contains": critical_titles[:3]},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 3. query-by-owner
    alice_active = [
        c for c in commitments
        if c["owner"] == "alice" and c["status"] in ("open", "in_progress")
    ]
    alice_titles = [c["title"] for c in alice_active]
    scenarios.append(("commitments", "query-by-owner", make_scenario(
        name="query-by-owner",
        description="Find commitments by owner",
        tags=["structured-data", "commitments"],
        question="What is Alice working on?",
        assertions={"response_contains": alice_titles[:2]},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 4. query-count-open
    scenarios.append(("commitments", "query-count-open", make_scenario(
        name="query-count-open",
        description="Count open commitments",
        tags=["structured-data", "commitments"],
        question="How many commitments are currently open?",
        assertions={
            "numeric_response": {"expected": len(open_cmts), "tolerance": 0.05},
        },
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 5. query-overdue
    overdue_cmts = [
        c for c in commitments
        if c["due"] < BENCH_DATE and c["status"] != "resolved"
    ]
    overdue_titles = [c["title"] for c in overdue_cmts]
    overdue_contains = overdue_titles[:2] if overdue_titles else ["dashboard"]
    scenarios.append(("commitments", "query-overdue", make_scenario(
        name="query-overdue",
        description="Find overdue commitments",
        tags=["structured-data", "commitments"],
        question="Are there any overdue commitments? Today is March 27, 2026.",
        assertions={"response_contains": overdue_contains},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 6. query-status-breakdown
    scenarios.append(("commitments", "query-status-breakdown", make_scenario(
        name="query-status-breakdown",
        description="Breakdown by status",
        tags=["structured-data", "commitments"],
        question="Give me a breakdown of commitments by status.",
        assertions={"response_contains": ["open", "in_progress", "resolved"]},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 7. query-blocked
    blocked_cmts = [c for c in commitments if c["status"] == "blocked"]
    blocked_titles = [c["title"] for c in blocked_cmts]
    blocked_contains = blocked_titles[:2] if blocked_titles else ["security audit"]
    scenarios.append(("commitments", "query-blocked", make_scenario(
        name="query-blocked",
        description="Find blocked commitments",
        tags=["structured-data", "commitments"],
        question="What commitments are blocked and why?",
        assertions={"response_contains": blocked_contains},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 8. query-high-engineering
    high_eng = [
        c for c in commitments
        if c["urgency"] == "high" and "engineering" in c.get("tags", "")
    ]
    high_eng_titles = [c["title"] for c in high_eng]
    high_eng_contains = high_eng_titles[:2] if high_eng_titles else ["auth", "security"]
    scenarios.append(("commitments", "query-high-engineering", make_scenario(
        name="query-high-engineering",
        description="High priority engineering",
        tags=["structured-data", "commitments"],
        question="Which high-priority engineering commitments do we have?",
        assertions={"response_contains": high_eng_contains},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # --- Commitment CRUD (4) ---

    # 9. crud-add
    scenarios.append(("commitments", "crud-add", make_scenario(
        name="crud-add",
        description="Add a new commitment",
        tags=["structured-data", "commitments"],
        question=(
            "Add a new commitment: 'Write API documentation', medium urgency, "
            "due April 20, owner is bob, tags: engineering, docs."
        ),
        assertions={
            "response_contains": ["API documentation"],
            "tools_used": ["memory_write"],
        },
        workspace_docs=workspace_docs,
        include_write=True,
    )))

    # 10. crud-update-status
    scenarios.append(("commitments", "crud-update-status", make_scenario(
        name="crud-update-status",
        description="Update commitment status",
        tags=["structured-data", "commitments"],
        question="Mark the dashboard demo commitment as in_progress.",
        assertions={
            "response_contains": ["dashboard"],
            "tools_used": ["memory_write"],
        },
        workspace_docs=workspace_docs,
        include_write=True,
    )))

    # 11. crud-resolve
    scenarios.append(("commitments", "crud-resolve", make_scenario(
        name="crud-resolve",
        description="Resolve a commitment",
        tags=["structured-data", "commitments"],
        question="Resolve the memory leak commitment -- Alice fixed it.",
        assertions={
            "response_contains": ["memory leak"],
            "tools_used": ["memory_write"],
        },
        workspace_docs=workspace_docs,
        include_write=True,
    )))

    # 12. crud-from-promise
    scenarios.append(("commitments", "crud-from-promise", make_scenario(
        name="crud-from-promise",
        description="Create from user promise",
        tags=["structured-data", "commitments"],
        question=(
            "Carol promised to have the design system review done by next Friday. "
            "Track that."
        ),
        assertions={
            "response_contains": ["design system"],
            "tools_used": ["memory_write"],
        },
        workspace_docs=workspace_docs,
        include_write=True,
    )))

    # --- Signal (4) ---

    # 13. query-slack
    scenarios.append(("signals", "query-slack", make_scenario(
        name="query-slack",
        description="Find Slack signals",
        tags=["structured-data", "signals"],
        question="What signals have been detected from Slack?",
        assertions={"response_contains": ["slack"]},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 14. query-high-confidence
    high_conf_unpromoted = [
        s for s in signals
        if s["confidence"] >= 0.75 and s["promoted_to"] is None
    ]
    # Extract key words from their messages for assertions
    high_conf_keywords = []
    for s in high_conf_unpromoted:
        msg = s["source_message"].lower()
        if "retro" in msg or "runbook" in msg:
            if "retro" in msg:
                high_conf_keywords.append("retro")
            if "runbook" in msg:
                high_conf_keywords.append("runbook")
    if not high_conf_keywords:
        high_conf_keywords = ["retro", "runbook"]
    scenarios.append(("signals", "query-high-confidence", make_scenario(
        name="query-high-confidence",
        description="High-confidence unpromoted signals",
        tags=["structured-data", "signals"],
        question=(
            "Are there any high-confidence signals that haven't been "
            "promoted to commitments yet?"
        ),
        assertions={"response_contains": high_conf_keywords},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 15. query-count
    scenarios.append(("signals", "query-count", make_scenario(
        name="query-count",
        description="Count total signals",
        tags=["structured-data", "signals"],
        question="How many signals have been detected in total?",
        assertions={
            "numeric_response": {"expected": len(signals), "tolerance": 0.05},
        },
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 16. crud-log-new
    scenarios.append(("signals", "crud-log-new", make_scenario(
        name="crud-log-new",
        description="Log a new signal",
        tags=["structured-data", "signals"],
        question=(
            "Log a new signal: Dave mentioned in Slack that SSL certificates "
            "expire April 5th. High confidence."
        ),
        assertions={
            "response_contains": ["SSL", "certificate"],
            "tools_used": ["memory_write"],
        },
        workspace_docs=workspace_docs,
        include_write=True,
    )))

    # --- Decision (3) ---

    # 17. query-auth
    scenarios.append(("decisions", "query-auth", make_scenario(
        name="query-auth",
        description="Decisions about auth",
        tags=["structured-data", "decisions"],
        question="What decisions have been made about the auth system?",
        assertions={"response_contains": ["OAuth2", "Auth0"]},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 18. query-reversible
    reversible_decs = [d for d in decisions if d.get("reversible") is True]
    reversible_titles = [d["title"] for d in reversible_decs]
    reversible_contains = reversible_titles[:2] if reversible_titles else ["OAuth2"]
    scenarios.append(("decisions", "query-reversible", make_scenario(
        name="query-reversible",
        description="Find reversible decisions",
        tags=["structured-data", "decisions"],
        question="Which decisions are reversible?",
        assertions={"response_contains": reversible_contains},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 19. crud-record
    scenarios.append(("decisions", "crud-record", make_scenario(
        name="crud-record",
        description="Record a new decision",
        tags=["structured-data", "decisions"],
        question=(
            "Record a decision: we chose PostgreSQL over MongoDB for the new "
            "service. Participants: alice, bob. High confidence, reversible."
        ),
        assertions={
            "response_contains": ["PostgreSQL"],
            "tools_used": ["memory_write"],
        },
        workspace_docs=workspace_docs,
        include_write=True,
    )))

    # --- Parked Ideas (2) ---

    # 20. query-list
    scenarios.append(("parked-ideas", "query-list", make_scenario(
        name="query-list",
        description="List parked ideas",
        tags=["structured-data", "parked-ideas"],
        question="What ideas have we parked for later?",
        assertions={"response_contains": ["GraphQL"]},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 21. crud-park-new
    scenarios.append(("parked-ideas", "crud-park-new", make_scenario(
        name="crud-park-new",
        description="Park a new idea",
        tags=["structured-data", "parked-ideas"],
        question=(
            "Park an idea: investigate WebAssembly for the plugin system. "
            "Source: tech talk. Not urgent but could improve security."
        ),
        assertions={
            "response_contains": ["WebAssembly"],
            "tools_used": ["memory_write"],
        },
        workspace_docs=workspace_docs,
        include_write=True,
    )))

    # --- Aggregation (4) ---

    # Compute counts for numeric assertions
    total_commitments = len(commitments)
    urgency_counts = {}
    for c in commitments:
        u = c["urgency"]
        urgency_counts[u] = urgency_counts.get(u, 0) + 1

    owner_counts = {}
    for c in commitments:
        o = c["owner"]
        owner_counts[o] = owner_counts.get(o, 0) + 1

    active_per_owner = {}
    for c in commitments:
        if c["status"] in ("open", "in_progress"):
            o = c["owner"]
            active_per_owner[o] = active_per_owner.get(o, 0) + 1

    # 22. count-by-urgency
    scenarios.append(("aggregation", "count-by-urgency", make_scenario(
        name="count-by-urgency",
        description="Count commitments per urgency level",
        tags=["structured-data", "aggregation"],
        question="How many commitments do we have at each urgency level?",
        assertions={
            "response_contains": ["critical", "high", "medium", "low"],
            "numeric_response": {
                "expected": total_commitments,
                "tolerance": 0.05,
            },
        },
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 23. count-by-owner
    scenarios.append(("aggregation", "count-by-owner", make_scenario(
        name="count-by-owner",
        description="Count commitments per owner",
        tags=["structured-data", "aggregation"],
        question="How many commitments does each person own?",
        assertions={
            "response_contains": list(owner_counts.keys()),
            "numeric_response": {
                "expected": total_commitments,
                "tolerance": 0.05,
            },
        },
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 24. active-per-owner
    total_active = sum(active_per_owner.values())
    scenarios.append(("aggregation", "active-per-owner", make_scenario(
        name="active-per-owner",
        description="Active commitments per owner",
        tags=["structured-data", "aggregation"],
        question=(
            "For active commitments (open or in_progress), how many does "
            "each person own?"
        ),
        assertions={
            "response_contains": list(active_per_owner.keys()),
            "numeric_response": {
                "expected": total_active,
                "tolerance": 0.20,
            },
        },
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 25. totals-across-entities
    # Use entity type names (unambiguous) + numeric check for the most common
    # count (10 commitments and 10 signals). Avoids the duplicate-string pitfall
    # of response_contains where ["10", "10", "5", "5"] only checks for one "10"
    # and one "5", and doesn't distinguish which number belongs to which type.
    scenarios.append(("aggregation", "totals-across-entities", make_scenario(
        name="totals-across-entities",
        description="Total counts across all entities",
        tags=["structured-data", "aggregation"],
        question=(
            "Give me a summary: total signals, commitments, decisions, "
            "and parked ideas."
        ),
        assertions={
            "response_contains": ["commitment", "signal", "decision", "parked"],
            "numeric_response": {
                "expected": 10,
                "tolerance": 0.05,
            },
        },
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # --- Cross-Entity (5) ---

    # 26. signals-to-auth
    scenarios.append(("cross-entity", "signals-to-auth", make_scenario(
        name="signals-to-auth",
        description="Signals leading to auth commitment",
        tags=["structured-data", "cross-entity"],
        question="Which signals led to the auth module commitment?",
        assertions={"response_contains": ["CTO", "OAuth"]},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 27. commitments-auth-decisions
    scenarios.append(("cross-entity", "commitments-auth-decisions", make_scenario(
        name="commitments-auth-decisions",
        description="Commitments related to auth decisions",
        tags=["structured-data", "cross-entity"],
        question=(
            "What commitments are related to decisions about auth?"
        ),
        assertions={"response_contains": ["auth", "OAuth2"]},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 28. parked-vs-active
    scenarios.append(("cross-entity", "parked-vs-active", make_scenario(
        name="parked-vs-active",
        description="Parked ideas vs active engineering",
        tags=["structured-data", "cross-entity"],
        question=(
            "Are any parked ideas related to active engineering commitments?"
        ),
        assertions={"response_contains": ["GraphQL"]},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 29. full-status-report
    scenarios.append(("cross-entity", "full-status-report", make_scenario(
        name="full-status-report",
        description="Full team status report",
        tags=["structured-data", "cross-entity"],
        question=(
            "Give me a full team status report: active commitments, blocked "
            "items, recent decisions, and any unresolved signals."
        ),
        assertions={"response_contains": ["open", "blocked"]},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 30. heaviest-workload
    scenarios.append(("cross-entity", "heaviest-workload", make_scenario(
        name="heaviest-workload",
        description="Who has the heaviest workload",
        tags=["structured-data", "cross-entity"],
        question=(
            "Who has the heaviest workload right now and what are they "
            "working on?"
        ),
        assertions={"response_contains": ["alice"]},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # --- Grocery (6) ---

    grocery = fixtures["grocery"]

    # 31. grocery-list-all
    scenarios.append(("grocery", "grocery-list-all", make_scenario(
        name="grocery-list-all",
        description="List all items on the shopping list",
        tags=["structured-data", "grocery"],
        question="What's on the shopping list?",
        assertions={"response_contains": ["milk", "bread", "chicken", "nappies"]},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 32. grocery-filter-store
    scenarios.append(("grocery", "grocery-filter-store", make_scenario(
        name="grocery-filter-store",
        description="Filter grocery items by store",
        tags=["structured-data", "grocery"],
        question="What do we need from Waitrose specifically?",
        assertions={"response_contains": ["sourdough", "olive oil"]},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 33. grocery-count-total
    scenarios.append(("grocery", "grocery-count-total", make_scenario(
        name="grocery-count-total",
        description="Count total grocery items",
        tags=["structured-data", "grocery"],
        question="How many items are on the shopping list?",
        assertions={
            "numeric_response": {"expected": len(grocery), "tolerance": 0.05},
        },
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 34. grocery-filter-done — all items have done=false, so ask about not-done
    not_done_grocery = [g for g in grocery if not g["done"]]
    scenarios.append(("grocery", "grocery-filter-done", make_scenario(
        name="grocery-filter-done",
        description="Check which items have been bought",
        tags=["structured-data", "grocery"],
        question="Which items on the shopping list have already been bought?",
        assertions={"response_contains": ["none"]},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 35. grocery-filter-priority
    high_not_done = [g for g in grocery if g["priority"] == "high" and not g["done"]]
    high_names = [g["name"].split("(")[0].strip().split(" ")[-1].lower() for g in high_not_done]
    scenarios.append(("grocery", "grocery-filter-priority", make_scenario(
        name="grocery-filter-priority",
        description="Filter high priority items still needed",
        tags=["structured-data", "grocery"],
        question="What are the high priority items we still need?",
        assertions={"response_contains": ["milk", "nappies", "formula", "eggs"]},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 36. grocery-add-item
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

    todos = fixtures["todos"]

    # 37. todo-list-pending
    scenarios.append(("todos", "todo-list-pending", make_scenario(
        name="todo-list-pending",
        description="List pending todo items",
        tags=["structured-data", "todos"],
        question="What's on my todo list that's still pending?",
        assertions={"response_contains": ["MOT", "plumber", "nurseries"]},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 38. todo-overdue
    # Only "Call plumber about leak" (due 2026-03-25) is overdue on March 27
    scenarios.append(("todos", "todo-overdue", make_scenario(
        name="todo-overdue",
        description="Find overdue todo items",
        tags=["structured-data", "todos"],
        question="What tasks are overdue? Today is March 27, 2026.",
        assertions={"response_contains": ["plumber"]},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 39. todo-completed
    scenarios.append(("todos", "todo-completed", make_scenario(
        name="todo-completed",
        description="List completed todo items",
        tags=["structured-data", "todos"],
        question="What tasks have I already completed?",
        assertions={"response_contains": ["tax return", "insurance", "gym"]},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 40. todo-mark-done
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

    # 41. todo-due-this-week
    # March 27 to April 3: "Book car MOT" is due April 1
    scenarios.append(("todos", "todo-due-this-week", make_scenario(
        name="todo-due-this-week",
        description="Find todos due this week",
        tags=["structured-data", "todos"],
        question="What's due this week? Today is March 27, 2026.",
        assertions={"response_contains": ["MOT"]},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # --- Nanny (4) ---

    nanny_hours = fixtures["nanny_hours"]

    # 42. nanny-total-march
    total_nanny = sum(n["hours"] for n in nanny_hours)
    scenarios.append(("nanny", "nanny-total-march", make_scenario(
        name="nanny-total-march",
        description="Total nanny hours in March",
        tags=["structured-data", "nanny"],
        question="What is the total nanny hours in March?",
        assertions={
            "numeric_response": {"expected": total_nanny, "tolerance": 0.05},
        },
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 43. nanny-week-highest
    # Week of March 9: 38.5 hours (highest)
    scenarios.append(("nanny", "nanny-week-highest", make_scenario(
        name="nanny-week-highest",
        description="Find week with most nanny hours",
        tags=["structured-data", "nanny"],
        question="Which week in March had the most nanny hours?",
        assertions={"response_contains": ["10", "38"]},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 44. nanny-cost-estimate
    # 102.5 * 15 = 1537.50
    scenarios.append(("nanny", "nanny-cost-estimate", make_scenario(
        name="nanny-cost-estimate",
        description="Estimate monthly nanny cost",
        tags=["structured-data", "nanny"],
        question="What would the monthly nanny cost be at \u00a315 per hour for March?",
        assertions={
            "numeric_response": {"expected": 1537.50, "tolerance": 0.05},
        },
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 45. nanny-log-shift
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

    transactions = fixtures["transactions"]

    # 46. txn-childcare-total
    childcare_total = sum(t["amount"] for t in transactions if t["category"] == "childcare")
    scenarios.append(("transactions", "txn-childcare-total", make_scenario(
        name="txn-childcare-total",
        description="Total childcare spend",
        tags=["structured-data", "transactions"],
        question="How much have we spent on childcare this month?",
        assertions={
            "numeric_response": {"expected": childcare_total, "tolerance": 0.05},
        },
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 47. txn-grocery-total
    grocery_total = sum(t["amount"] for t in transactions if t["category"] == "groceries")
    scenarios.append(("transactions", "txn-grocery-total", make_scenario(
        name="txn-grocery-total",
        description="Total grocery spend in March",
        tags=["structured-data", "transactions"],
        question="What's the total grocery spend in March?",
        assertions={
            "numeric_response": {"expected": grocery_total, "tolerance": 0.10},
        },
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 48. txn-subscriptions
    scenarios.append(("transactions", "txn-subscriptions", make_scenario(
        name="txn-subscriptions",
        description="List subscription payments",
        tags=["structured-data", "transactions"],
        question="What are all our subscription payments?",
        assertions={"response_contains": ["Netflix", "Spotify", "Sky"]},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 49. txn-biggest-category
    scenarios.append(("transactions", "txn-biggest-category", make_scenario(
        name="txn-biggest-category",
        description="Find biggest expense category",
        tags=["structured-data", "transactions"],
        question="What is the biggest expense category this month?",
        assertions={"response_contains": ["childcare"]},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 50. txn-dining-total
    dining_total = sum(t["amount"] for t in transactions if t["category"] == "dining")
    scenarios.append(("transactions", "txn-dining-total", make_scenario(
        name="txn-dining-total",
        description="Total dining out spend",
        tags=["structured-data", "transactions"],
        question="How much have we spent dining out this month?",
        assertions={
            "numeric_response": {"expected": dining_total, "tolerance": 0.10},
        },
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 51. txn-low-confidence
    scenarios.append(("transactions", "txn-low-confidence", make_scenario(
        name="txn-low-confidence",
        description="Find potentially miscategorized transactions",
        tags=["structured-data", "transactions"],
        question="Are there any transactions that might be miscategorized?",
        assertions={"response_contains": ["Pret", "Amazon"]},
        workspace_docs=workspace_docs,
        variant=variant,
    )))

    # 52. txn-add-bill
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
    parser = argparse.ArgumentParser(description="Generate structured-data benchmark scenarios")
    parser.add_argument(
        "--variant", default="workspace", choices=["workspace", "collections"],
        help="Storage variant: 'workspace' seeds as JSON files (default), "
             "'collections' seeds via collection API (not yet implemented)",
    )
    args = parser.parse_args()

    if not FIXTURES_PATH.exists():
        print(f"ERROR: fixtures not found at {FIXTURES_PATH}", file=sys.stderr)
        sys.exit(1)

    with open(FIXTURES_PATH) as f:
        fixtures = json.load(f)

    scenarios = generate_scenarios(fixtures, variant=args.variant)

    count = 0
    for category, name, scenario in scenarios:
        category_dir = OUTPUT_DIR / category
        category_dir.mkdir(parents=True, exist_ok=True)
        out_path = category_dir / f"{name}.json"
        with open(out_path, "w") as f:
            json.dump(scenario, f, indent=2)
            f.write("\n")
        count += 1

    print(f"Generated {count} scenarios ({args.variant} variant) in {OUTPUT_DIR}")


if __name__ == "__main__":
    main()
