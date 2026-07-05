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

from pydantic import BaseModel, Field
from typing import List, Optional, Literal

class BasketEvent(BaseModel):
    """Input schema representing an incoming grocery basket request."""
    text: str = Field(description="Raw text/list representing the grocery basket items.")


class ProductInput(BaseModel):
    """Normalized representation of a single product input."""
    raw_name: str = Field(description="The exact raw name of the item from the user's input.")
    normalized_query: str = Field(description="Clean, lowercase query string suitable for searching.")
    quantity: Optional[float] = Field(None, description="Extracted numerical quantity/volume, if present. Else null.")
    quantity_unit: Optional[str] = Field(None, description="Extracted unit of measurement (e.g. 'g', 'kg', 'l', 'ml', 'pcs', 'pack'). Else null.")


class NormalizedBasket(BaseModel):
    """List of normalized product inputs."""
    products: List[ProductInput] = Field(description="List of normalized product inputs.")


class ProductData(BaseModel):
    """Unified representation of a retrieved and normalized product."""
    name: str = Field(description="Target name of the product.")
    brand: Optional[str] = Field(None, description="Product brand name.")
    source: str = Field(description="The catalog source where the product was retrieved.")
    sugar_per_100g: float = Field(description="Sugar content in grams per 100g/ml.")
    salt_per_100g: float = Field(description="Salt content in grams per 100g/ml.")
    ingredients: List[str] = Field(default_factory=list, description="List of ingredients.")
    origin_country: Optional[str] = Field(None, description="Country of origin.")
    certifications: List[str] = Field(default_factory=list, description="Ecolabels or dietary certifications.")


class RetrievedBasket(BaseModel):
    """List of retrieved and normalized product details."""
    products: List[ProductData] = Field(description="List of retrieved product details.")


class EvaluatedProduct(BaseModel):
    """Details of a single evaluated product."""
    name: str = Field(description="Target name of the product.")
    brand: Optional[str] = Field(None, description="Product brand name.")
    source: str = Field(description="The catalog source where the product was retrieved.")
    quantity: Optional[float] = Field(None, description="Extracted quantity weight/volume.")
    quantity_unit: Optional[str] = Field(None, description="Quantity unit.")
    calculated_sugar_g: float = Field(description="Calculated total sugar content in grams.")
    calculated_salt_g: float = Field(description="Calculated total salt content in grams.")
    eco_score: int = Field(description="Calculated ecological score out of 100.")
    flags: List[str] = Field(default_factory=list, description="Rule evaluation flags (avoid, warn, allergens).")
    warnings: List[str] = Field(default_factory=list, description="General product warning messages.")


class CategoryMetric(BaseModel):
    """Nutritional category limits evaluation."""
    category: str = Field(description="Name of the nutritional category (e.g. 'sugar', 'salt').")
    total_g: float = Field(description="Total calculated weight in the basket in grams.")
    limit_g: Optional[float] = Field(None, description="The configured limit in grams (if set).")
    exceeded: bool = Field(description="True if the limit was exceeded.")
    exceeded_by_g: float = Field(description="The amount exceeding the limit.")
    top_contributors: List[str] = Field(default_factory=list, description="Top contributing products (only populated if limit is exceeded).")


class BasketEvaluation(BaseModel):
    """Output of the rules engine."""
    date: str = Field(description="ISO date string of evaluation.")
    products: List[EvaluatedProduct] = Field(description="List of evaluated products.")
    metrics: List[CategoryMetric] = Field(default_factory=list, description="List of nutritional category evaluations.")
    average_eco_score: float = Field(description="Average ecological score of the basket.")
    avoid_flags: List[str] = Field(default_factory=list, description="Aggregated list of critical avoid flags.")
    warn_flags: List[str] = Field(default_factory=list, description="Aggregated list of warning flags.")


class HumanBasketDecision(BaseModel):
    """Schema representing the user's action/decision on the basket."""
    action: Literal["approve", "decline", "modify"] = Field(
        description="Choose 'approve' to finalize purchase, 'decline' to cancel/clear the basket, or 'modify' to change the basket."
    )
    modification_text: Optional[str] = Field(
        None,
        description="Natural language instruction (e.g. chat message) to modify the basket. Only used if action is 'modify'."
    )
    updated_basket: Optional[NormalizedBasket] = Field(
        None,
        description="Direct structured basket updates from the UI (quantity changes, deletions). Only used if action is 'modify'."
    )


class BasketEvaluationOutcome(BaseModel):
    """Final output schema of the grocery basket approval workflow."""
    status: str = Field(description="Final status of the basket: approved or rejected.")
    evaluation: BasketEvaluation = Field(description="The structured details of the final basket.")
    human_report: str = Field(description="The friendly, personalized report written by the LLM.")
