import os
import json
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types
from basketwise_ai.agent import root_agent

session_service = InMemorySessionService()
session = session_service.create_session_sync(user_id="cli-user", app_name="basketwise_ai")
runner = Runner(agent=root_agent, session_service=session_service, app_name="basketwise_ai")

raw_input = """
Ovomaltine crunchy cream
milk 1L
bananas
coop bio yogurt nature 500g
"""

payload = {
    "text": raw_input
}

message = types.Content(
    role="user",
    parts=[types.Part.from_text(text=json.dumps(payload))]
)

print("Running workflow with raw input...")
events = list(runner.run(
    new_message=message,
    user_id="cli-user",
    session_id=session.id
))

print("\nEvents emitted:")
for e in events:
    print(f"Event: {e}")
    if e.output:
        print(f"  Output: {e.output}")
    if e.content:
        print(f"  Content: {e.content}")
