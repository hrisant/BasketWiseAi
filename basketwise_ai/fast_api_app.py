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

import contextlib
import os
from collections.abc import AsyncIterator

import logging
from a2a.server.tasks import InMemoryTaskStore
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from google.adk.cli.fast_api import get_fast_api_app
from google.adk.runners import Runner

from basketwise_ai.app_utils import services
from basketwise_ai.app_utils.a2a import attach_a2a_routes
from basketwise_ai.app_utils.reasoning_engine_adapter import (
    attach_reasoning_engine_routes,
)
from basketwise_ai.app_utils.telemetry import (
    setup_agent_engine_telemetry,
    setup_telemetry,
)
from basketwise_ai.app_utils.typing import Feedback
from basketwise_ai.app_utils import profile_manager as sugar_limit

load_dotenv()

if os.getenv("INTEGRATION_TEST") == "TRUE":
    from unittest.mock import MagicMock

    import google.auth
    import google.cloud.logging
    import vertexai
    from google.adk.agents.llm_agent import LlmAgent
    from google.adk.events.event import Event

    google.auth.default = MagicMock(return_value=(MagicMock(), "dummy-project-id"))
    google.cloud.logging.Client = MagicMock()
    vertexai.init = MagicMock()
    try:
        import vertexai.agent_engines.templates.adk as adk_template
        adk_template._default_instrumentor_builder = MagicMock()
    except Exception:
        pass
    async def mock_run_async_impl(self, ctx):
        yield Event(
            output={
                "risk_factors": "Mocked LLM review: Clean description",
                "risk_score": 2
            }
        )
    LlmAgent._run_async_impl = mock_run_async_impl

setup_telemetry()
# Must run before get_fast_api_app to set the tracer provider resource.
setup_agent_engine_telemetry()
logger = logging.getLogger(__name__)
allow_origins = (
    os.getenv("ALLOW_ORIGINS", "").split(",") if os.getenv("ALLOW_ORIGINS") else None
)

AGENT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Runner for the A2A path, sharing the same session/artifact services as the
    # adk_api and reasoning_engine paths (see services.py). Imported here so the
    # agent is built after env/telemetry setup.
    from basketwise_ai.agent import app as adk_app
    from basketwise_ai.agent import root_agent

    runner = Runner(
        app=adk_app,
        session_service=services.get_session_service(),
        artifact_service=services.get_artifact_service(),
        auto_create_session=True,
    )
    # Shared by the A2A path and the reasoning_engine adapter routes.
    app.state.runner = runner
    app.state.agent_app_name = adk_app.name
    await attach_a2a_routes(
        app,
        agent=root_agent,
        runner=runner,
        task_store=InMemoryTaskStore(),
        rpc_path=f"/a2a/{adk_app.name}",
    )
    yield


app: FastAPI = get_fast_api_app(
    agents_dir=AGENT_DIR,
    web=True,
    artifact_service_uri=services.ARTIFACT_SERVICE_URI,
    allow_origins=allow_origins,
    session_service_uri=services.SESSION_SERVICE_URI,
    otel_to_cloud=False,
    lifespan=lifespan,
)
app.title = "basketwise-ai"
app.description = "API for interacting with the Agent basketwise-ai"


# Proxy routes so the Vertex AI Console Playground (reasoning_engine SDK) can
# talk to this agent alongside the native adk_api routes.
attach_reasoning_engine_routes(app)


@app.post("/feedback")
def collect_feedback(feedback: Feedback) -> dict[str, str]:
    """Collect and log feedback.

    Args:
        feedback: The feedback data to log

    Returns:
        Success message
    """
    logger.info("Feedback received: %s", feedback.model_dump())
    return {"status": "success"}


from pydantic import BaseModel

class SugarLimitResponse(BaseModel):
    approved: bool


@app.get("/api/sugar-limit/state")
def get_sugar_limit_state():
    """Returns the current weekly sugar limit state and target limit."""
    try:
        config = sugar_limit.load_user_config()
        state = sugar_limit.load_user_state()

        target_limit = config.nutrition_targets.basket_sugar.weekly_limit_g
        current_limit = state.nutrition_targets.basket_sugar.current_weekly_limit_g
        last_adjusted = state.nutrition_targets.basket_sugar.last_adjusted_at or "Never"
        pending_proposal = state.nutrition_targets.basket_sugar.pending_proposal

        return {
            "current_weekly_limit_g": current_limit,
            "target_weekly_limit_g": target_limit,
            "last_adjusted_at": last_adjusted,
            "pending_proposal": pending_proposal.model_dump() if pending_proposal else None
        }
    except Exception as e:
        logger.exception("Error loading sugar limit state: %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/cron/adjust-limit")
def cron_adjust_limit():
    """Simulates the weekly cron job to propose an adjustment to the sugar limit."""
    try:
        updated_state = sugar_limit.propose_weekly_limit_adjustment()
        return {"status": "success", "state": updated_state.model_dump()}
    except Exception as e:
        logger.exception("Error in cron adjust-limit: %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/sugar-limit/respond")
def respond_to_proposal(action: SugarLimitResponse):
    """Applies the user's decision (approval/decline) to the pending sugar limit proposal."""
    try:
        updated_state = sugar_limit.apply_pending_proposal(approve=action.approved)
        return {"status": "success", "state": updated_state.model_dump()}
    except Exception as e:
        logger.exception("Error in sugar-limit respond: %s", e)
        raise HTTPException(status_code=500, detail=str(e))


# Main execution
if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
