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

import datetime
import os
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field
import yaml

def _resolve_config_dir() -> str:
    current_dir = os.path.dirname(os.path.abspath(__file__))
    # Local repo root (e.g. repo_root/config)
    repo_root = os.path.dirname(os.path.dirname(os.path.dirname(current_dir)))
    if os.path.exists(os.path.join(repo_root, "config")):
        return os.path.join(repo_root, "config")
    # Cloud package level (e.g. /code/config)
    package_root = os.path.dirname(os.path.dirname(current_dir))
    if os.path.exists(os.path.join(package_root, "config")):
        return os.path.join(package_root, "config")
    # Direct folder package level
    if os.path.exists(os.path.join(os.path.dirname(current_dir), "config")):
        return os.path.join(os.path.dirname(current_dir), "config")
    return os.path.join(repo_root, "config")

CONFIG_DIR = _resolve_config_dir()
CONFIG_PATH = os.path.join(CONFIG_DIR, "user_config.yaml")
STATE_PATH = os.path.join(CONFIG_DIR, "user_state.yaml")

# --- Pydantic Models for user_config.yaml ---

class Profile(BaseModel):
    name: str = "default"
    household_size: int = 1
    children_in_household: bool = False

class BasketTarget(BaseModel):
    weekly_limit_g: float
    adjustment_step_g: Optional[float] = None
    adjustment_frequency: Optional[str] = None

class ProductTarget(BaseModel):
    max_per_100g: float

class NutritionTargets(BaseModel):
    basket_sugar: BasketTarget = Field(default_factory=lambda: BasketTarget(weekly_limit_g=150.0, adjustment_step_g=10.0))
    product_sugar: ProductTarget = Field(default_factory=lambda: ProductTarget(max_per_100g=15.0))
    product_salt: ProductTarget = Field(default_factory=lambda: ProductTarget(max_per_100g=1.5))
    basket_salt: Optional[BasketTarget] = None

class IngredientsConfig(BaseModel):
    avoid: List[str] = Field(default_factory=list)
    warn: List[str] = Field(default_factory=list)

class EcoScoringConfig(BaseModel):
    base_score: int = 50
    points_per_certification: int = 25
    uncertified_palm_oil_penalty: int = 30
    missing_packaging_penalty: int = 10
    missing_origin_penalty: int = 10

class EcoConfig(BaseModel):
    enabled: bool = True
    priority: str = "high"
    scoring: EcoScoringConfig = Field(default_factory=EcoScoringConfig)
    warn_if_missing: Dict[str, bool] = Field(default_factory=dict)
    palm_oil: Dict[str, Any] = Field(default_factory=dict)
    positive_labels: List[str] = Field(default_factory=list)

class RetrievalSource(BaseModel):
    name: str
    priority: int = 1

class RetrievalConfig(BaseModel):
    preferred_sources: List[RetrievalSource] = Field(default_factory=list)
    fallback_sources: List[str] = Field(default_factory=list)

class WorkflowConfig(BaseModel):
    enable_alternatives: bool = False
    require_report_approval: bool = True
    data_confidence_threshold: float = 0.6

class ReportConfig(BaseModel):
    language: str = "en"
    show_unknowns: bool = True
    show_top_sugar_contributors: bool = True
    max_top_contributors: int = 5

class UserConfig(BaseModel):
    profile: Profile = Field(default_factory=Profile)
    nutrition_targets: NutritionTargets = Field(default_factory=NutritionTargets)
    ingredients: IngredientsConfig = Field(default_factory=IngredientsConfig)
    allergens: Optional[List[str]] = Field(default_factory=list)
    eco: EcoConfig = Field(default_factory=EcoConfig)
    retrieval: RetrievalConfig = Field(default_factory=RetrievalConfig)
    workflow: WorkflowConfig = Field(default_factory=WorkflowConfig)
    report: ReportConfig = Field(default_factory=ReportConfig)

# --- Pydantic Models for user_state.yaml ---

class PendingProposal(BaseModel):
    proposed_weekly_limit_g: float
    status: str  # "pending", "approved", "declined"
    reason: str

class SugarState(BaseModel):
    current_weekly_limit_g: float = 250.0
    last_proposed_limit_g: Optional[float] = None
    last_adjusted_at: Optional[str] = None
    pending_proposal: Optional[PendingProposal] = None

class NutritionTargetsState(BaseModel):
    basket_sugar: SugarState = Field(default_factory=SugarState)

class UserState(BaseModel):
    nutrition_targets: NutritionTargetsState = Field(default_factory=NutritionTargetsState)

# --- Helper Functions ---

def load_user_config() -> UserConfig:
    """Loads and parses user_config.yaml using Pydantic."""
    if not os.path.exists(CONFIG_PATH):
        return UserConfig()
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        try:
            data = yaml.safe_load(f) or {}
            return UserConfig(**data)
        except Exception:
            return UserConfig()


def load_user_state() -> UserState:
    """Loads and parses user_state.yaml using Pydantic."""
    if not os.path.exists(STATE_PATH):
        return UserState()
    with open(STATE_PATH, "r", encoding="utf-8") as f:
        try:
            data = yaml.safe_load(f) or {}
            return UserState(**data)
        except Exception:
            return UserState()


def save_user_state(state: UserState) -> None:
    """Serializes and writes UserState back to user_state.yaml."""
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        yaml.safe_dump(state.model_dump(), f, default_flow_style=False, sort_keys=False)


def propose_weekly_limit_adjustment() -> UserState:
    """Calculates and proposes the next step in adjusting the sugar weekly limit towards the target."""
    config = load_user_config()
    state = load_user_state()

    target_limit = config.nutrition_targets.basket_sugar.weekly_limit_g
    step = config.nutrition_targets.basket_sugar.adjustment_step_g

    sugar_state = state.nutrition_targets.basket_sugar

    # If no adjustment step is configured, skip proposal
    if step is None:
        sugar_state.pending_proposal = None
        save_user_state(state)
        return state

    current_limit = sugar_state.current_weekly_limit_g

    # If already at or below target, no adjustment proposal is needed
    if current_limit <= target_limit:
        sugar_state.pending_proposal = None
        save_user_state(state)
        return state

    # Propose reducing current limit by step towards the target limit
    proposed = max(current_limit - step, target_limit)

    sugar_state.pending_proposal = PendingProposal(
        proposed_weekly_limit_g=proposed,
        status="pending",
        reason=f"Move {int(step)}g closer to the final weekly target of {int(target_limit)}g."
    )

    save_user_state(state)
    return state


def apply_pending_proposal(approve: bool) -> UserState:
    """Applies (approves or declines) the current pending sugar limit proposal."""
    state = load_user_state()
    sugar_state = state.nutrition_targets.basket_sugar

    proposal = sugar_state.pending_proposal
    if not proposal or proposal.status != "pending":
        return state

    proposed_limit = proposal.proposed_weekly_limit_g

    if approve:
        sugar_state.current_weekly_limit_g = proposed_limit
        sugar_state.last_proposed_limit_g = proposed_limit
        sugar_state.last_adjusted_at = datetime.date.today().isoformat()
        proposal.status = "approved"
    else:
        proposal.status = "declined"

    save_user_state(state)
    return state
