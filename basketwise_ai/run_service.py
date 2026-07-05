import base64
import json
import logging
import os
from typing import Any, Dict

from fastapi import FastAPI, HTTPException, Request
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types
from pydantic import BaseModel

from basketwise_ai.agent import root_agent
from basketwise_ai.app_utils import profile_manager as sugar_limit
from basketwise_ai.app_utils.schemas import BasketEvaluationOutcome

def is_final_outcome(output: Any) -> bool:
    """Check if the output event is the final workflow BasketEvaluationOutcome."""
    if output is None:
        return False
    if isinstance(output, BasketEvaluationOutcome):
        return True
    if isinstance(output, dict) and "status" in output and "evaluation" in output:
        return True
    return False

# Configure standard Python logging for console logs
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("ambient_service")

# Setup Telemetry parameters: disable cloud tracing/logging exports
os.environ["GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY"] = "false"

app = FastAPI(title="BasketWiseAI Agent Service")

# Initialize ADK runner with an in-memory session service
session_service = InMemorySessionService()
runner = Runner(
    agent=root_agent,
    session_service=session_service,
    app_name="basketwise_ai"
)

def normalize_subscription(subscription_path: str) -> str:
    """Normalize a fully-qualified Pub/Sub subscription path to a short name.
    E.g., projects/my-project/subscriptions/my-sub -> my-sub
    """
    if not subscription_path:
        return "default-sub"
    return subscription_path.split("/")[-1]

@app.post("/")
async def handle_pubsub_message(request: Request):
    """Accepts Pub/Sub push messages and runs the workflow."""
    try:
        body = await request.json()
    except Exception as e:
        logger.error("Failed to parse request JSON: %s", e)
        raise HTTPException(status_code=400, detail="Invalid JSON body")

    logger.info("Received Pub/Sub message body: %s", body)

    # Validate Pub/Sub payload structure
    if "message" not in body or "data" not in body["message"]:
        raise HTTPException(
            status_code=400,
            detail="Invalid Pub/Sub message format. Expected 'message.data'."
        )

    subscription_path = body.get("subscription", "projects/unknown/subscriptions/default-sub")
    subscription_short_name = normalize_subscription(subscription_path)
    message_id = body["message"].get("messageId", "msg-unknown")

    # Keep session records readable by using the short subscription name + message id
    session_id = f"{subscription_short_name}-{message_id}"
    user_id = "pubsub-trigger"

    logger.info("Normalized subscription: %s, session_id: %s", subscription_short_name, session_id)

    # Pre-create the session if it does not exist (needed for resumability)
    session = await session_service.get_session(
        app_name="basketwise_ai",
        user_id=user_id,
        session_id=session_id
    )
    if not session:
        await session_service.create_session(
            app_name="basketwise_ai",
            user_id=user_id,
            session_id=session_id
        )

    # Extract the pubsub message data (which may be base64-encoded or plain JSON)
    pubsub_data = body["message"]["data"]

    # We construct the input for the workflow
    basket_event_payload = {
        "text": pubsub_data
    }

    user_message = types.Content(
        role="user",
        parts=[types.Part.from_text(text=json.dumps(basket_event_payload))]
    )

    try:
        # Run the workflow
        events = []
        # Runner.run returns an iterator of Event
        for event in runner.run(
            new_message=user_message,
            user_id=user_id,
            session_id=session_id,
        ):
            events.append(event)
            # Log progress to standard console logs
            if event.content and event.content.parts:
                for part in event.content.parts:
                    if part.text:
                        logger.info("Workflow Log: %s", part.text.strip())

        # Find final outcome in events (must be a BasketEvaluation)
        final_outcome = None
        for event in reversed(events):
            if is_final_outcome(event.output):
                final_outcome = event.output
                break

        if final_outcome:
            logger.info("Workflow finished successfully. Outcome: %s", final_outcome)
            return {
                "status": "success",
                "session_id": session_id,
                "outcome": final_outcome.model_dump() if hasattr(final_outcome, "model_dump") else final_outcome
            }
        else:
            # Check if workflow is interrupted (suspended for human approval)
            is_suspended = False
            interrupt_message = ""
            for event in events:
                if event.content and event.content.parts:
                    for part in event.content.parts:
                        if part.function_call and part.function_call.name == "adk_request_input":
                            is_suspended = True
                            interrupt_message = part.function_call.args.get("message", "")
                            break

            if is_suspended:
                logger.info("Workflow suspended for human approval. Session: %s", session_id)
                return {
                    "status": "suspended",
                    "session_id": session_id,
                    "message": interrupt_message
                }

            logger.warning("Workflow finished without an outcome or suspension.")
            return {
                "status": "unknown",
                "session_id": session_id
            }

    except Exception as e:
        logger.exception("Error executing workflow: %s", e)
        raise HTTPException(status_code=500, detail=f"Workflow execution failed: {str(e)}")

@app.get("/api/pending")
async def get_pending_local():
    """Lists unresolved human-in-the-loop interrupts from local in-memory session service."""
    try:
        list_response = await session_service.list_sessions(app_name="basketwise_ai")
        pending_list = []

        for session in list_response.sessions:
            full_session = await session_service.get_session(
                app_name="basketwise_ai",
                user_id=session.user_id,
                session_id=session.id
            )

            if not full_session or not full_session.events:
                continue

            active_calls = {}

            for event in full_session.events:
                if not event.content or not event.content.parts:
                    continue
                for part in event.content.parts:
                    if part.function_call and part.function_call.name == "adk_request_input":
                        interrupt_id = part.function_call.id or "decision"
                        active_calls[interrupt_id] = {
                            "session_id": session.id,
                            "interrupt_id": interrupt_id,
                            "message": part.function_call.args.get("message", ""),
                            "timestamp": event.timestamp
                        }
                    elif part.function_response and part.function_response.name == "adk_request_input":
                        interrupt_id = part.function_response.id or "decision"
                        active_calls.pop(interrupt_id, None)

            for interrupt_id, call_info in active_calls.items():
                evaluation_data = session.state.get("basket_evaluation") or {}
                human_report = session.state.get("human_report") or call_info["message"]

                pending_list.append({
                    "session_id": call_info["session_id"],
                    "interrupt_id": call_info["interrupt_id"],
                    "user_id": session.user_id,
                    "message": call_info["message"],
                    "evaluation": evaluation_data,
                    "human_report": human_report,
                    "timestamp": call_info["timestamp"]
                })

        pending_list.sort(key=lambda x: x["timestamp"])
        return pending_list
    except Exception as e:
        logger.exception("Error listing local pending sessions: %s", e)
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/resume")
async def resume_workflow(request: Request):
    """Resumes a suspended workflow with an approval decision."""
    try:
        body = await request.json()
    except Exception as e:
        logger.error("Failed to parse request JSON: %s", e)
        raise HTTPException(status_code=400, detail="Invalid JSON body")

    session_id = body.get("session_id")
    action = body.get("action")
    decision = body.get("decision")  # Backwards-compatibility fallback

    if not action and decision:
        if decision == "approve":
            action = "approve"
        elif decision == "reject":
            action = "decline"

    if not session_id or not action:
        raise HTTPException(
            status_code=400,
            detail="Missing 'session_id' or 'action'/'decision'."
        )

    if action not in ("approve", "decline", "modify"):
        raise HTTPException(
            status_code=400,
            detail="Invalid action. Must be 'approve', 'decline', or 'modify'."
        )

    logger.info("Resuming session: %s with action: %s", session_id, action)

    # Build the resumption payload matching HumanBasketDecision
    response_payload = {"action": action}
    if "modification_text" in body:
        response_payload["modification_text"] = body["modification_text"]
    if "updated_basket" in body:
        response_payload["updated_basket"] = body["updated_basket"]

    # Construct the FunctionResponse resumption payload
    resume_part = types.Part(
        function_response=types.FunctionResponse(
            name="adk_request_input",
            id="decision",
            response=response_payload
        )
    )
    resume_message = types.Content(role="user", parts=[resume_part])

    try:
        events = []
        for event in runner.run(
            new_message=resume_message,
            user_id="pubsub-trigger",
            session_id=session_id,
        ):
            events.append(event)

        # Find final outcome (must be a BasketEvaluationOutcome)
        final_outcome = None
        for event in reversed(events):
            if is_final_outcome(event.output):
                final_outcome = event.output
                break

        if final_outcome:
            logger.info("Workflow resumed and completed. Outcome: %s", final_outcome)
            return {
                "status": "success",
                "session_id": session_id,
                "outcome": final_outcome.model_dump() if hasattr(final_outcome, "model_dump") else final_outcome
            }
        else:
            # Check if workflow is suspended again (expected for modifications)
            is_suspended = False
            interrupt_message = ""
            for event in events:
                if event.content and event.content.parts:
                    for part in event.content.parts:
                        if part.function_call and part.function_call.name == "adk_request_input":
                            is_suspended = True
                            interrupt_message = part.function_call.args.get("message", "")
                            break

            if is_suspended:
                logger.info("Workflow suspended again. Session: %s", session_id)
                return {
                    "status": "suspended",
                    "session_id": session_id,
                    "message": interrupt_message
                }

            raise HTTPException(status_code=500, detail="Workflow resumed but failed to produce an outcome or suspend.")

    except Exception as e:
        logger.exception("Error resuming workflow: %s", e)
        raise HTTPException(status_code=500, detail=f"Workflow resumption failed: {str(e)}")

@app.get("/api/history")
async def get_history_local():
    """Lists completed sessions (approved/rejected) from local in-memory session service."""
    try:
        list_response = await session_service.list_sessions(app_name="basketwise_ai")
        history_list = []

        for session in list_response.sessions:
            full_session = await session_service.get_session(
                app_name="basketwise_ai",
                user_id=session.user_id,
                session_id=session.id
            )

            if not full_session or not full_session.events:
                continue

            final_outcome = None
            last_timestamp = None
            for event in reversed(full_session.events):
                if event.output and is_final_outcome(event.output):
                    final_outcome = event.output
                    last_timestamp = event.timestamp
                    break

            if final_outcome:
                # Re-parse if it was serialized as dict
                if isinstance(final_outcome, dict):
                    status = final_outcome.get("status")
                    human_report = final_outcome.get("human_report")
                    evaluation = final_outcome.get("evaluation")
                else:
                    status = final_outcome.status
                    human_report = final_outcome.human_report
                    evaluation = final_outcome.evaluation.model_dump() if hasattr(final_outcome.evaluation, "model_dump") else final_outcome.evaluation

                history_list.append({
                    "session_id": session.id,
                    "user_id": session.user_id,
                    "status": status,
                    "human_report": human_report,
                    "evaluation": evaluation,
                    "timestamp": last_timestamp
                })

        history_list.sort(key=lambda x: x["timestamp"] or 0, reverse=True)
        return history_list
    except Exception as e:
        logger.exception("Error listing local session history: %s", e)
        raise HTTPException(status_code=500, detail=str(e))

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



if __name__ == "__main__":
    import uvicorn
    # Serving on port 8080 as requested
    uvicorn.run(app, host="0.0.0.0", port=8080)
