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

import sys
from unittest.mock import MagicMock

# Set dummy environment variables to prevent Google Cloud initialization crashes
import os
os.environ.setdefault("GOOGLE_CLOUD_PROJECT", "dummy-project-id")
os.environ.setdefault("GOOGLE_CLOUD_LOCATION", "us-central1")
os.environ.setdefault("GOOGLE_GENAI_USE_VERTEXAI", "False")
os.environ.setdefault("USE_MOCK_CATALOG", "true")

# Mock google.auth.default globally for testing environments without credentials
import google.auth
google.auth.default = MagicMock(return_value=(MagicMock(), "dummy-project-id"))

# Mock vertexai globally
import vertexai
vertexai.init = MagicMock()

# Mock google.cloud.logging globally to prevent gRPC logging calls
import google.cloud.logging
google.cloud.logging.Client = MagicMock()

# Set dummy API keys
os.environ.setdefault("GOOGLE_API_KEY", "dummy-api-key")
os.environ.setdefault("GEMINI_API_KEY", "dummy-api-key")

# Mock LlmAgent globally to avoid real Gemini API calls
from google.adk.agents.llm_agent import LlmAgent
from google.adk.events.event import Event

async def mock_run_async_impl(self, ctx):
    yield Event(
        output={
            "risk_factors": "Mocked LLM review: Clean description",
            "risk_score": 2
        }
    )

LlmAgent._run_async_impl = mock_run_async_impl
