# BasketWiseAI — Workflow Architecture

The workflow is an ADK `Workflow` with 8 nodes connected by explicit edges. Each node is classified by its execution type:

- 🟦 **Code** — Deterministic Python function (`@node`), no LLM calls
- 🟪 **LLM** — `LlmAgent` node, sends a prompt to Gemini and parses structured output
- 🟧 **Human** — `RequestInput` node, suspends the workflow and waits for user action via the UI

```mermaid
flowchart TD
    START(["🛒 Shopping List Input"])

    subgraph "Initial Pipeline"
        A["🟦 parse_basket_input\n<i>Code: Extract raw text, store in state</i>"]
        B["🟪 normalize_basket_input\n<i>LLM: Parse free-text → structured\nNormalizedBasket (names, quantities)</i>"]
        C["🟦 retrieve_and_normalize_products\n<i>Code: Async lookup via Open Food Facts\nAPI with brand filtering &amp; caching</i>"]
        D["🟦 evaluate_basket\n<i>Code: Calculate sugar/salt totals,\ncheck limits, flag ingredients, eco scores</i>"]
        E["🟪 generate_human_report\n<i>LLM: Write 2-3 sentence friendly\nhealth summary of the basket</i>"]
    end

    subgraph "Human Review Loop"
        F["🟧 request_human_decision\n<i>Human: Suspend workflow.\nUser chooses: Approve / Decline / Modify</i>"]
    end

    subgraph "Modification Paths"
        G["🟪 interpret_basket_command\n<i>LLM: Apply natural language edits\n(e.g. 'remove chips, add yogurt')</i>"]
    end

    H["🟦 resolve_outcome\n<i>Code: Build final\nBasketEvaluationOutcome</i>"]

    START --> A
    A --> B
    B --> C
    C --> D
    D --> E
    E --> F

    F -- "route: resolve\n(approve/decline)" --> H
    F -- "route: modify_llm\n(chat command)" --> G
    F -- "route: modify_direct\n(UI cart edits)" --> C

    G --> C

    style A fill:#1e3a5f,stroke:#3b82f6,color:#e0f2fe
    style B fill:#4a1d6b,stroke:#a855f7,color:#f3e8ff
    style C fill:#1e3a5f,stroke:#3b82f6,color:#e0f2fe
    style D fill:#1e3a5f,stroke:#3b82f6,color:#e0f2fe
    style E fill:#4a1d6b,stroke:#a855f7,color:#f3e8ff
    style F fill:#6b3a1e,stroke:#f59e0b,color:#fef3c7
    style G fill:#4a1d6b,stroke:#a855f7,color:#f3e8ff
    style H fill:#1e3a5f,stroke:#3b82f6,color:#e0f2fe
```

## Node Summary

| # | Node | Type | What it does |
|---|------|------|-------------|
| 1 | `parse_basket_input` | 🟦 Code | Extracts raw text from the incoming event and stores it in workflow state |
| 2 | `normalize_basket_input` | 🟪 LLM | Parses free-text shopping list into structured `NormalizedBasket` (product names, quantities, units) |
| 3 | `retrieve_and_normalize_products` | 🟦 Code | Async concurrent lookup across prioritized data sources (Coop → Migros → OpenFoodFacts) |
| 4 | `evaluate_basket` | 🟦 Code | Calculates per-product sugar/salt totals, checks basket limits, flags avoid/warn ingredients, computes eco scores |
| 5 | `generate_human_report` | 🟪 LLM | Writes a 2-3 sentence conversational health summary based on the evaluation metrics and flags |
| 6 | `request_human_decision` | 🟧 Human | Suspends workflow, presents evaluation to user. Routes to `resolve`, `modify_llm`, or `modify_direct` based on user action |
| 7 | `interpret_basket_command` | 🟪 LLM | Applies natural language modification commands (e.g. "remove the chips and add Greek yogurt") to the basket |
| 8 | `resolve_outcome` | 🟦 Code | Constructs the final `BasketEvaluationOutcome` (approved/rejected + evaluation + report) |

## Execution Breakdown

| Type | Count | Nodes |
|------|-------|-------|
| 🟦 Code (deterministic) | **4** | `parse_basket_input`, `retrieve_and_normalize_products`, `evaluate_basket`, `resolve_outcome` |
| 🟪 LLM (Gemini) | **3** | `normalize_basket_input`, `generate_human_report`, `interpret_basket_command` |
| 🟧 Human (UI suspend) | **1** | `request_human_decision` |

> [!NOTE]
> The modification loop (`modify_direct` and `modify_llm`) feeds back into `retrieve_and_normalize_products`, which re-triggers the full evaluation pipeline (retrieve → evaluate → report → pause). This means the user can iterate on their basket as many times as needed before approving or declining.
