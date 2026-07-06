# 🛒 BasketWiseAI

**AI-Powered Grocery Basket Health & Nutrition Assistant**

BasketWiseAI is a smart assistant designed to analyze shopping lists for health and nutritional compliance. It helps users manage their diet by tracking weekly sugar and salt limits, flags potential allergens or unwanted ingredients, retrieves eco-scores, and provides friendly AI-generated summaries. It integrates a human-in-the-loop validation interface that allows users to review, edit, and approve their shopping lists interactively.

---

## 📋 The Problem

Eating healthy is challenging when grocery lists are composed of free-text, and nutritional info is hidden behind product labels. Users want to:
- Stay within personalized weekly targets (e.g. WHO salt limit of 35g/week, or sugar caps).
- Identify allergens or warn-listed ingredients (like palm oil or additives) instantly.
- Get sustainable, eco-friendly shopping suggestions.
- Edit lists easily using direct UI updates or natural language commands (e.g., "swap chips for banana").

---

## ✨ The Solution

BasketWiseAI provides:
1. **Live Nutrition Lookup**: Sequentially queries preferred stores (e.g., Coop, Migros) and retrieves real-world packaging data from the **Open Food Facts API**.
2. **Deterministic Calculations**: Code-driven aggregation of weekly limits with animated, circular SVG progress gauges.
3. **Interactive Human-in-the-Loop Loop**: Suspension of workflow execution, allowing the user to approve, decline, or modify the basket before completing the run.
4. **Natural Language Commands**: LLM-driven interpretation of chat commands to modify the basket.
5. **Polite API Client**: Sequential search with politeness delay (500ms), 503 retry backoff, proper User-Agent identification, and in-memory caching to avoid server rate-limiting.

---

## 🏗️ Architecture & Workflow

The agent uses a hybrid **Code/LLM workflow** with 8 nodes connected by explicit edges, managed by the Google GenAI Application Development Kit (ADK):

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

### Node Details
- 🟦 **parse_basket_input** (Code): Prepares raw text event payload.
- 🟪 **normalize_basket_input** (LLM): Parses free text into structured product names, quantities, and units.
- 🟦 **retrieve_and_normalize_products** (Code): Fetches nutritional specs using Open Food Facts search.
- 🟦 **evaluate_basket** (Code): Computes totals against `user_config.yaml` guidelines (sugar/salt limits, allergens).
- 🟪 **generate_human_report** (LLM): Formulates a personalized narrative health summary.
- 🟧 **request_human_decision** (Human): Pauses the run to await user input via the frontend.
- 🟪 **interpret_basket_command** (LLM): Interprets conversational list changes and updates the basket.
- 🟦 **resolve_outcome** (Code): Records final outcome (approved/rejected) in the session history.

---

## 📂 Project Directory Structure

```
BasketWiseAI/
├── basketwise_ai/               # Core Agent Service
│   ├── app_utils/
│   │   ├── product_retrieval.py # Open Food Facts API client, caching & scoring
│   │   ├── profile_manager.py   # Handles user config/state (weekly limits)
│   │   └── schemas.py           # Shared Pydantic data models
│   ├── agent.py                 # ADK agent workflow definition
│   ├── fast_api_app.py          # Production Cloud Run entrypoint
│   └── run_service.py           # Local development runner (Pub/Sub emulator)
├── submission_frontend/         # Manager Dashboard UI (FastAPI/HTML/JS)
│   ├── main.py                  # Serves UI dashboard on port 8001
│   └── Dockerfile               # Builds UI container
├── config/                      # Application Settings
│   ├── user_config.yaml         # User nutrition limits & rules
│   └── user_state.yaml          # Current limits & pending weekly adjustments
├── tests/                       # Automated Tests (pytest)
├── pyproject.toml               # Python project configuration & dependencies
└── .pre-commit-config.yaml      # Git pre-commit hooks configuration
```

---

## 🛠️ Local Setup & Execution

Ensure you have **uv** installed.

### 1. Install Dependencies & Pre-commit Hooks
```bash
# Sync all packages (including pre-commit & semgrep)
uv sync

# Install the pre-commit git hooks
uv run pre-commit install
```

### 2. Run the Application
You need to launch **two services** in separate terminals:

**Terminal 1 (Agent Service / Runner)**:
```bash
uv run python basketwise_ai/run_service.py
```
*Serves the backend agent and local Pub/Sub emulator at `http://localhost:8080`.*

**Terminal 2 (Dashboard UI)**:
```bash
uv run python submission_frontend/main.py
```
*Serves the dashboard frontend at `http://localhost:8001`.*

Once running, navigate to **`http://localhost:8001`** in your browser.

---

## 🧪 Testing & Linting

```bash
# Run unit tests
uv run pytest tests --ignore=tests/integration -v

# Run the git hooks manually across all files
uv run pre-commit run --all-files
```

---

## 🚀 Cloud Production Deployment

### Deployed Resources
- **Vertex AI Reasoning Engine**: `projects/99388360404/locations/us-west1/reasoningEngines/5098259496136867840`
- **Cloud Run UI URL**: https://basketwise-manager-dashboard-99388360404.us-west1.run.app

### Manual Deployment Steps

1. **Deploy Agent to Vertex AI Reasoning Engine**:
   Ensure `region` is set to `us-west1` in `agents-cli-manifest.yaml`, then run:
   ```bash
   uv run agents-cli deploy --project gen-lang-client-0106934778
   ```

2. **Deploy UI to Cloud Run**:
   ```bash
   gcloud run deploy basketwise-manager-dashboard \
     --source submission_frontend \
     --region us-west1 \
     --set-env-vars="GOOGLE_CLOUD_PROJECT=gen-lang-client-0106934778,AGENT_RUNTIME_ID=<NEW_AGENT_RUNTIME_ID>" \
     --allow-unauthenticated \
     --project gen-lang-client-0106934778
   ```

3. **Configure IAM Permissions**:
   ```bash
   gcloud projects add-iam-policy-binding gen-lang-client-0106934778 \
     --member="serviceAccount:99388360404-compute@developer.gserviceaccount.com" \
     --role="roles/aiplatform.user"
   ```
