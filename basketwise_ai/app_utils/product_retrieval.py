"""Product retrieval module for BasketWiseAI.

Provides async product lookup via the Open Food Facts API with:
- Brand-filtered search (using preferred source names as brand tags)
- In-memory caching to minimize API calls across modification loops
- Sequential requests with politeness delay (200ms between calls)
- Mock catalog fallback for offline testing (USE_MOCK_CATALOG=true)
"""

import asyncio
import json
import logging
import os
from typing import Dict, List, Optional

import httpx

from basketwise_ai.app_utils.schemas import ProductData

logger = logging.getLogger(__name__)

# --- Configuration ---

OFF_API_BASE = "https://world.openfoodfacts.org/cgi/search.pl"
OFF_FIELDS = "product_name,brands,nutriments,ingredients_text,origins,labels_tags,ecoscore_grade"
OFF_USER_AGENT = "BasketWiseAI/1.0 (personal grocery health tracker; https://github.com/basketwise-ai)"
OFF_PAGE_SIZE = 5
POLITENESS_DELAY_S = 0.5  # 500ms between sequential requests
MAX_RETRIES = 2
RETRY_DELAY_S = 1.5  # Wait 1.5s before retrying on 503

# In-memory cache: normalized_query -> ProductData
_product_cache: Dict[str, ProductData] = {}


def clear_cache() -> None:
    """Clears the in-memory product cache."""
    _product_cache.clear()


# --- Open Food Facts API ---

async def search_open_food_facts(query: str, brand_tag: Optional[str] = None) -> List[dict]:
    """Searches the Open Food Facts API for a product.

    Args:
        query: The product search term (e.g. "milk", "nutella").
        brand_tag: Optional brand filter (e.g. "coop", "migros").

    Returns:
        A list of raw product dicts from OFF (up to OFF_PAGE_SIZE), or empty list.
    """
    params = {
        "search_terms": query,
        "search_simple": 1,
        "action": "process",
        "fields": OFF_FIELDS,
        "page_size": OFF_PAGE_SIZE,
        "json": "true",
    }
    if brand_tag:
        params["brands_tags"] = brand_tag.lower().replace(" ", "-")

    for attempt in range(MAX_RETRIES + 1):
        try:
            async with httpx.AsyncClient(
                timeout=10.0,
                headers={"User-Agent": OFF_USER_AGENT}
            ) as client:
                response = await client.get(OFF_API_BASE, params=params)

                # Retry on 503 (rate limiting)
                if response.status_code == 503 and attempt < MAX_RETRIES:
                    logger.info("OFF API 503, retrying in %ss (attempt %d/%d)", RETRY_DELAY_S, attempt + 1, MAX_RETRIES)
                    await asyncio.sleep(RETRY_DELAY_S)
                    continue

                response.raise_for_status()
                data = response.json()

            return data.get("products", [])

        except httpx.TimeoutException:
            logger.warning("Open Food Facts API timeout for query: %s (brand: %s)", query, brand_tag)
            return []
        except httpx.HTTPStatusError as e:
            logger.warning("Open Food Facts API HTTP error %s for query: %s", e.response.status_code, query)
            return []
        except Exception as e:
            logger.warning("Open Food Facts API unexpected error for query '%s': %s", query, e)
            return []

    return []


def _relevance_score(query: str, product: dict) -> float:
    """Scores how relevant a product result is to the search query (0.0 to 1.0).

    Uses substring matching between query words and product name/brand
    to handle plurals and partial matches (e.g. 'bananas' matches 'banana').
    """
    q_words = query.lower().split()
    name = (product.get("product_name") or "").lower()
    brand = (product.get("brands") or "").lower()
    combined = f"{name} {brand}"

    if not q_words:
        return 0.0

    matches = 0
    for qw in q_words:
        # Check if any query word is a substring of the combined text
        # or if any word in the combined text is a substring of the query word
        if qw in combined:
            matches += 1
        elif any(cw.startswith(qw[:3]) for cw in combined.split() if len(qw) >= 3):
            # Prefix match (at least 3 chars) for fuzzy tolerance
            matches += 0.5

    return matches / len(q_words)


def _pick_best_match(query: str, products: List[dict], min_score: float = 0.3) -> Optional[dict]:
    """Picks the most relevant product from a list of OFF results.

    Returns None if no product meets the minimum relevance threshold.
    """
    if not products:
        return None

    scored = [(p, _relevance_score(query, p)) for p in products]
    scored.sort(key=lambda x: x[1], reverse=True)

    best, score = scored[0]
    if score >= min_score:
        return best

    return None


def parse_off_product(raw: dict, source: str) -> ProductData:
    """Maps an Open Food Facts API product dict to our ProductData schema.

    Args:
        raw: Raw product dict from the OFF API response.
        source: The source label (e.g. "Coop", "Open Food Facts").

    Returns:
        A populated ProductData instance.
    """
    nutriments = raw.get("nutriments", {})

    # Parse ingredients: OFF returns a comma-separated string
    ingredients_text = raw.get("ingredients_text") or ""
    ingredients = [i.strip() for i in ingredients_text.split(",") if i.strip()] if ingredients_text else []

    # Parse certifications from labels_tags (e.g. ["en:organic", "en:fair-trade"])
    labels_tags = raw.get("labels_tags") or []
    certifications = []
    for label in labels_tags:
        # Strip language prefix (e.g. "en:organic" -> "organic")
        clean = label.split(":")[-1].replace("-", " ") if ":" in label else label
        certifications.append(clean)

    return ProductData(
        name=raw.get("product_name") or "Unknown",
        brand=raw.get("brands"),
        source=source,
        sugar_per_100g=float(nutriments.get("sugars_100g", 0.0)),
        salt_per_100g=float(nutriments.get("salt_100g", 0.0)),
        ingredients=ingredients,
        origin_country=raw.get("origins") or "Unknown",
        certifications=certifications,
    )


# --- Mock Catalog (for testing) ---

def query_mock_catalog(query: str, source_name: str) -> Optional[dict]:
    """Looks up a product in the local mock_catalog.json file.

    Used when USE_MOCK_CATALOG=true for offline testing.
    """
    current_dir = os.path.dirname(os.path.abspath(__file__))
    # Local repo root (e.g. repo_root/config)
    repo_root = os.path.dirname(os.path.dirname(os.path.dirname(current_dir)))
    catalog_path = os.path.join(repo_root, "config", "mock_catalog.json")
    if not os.path.exists(catalog_path):
        # Cloud package level (e.g. /code/config)
        package_root = os.path.dirname(os.path.dirname(current_dir))
        catalog_path = os.path.join(package_root, "config", "mock_catalog.json")
    if not os.path.exists(catalog_path):
        # Sibling folder package level fallback
        catalog_path = os.path.join(os.path.dirname(current_dir), "config", "mock_catalog.json")
    if not os.path.exists(catalog_path):
        return None

    try:
        with open(catalog_path, "r", encoding="utf-8") as f:
            catalog = json.load(f)

        products = catalog.get(source_name, [])
        q = query.lower().strip()

        # Substring matching logic
        for p in products:
            name = p.get("name", "").lower()
            brand = p.get("brand", "").lower()
            if q in name or q in brand or name in q:
                return p
    except Exception:
        pass
    return None


def _mock_to_product_data(raw: dict, source: str) -> ProductData:
    """Converts a mock catalog entry to ProductData."""
    return ProductData(
        name=raw["name"],
        brand=raw.get("brand"),
        source=source,
        sugar_per_100g=float(raw.get("sugar_per_100g", 0.0)),
        salt_per_100g=float(raw.get("salt_per_100g", 0.0)),
        ingredients=raw.get("ingredients", []),
        origin_country=raw.get("origin_country"),
        certifications=raw.get("certifications", []),
    )


# --- Main Retrieval Entry Point ---

_semaphore = asyncio.Semaphore(1)  # Sequential requests for politeness


async def retrieve_product(query: str, raw_name: str, ordered_sources: List[str]) -> ProductData:
    """Retrieves product data for a single item, using cache, OFF API, or mock catalog.

    Strategy:
    1. Check in-memory cache first
    2. If USE_MOCK_CATALOG=true, use mock_catalog.json
    3. Otherwise, query OFF API sequentially:
       a. Brand-filtered search for each preferred source
       b. Generic (unfiltered) search as fallback
    4. Return "Unknown product" placeholder if nothing found

    Args:
        query: Normalized product search query (e.g. "milk", "nutella").
        raw_name: Original user-input product name for display.
        ordered_sources: List of source names in priority order (e.g. ["Coop", "Open Food Facts"]).

    Returns:
        A ProductData instance with nutritional information.
    """
    cache_key = query.lower().strip()

    # 1. Check cache
    if cache_key in _product_cache:
        logger.debug("Cache hit for '%s'", query)
        return _product_cache[cache_key]

    # 2. Mock catalog mode (for tests)
    use_mock = os.environ.get("USE_MOCK_CATALOG", "").lower() in ("true", "1", "yes")
    if use_mock:
        for source in ordered_sources:
            result = query_mock_catalog(query, source)
            if result:
                product = _mock_to_product_data(result, source)
                _product_cache[cache_key] = product
                return product

        placeholder = _unknown_placeholder(raw_name)
        _product_cache[cache_key] = placeholder
        return placeholder

    # 3. Live OFF API — sequential with politeness delay
    async with _semaphore:
        # 3a. Try generic (unfiltered) search first for best relevance
        results = await search_open_food_facts(query, brand_tag=None)
        best = _pick_best_match(query, results)
        if best:
            product = parse_off_product(best, "Open Food Facts")
            _product_cache[cache_key] = product
            logger.info("Found '%s' via OFF (generic) → %s", query, product.name)
            await asyncio.sleep(POLITENESS_DELAY_S)
            return product
        await asyncio.sleep(POLITENESS_DELAY_S)

        # 3b. Try brand-filtered search for each preferred source
        for source in ordered_sources:
            results = await search_open_food_facts(query, brand_tag=source)
            best = _pick_best_match(query, results, min_score=0.2)
            if best:
                product = parse_off_product(best, source)
                _product_cache[cache_key] = product
                logger.info("Found '%s' via OFF (brand: %s) → %s", query, source, product.name)
                await asyncio.sleep(POLITENESS_DELAY_S)
                return product
            await asyncio.sleep(POLITENESS_DELAY_S)

    # 3c. Mock catalog fallback (if live lookup returned nothing or was rate-limited)
    for source in ordered_sources:
        result = query_mock_catalog(query, source)
        if result:
            product = _mock_to_product_data(result, source)
            _product_cache[cache_key] = product
            logger.info("Found '%s' via mock catalog fallback → %s", query, product.name)
            return product

    # 4. Nothing found
    placeholder = _unknown_placeholder(raw_name)
    _product_cache[cache_key] = placeholder
    return placeholder


def _unknown_placeholder(raw_name: str) -> ProductData:
    """Returns a placeholder ProductData for products not found in any source."""
    return ProductData(
        name=f"Unknown product ({raw_name})",
        brand=None,
        source="None",
        sugar_per_100g=0.0,
        salt_per_100g=0.0,
        ingredients=[],
        origin_country="Unknown",
        certifications=[],
    )
