# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import asyncio
import base64
import json
import os
import re
from typing import AsyncGenerator, Literal, List, Optional
from dotenv import load_dotenv

from google.adk.agents import LlmAgent
from google.adk.agents.context import Context
from google.adk.apps import App, ResumabilityConfig
from google.adk.events.event import Event
from google.adk.events.request_input import RequestInput
from google.adk.models import Gemini
from google.adk.workflow import Workflow, node, START, Edge
from google.genai import types

from basketwise_ai.config import MODEL_NAME
from basketwise_ai.app_utils import profile_manager as sugar_limit
from basketwise_ai.app_utils.schemas import (
    BasketEvent,
    ProductInput,
    NormalizedBasket,
    ProductData,
    RetrievedBasket,
    EvaluatedProduct,
    CategoryMetric,
    BasketEvaluation,
    HumanBasketDecision,
    BasketEvaluationOutcome
)

load_dotenv()

# Setup local authentication environment variables
use_vertex = os.environ.get("GOOGLE_GENAI_USE_VERTEXAI", "False").lower() in ("true", "1", "yes")

# If running inside Reasoning Engine / Agent Runtime, default to using Vertex AI
if os.environ.get("GOOGLE_CLOUD_AGENT_ENGINE_ID"):
    use_vertex = True

if use_vertex:
    import google.auth
    try:
        _, project_id = google.auth.default()
        os.environ["GOOGLE_CLOUD_PROJECT"] = os.environ.get("GOOGLE_CLOUD_PROJECT") or project_id
    except Exception:
        pass

    # Force GOOGLE_CLOUD_LOCATION to "global" for Vertex AI to enable gemini-3.1-flash-lite access
    os.environ["GOOGLE_CLOUD_LOCATION"] = "global"
    os.environ["GOOGLE_GENAI_USE_VERTEXAI"] = "True"
else:
    os.environ["GOOGLE_GENAI_USE_VERTEXAI"] = "False"


# --- Helper Functions for Retrieval ---

from basketwise_ai.app_utils.product_retrieval import retrieve_product


def parse_product_quantity(input_qty: Optional[float], input_unit: Optional[str], product_name: str) -> tuple[Optional[float], Optional[str]]:
    """Resolves quantity and unit, parsing retrieved product name if user input is missing."""
    if input_qty is not None:
        unit = (input_unit or "pcs").lower().strip()
        return input_qty, unit

    # Try parsing from product name (e.g. "Milk 1L", "Yogurt 500g", "Rice 1.5kg")
    pattern = re.compile(r'(\d+(?:\.\d+)?)\s*(g|kg|ml|l|pcs|pack)\b', re.IGNORECASE)
    match = pattern.search(product_name)
    if match:
        qty = float(match.group(1))
        unit = match.group(2).lower()
        return qty, unit

    return None, None


# --- Nodes ---

@node
def parse_basket_input(node_input: BasketEvent | dict | str, ctx: Context) -> Event:
    """Extracts raw basket input text, stores it in state, and forwards to the LLM."""
    if isinstance(node_input, BasketEvent):
        raw_text = node_input.text
    elif isinstance(node_input, dict):
        raw_text = node_input.get("text") or json.dumps(node_input)
    else:
        raw_text = str(node_input)

    return Event(
        output=raw_text,
        state={
            "raw_input_text": raw_text
        }
    )


# LLM Normalization Node
normalize_basket_input = LlmAgent(
    name="normalize_basket_input",
    model=Gemini(model=MODEL_NAME),
    instruction="""
You are an expert shopping assistant. Parse the user's raw text/list representing a grocery basket into a structured list of product inputs.

Raw Basket Input:
{raw_input_text}

Follow these strict directives:
1. Extract the raw name exactly as it appears in the input.
2. Generate a clean, lowercase `normalized_query` that removes the quantities, units, and brand-generic keywords to leave a clean search query. Keep only the core product name (e.g. "fresh organic apples 500g" -> query: "apples", raw: "fresh organic apples 500g").
3. Extract any numerical quantity (like 500, 1, 2).
4. Normalize the quantity unit to a standard lowercase abbreviation:
   - Use 'g' for grams
   - Use 'kg' for kilograms
   - Use 'l' for liters
   - Use 'ml' for milliliters
   - Use 'pcs' for pieces/counts (like "3 apples", "4 eggs")
   - Use 'pack' for packets/cartons
   - If no quantity or unit is mentioned, set them to null.
""",
    output_schema=NormalizedBasket,
    output_key="normalized_basket"
)


@node
async def retrieve_and_normalize_products(node_input: NormalizedBasket, ctx: Context) -> Event:
    """Retrieves product details dynamically from sources prioritized in user_config.yaml."""
    config = sugar_limit.load_user_config()

    # Parse source priorities from config
    retrieval_cfg = config.retrieval
    sorted_preferred = sorted(retrieval_cfg.preferred_sources, key=lambda s: s.priority)
    preferred_names = [s.name for s in sorted_preferred]
    fallback_names = retrieval_cfg.fallback_sources

    ordered_sources = preferred_names + fallback_names

    # Lookup all products (sequential via semaphore inside retrieve_product)
    tasks = []
    for prod in node_input.products:
        tasks.append(
            retrieve_product(
                query=prod.normalized_query,
                raw_name=prod.raw_name,
                ordered_sources=ordered_sources
            )
        )

    retrieved_list = await asyncio.gather(*tasks)
    retrieved_basket = RetrievedBasket(products=list(retrieved_list))

    return Event(
        output=retrieved_basket,
        state={
            "retrieved_basket": retrieved_basket.model_dump()
        }
    )


@node
def evaluate_basket(node_input: RetrievedBasket, ctx: Context) -> Event:
    """Calculates product totals, matches allergen/avoid/warn rules, and aggregates results."""
    import datetime

    config = sugar_limit.load_user_config()
    state = sugar_limit.load_user_state()

    active_sugar_limit = state.nutrition_targets.basket_sugar.current_weekly_limit_g
    avoid_ingredients = [x.lower().strip() for x in config.ingredients.avoid]
    warn_ingredients = [x.lower().strip() for x in config.ingredients.warn]
    allergens = [x.lower().strip() for x in (config.allergens or [])]

    max_sugar_100g = config.nutrition_targets.product_sugar.max_per_100g
    max_salt_100g = config.nutrition_targets.product_salt.max_per_100g
    max_top_contributors = config.report.max_top_contributors

    # Match retrieved products with original user-input quantities
    normalized_basket_dict = ctx.state.get("normalized_basket", {})
    products_input = normalized_basket_dict.get("products", [])

    evaluated_products = []
    total_sugar_g = 0.0
    total_salt_g = 0.0

    avoid_flags = []
    warn_flags = []

    for idx, r_prod in enumerate(node_input.products):
        input_qty = None
        input_unit = None

        if idx < len(products_input):
            input_prod = products_input[idx]
            input_qty = input_prod.get("quantity")
            input_unit = input_prod.get("quantity_unit")

        qty, unit = parse_product_quantity(input_qty, input_unit, r_prod.name)

        calculated_sugar = 0.0
        calculated_salt = 0.0
        prod_warnings = []
        prod_flags = []

        if qty is None:
            prod_warnings.append("WARNING: Quantity missing; unable to calculate exact nutritional weight.")
        else:
            multiplier = 0.0
            if unit in ("g", "ml"):
                multiplier = qty / 100.0
            elif unit in ("kg", "l"):
                multiplier = qty * 10.0
            else:
                multiplier = qty
                prod_warnings.append(f"NOTE: Assuming standard 100g portion size per {unit} for calculations.")

            calculated_sugar = r_prod.sugar_per_100g * multiplier
            calculated_salt = r_prod.salt_per_100g * multiplier

            total_sugar_g += calculated_sugar
            total_salt_g += calculated_salt

        # Check ingredient rules
        ingredients_lower = [i.lower().strip() for i in r_prod.ingredients]

        for avoid_item in avoid_ingredients:
            if any(avoid_item in ing for ing in ingredients_lower):
                flag_msg = f"AVOID: Contains {avoid_item}"
                prod_flags.append(flag_msg)
                avoid_flags.append(f"{r_prod.name}: {flag_msg}")

        for warn_item in warn_ingredients:
            if any(warn_item in ing for ing in ingredients_lower):
                flag_msg = f"WARN: Contains {warn_item}"
                prod_flags.append(flag_msg)
                warn_flags.append(f"{r_prod.name}: {flag_msg}")

        for allergen in allergens:
            if any(allergen in ing for ing in ingredients_lower):
                flag_msg = f"AVOID: Allergen detected ({allergen})"
                prod_flags.append(flag_msg)
                avoid_flags.append(f"{r_prod.name}: {flag_msg}")

        # Check product nutrition targets
        if r_prod.sugar_per_100g > max_sugar_100g:
            flag_msg = f"WARN: Sugar content ({r_prod.sugar_per_100g}g/100g) exceeds limit of {max_sugar_100g}g/100g"
            prod_flags.append(flag_msg)
            warn_flags.append(f"{r_prod.name}: {flag_msg}")

        if r_prod.salt_per_100g > max_salt_100g:
            flag_msg = f"WARN: Salt content ({r_prod.salt_per_100g}g/100g) exceeds limit of {max_salt_100g}g/100g"
            prod_flags.append(flag_msg)
            warn_flags.append(f"{r_prod.name}: {flag_msg}")

        # Calculate Eco Score
        eco_score = 50
        if config.eco.enabled:
            eco_scoring = config.eco.scoring
            eco_score = eco_scoring.base_score

            # 1. Positive Certifications
            matched_certs = [c for c in r_prod.certifications if c in config.eco.positive_labels]
            eco_score += len(matched_certs) * eco_scoring.points_per_certification

            # 2. Palm Oil Penalty
            contains_palm_oil = any("palm oil" in ing for ing in ingredients_lower)
            if contains_palm_oil:
                is_certified_palm = any(c in config.eco.palm_oil.get("accepted_certifications", []) for c in r_prod.certifications)
                if not is_certified_palm:
                    eco_score -= eco_scoring.uncertified_palm_oil_penalty

            # 3. Missing packaging data penalty
            if config.eco.warn_if_missing.get("packaging_data", False):
                eco_score -= eco_scoring.missing_packaging_penalty

            # 4. Missing origin country penalty
            if not r_prod.origin_country and config.eco.warn_if_missing.get("origin_country", False):
                eco_score -= eco_scoring.missing_origin_penalty

            eco_score = max(0, min(100, eco_score))

        evaluated_products.append(EvaluatedProduct(
            name=r_prod.name,
            brand=r_prod.brand,
            source=r_prod.source,
            quantity=qty,
            quantity_unit=unit or "pcs",
            calculated_sugar_g=round(calculated_sugar, 2),
            calculated_salt_g=round(calculated_salt, 2),
            eco_score=eco_score,
            flags=prod_flags,
            warnings=prod_warnings
        ))

    # Evaluate Sugar Limit Metric
    sugar_limit_exceeded = total_sugar_g > active_sugar_limit
    sugar_limit_exceeded_by = max(total_sugar_g - active_sugar_limit, 0.0)

    top_sugar = []
    if sugar_limit_exceeded:
        sorted_sugar = sorted(evaluated_products, key=lambda p: p.calculated_sugar_g, reverse=True)
        for p in sorted_sugar[:max_top_contributors]:
            if p.calculated_sugar_g > 0:
                top_sugar.append(f"{p.name} ({p.calculated_sugar_g}g)")

    sugar_metric = CategoryMetric(
        category="sugar",
        total_g=round(total_sugar_g, 2),
        limit_g=active_sugar_limit,
        exceeded=sugar_limit_exceeded,
        exceeded_by_g=round(sugar_limit_exceeded_by, 2),
        top_contributors=top_sugar
    )

    # Evaluate Salt Metric (basket-level weekly limit is dynamic)
    salt_weekly_limit = None
    if config.nutrition_targets.basket_salt:
        salt_weekly_limit = config.nutrition_targets.basket_salt.weekly_limit_g

    salt_limit_exceeded = False
    salt_limit_exceeded_by = 0.0
    top_salt = []
    if salt_weekly_limit is not None:
        salt_limit_exceeded = total_salt_g > salt_weekly_limit
        salt_limit_exceeded_by = max(total_salt_g - salt_weekly_limit, 0.0)
        if salt_limit_exceeded:
            sorted_salt = sorted(evaluated_products, key=lambda p: p.calculated_salt_g, reverse=True)
            for p in sorted_salt[:max_top_contributors]:
                if p.calculated_salt_g > 0:
                    top_salt.append(f"{p.name} ({p.calculated_salt_g}g)")

    salt_metric = CategoryMetric(
        category="salt",
        total_g=round(total_salt_g, 2),
        limit_g=salt_weekly_limit,
        exceeded=salt_limit_exceeded,
        exceeded_by_g=round(salt_limit_exceeded_by, 2),
        top_contributors=top_salt
    )

    # Calculate average eco score
    avg_eco = 0.0
    if evaluated_products:
        avg_eco = sum(p.eco_score for p in evaluated_products) / len(evaluated_products)

    evaluation = BasketEvaluation(
        date=datetime.date.today().isoformat(),
        products=evaluated_products,
        metrics=[sugar_metric, salt_metric],
        average_eco_score=round(avg_eco, 2),
        avoid_flags=avoid_flags,
        warn_flags=warn_flags
    )

    return Event(
        output=evaluation,
        state={
            "basket_evaluation": evaluation.model_dump()
        }
    )


# LLM Report Generator Node
generate_human_report = LlmAgent(
    name="generate_human_report",
    model=Gemini(model=MODEL_NAME),
    instruction="""
You are a friendly personal grocery assistant. Review the calculated basket metrics, flags, and warnings:

Avoid Flags:
{basket_evaluation.avoid_flags}

Warning Flags:
{basket_evaluation.warn_flags}

Follow these strict directives:
1. Write a very brief, friendly health summary of this grocery basket (2-3 sentences max).
2. Directly mention if any limits are exceeded or any critical warnings/allergens were matched.
3. Compare the totals directly against the targets (e.g., if sugar is well below the target limit, reassure the user).
4. Call out the specific top contributing products if any target limit is exceeded.
5. Keep the tone conversational, helpful, and encouraging!
""",
    output_key="human_report"
)


# Human-in-the-loop pause and interaction node
@node(rerun_on_resume=True)
async def request_human_decision(ctx: Context, node_input: Optional[str] = None) -> AsyncGenerator[RequestInput | Event, None]:
    """Pauses the workflow and requests a decision from the user (Approve, Decline, or Modify)."""
    if not ctx.resume_inputs or "decision" not in ctx.resume_inputs:
        report = ctx.state.get("human_report", "Your grocery basket is ready for review.")
        yield RequestInput(
            interrupt_id="decision",
            message=f"{report}\n\nPlease approve the basket, decline, or suggest changes.",
            response_schema=HumanBasketDecision
        )
        return

    decision_data = ctx.resume_inputs["decision"]
    if isinstance(decision_data, dict):
        decision = HumanBasketDecision(**decision_data)
    else:
        decision = decision_data

    action = decision.action

    if action == "approve":
        yield Event(output="approved", route="resolve")
    elif action == "decline":
        yield Event(output="rejected", route="resolve")
    elif action == "modify":
        # Check if direct UI update (updated_basket is provided)
        if decision.updated_basket:
            updated_basket = decision.updated_basket
            yield Event(
                output=updated_basket,
                route="modify_direct",
                state={
                    "normalized_basket": updated_basket.model_dump()
                }
            )
        elif decision.modification_text:
            # Natural language command -> route to LLM parser
            yield Event(
                output=decision.modification_text,
                route="modify_llm",
                state={
                    "user_modification_msg": decision.modification_text
                }
            )
        else:
            yield Event(output="rejected", route="resolve")


# LLM Interpret Command Node (for Chat modifications)
interpret_basket_command = LlmAgent(
    name="interpret_basket_command",
    model=Gemini(model=MODEL_NAME),
    instruction="""
You are a grocery cart assistant. Your job is to update the current list of basket items based on the user's change request.

Current Basket:
{normalized_basket}

User's Modification Request:
{user_modification_msg}

Follow these strict directives:
1. Apply the user's modifications (adding new items, removing existing items, or adjusting quantities).
2. For additions/substitutions, generate a clean, lowercase `normalized_query` and a matching `raw_name`.
3. If the request is to swap/substitute, remove the old item and add the new one.
4. IMPORTANT: Any items in the Current Basket that are NOT mentioned or affected by the user's request MUST be preserved exactly as they are. Do not alter their names, quantities, or drop them from the list.
5. Return the updated, complete list of all products in the basket.
""",
    output_schema=NormalizedBasket,
    output_key="normalized_basket"
)


@node
def resolve_outcome(node_input: str, ctx: Context) -> BasketEvaluationOutcome:
    """Constructs the final workflow outcome representing approval or rejection."""
    evaluation_dict = ctx.state.get("basket_evaluation", {})
    evaluation = BasketEvaluation(**evaluation_dict)

    report = ctx.state.get("human_report", "Evaluation complete.")

    return BasketEvaluationOutcome(
        status=node_input,
        evaluation=evaluation,
        human_report=report
    )


# --- Workflow Definition ---

edges = [
    # Start -> Normalize -> Retrieve -> Evaluate -> Report -> Pause
    (START, parse_basket_input),
    (parse_basket_input, normalize_basket_input),
    (normalize_basket_input, retrieve_and_normalize_products),
    (retrieve_and_normalize_products, evaluate_basket),
    (evaluate_basket, generate_human_report),
    (generate_human_report, request_human_decision),

    # Human decision branching
    Edge(from_node=request_human_decision, to_node=resolve_outcome, route="resolve"),
    Edge(from_node=request_human_decision, to_node=interpret_basket_command, route="modify_llm"),
    Edge(from_node=request_human_decision, to_node=retrieve_and_normalize_products, route="modify_direct"),

    # Loop chat modification back to lookup
    (interpret_basket_command, retrieve_and_normalize_products)
]

root_agent = Workflow(
    name="basketwise_workflow",
    edges=edges,
    input_schema=BasketEvent,
    output_schema=BasketEvaluationOutcome,
    description="AI Grocery Basket Helper analysis workflow."
)

app = App(
    root_agent=root_agent,
    name="basketwise_ai",
    resumability_config=ResumabilityConfig(is_resumable=True)
)
