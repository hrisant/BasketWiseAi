import logging
import os
import json
import uuid
import httpx
import google.auth.transport.requests
import vertexai
from typing import Optional
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from google.adk.sessions.vertex_ai_session_service import VertexAiSessionService
from google.auth import default
from pydantic import BaseModel

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("submission_frontend")

# Read configuration from environment variables
AGENT_RUNTIME_ID = os.environ.get("AGENT_RUNTIME_ID")
LOCAL_TESTING = True if not AGENT_RUNTIME_ID or AGENT_RUNTIME_ID.lower() == "local" else False
AGENT_RUN_SERVICE_URL = os.environ.get("AGENT_RUN_SERVICE_URL", "http://localhost:8080")
AGENT_SERVICE_URL = os.environ.get("AGENT_SERVICE_URL", AGENT_RUN_SERVICE_URL if LOCAL_TESTING else "http://localhost:8000")

if not LOCAL_TESTING:
    parts = AGENT_RUNTIME_ID.split("/")
    if len(parts) >= 6:
        gcp_project = parts[1]
        gcp_location = parts[3]
        engine_id = parts[5]
    else:
        _, default_project = default()
        gcp_project = os.environ.get("GOOGLE_CLOUD_PROJECT") or default_project
        gcp_location = os.environ.get("GOOGLE_CLOUD_LOCATION") or "us-central1"
        engine_id = AGENT_RUNTIME_ID

    logger.info(f"Initialized Cloud Mode with Project: {gcp_project}, Location: {gcp_location}, Engine ID: {engine_id}")
    vertexai.init(project=gcp_project, location=gcp_location)
    session_service = VertexAiSessionService(
        project=gcp_project,
        location=gcp_location,
        agent_engine_id=engine_id
    )
else:
    logger.info(f"Initialized Local Mode. Proxying workflow operations to local server at {AGENT_RUN_SERVICE_URL}")
    session_service = None

app = FastAPI(title="BasketWiseAI Dashboard")

class ActionRequest(BaseModel):
    action: str  # "approve", "decline", or "modify"
    modification_text: Optional[str] = None
    updated_basket: Optional[dict] = None
    interrupt_id: str = "decision"
    user_id: str = "default-user"

class AnalyzeRequest(BaseModel):
    text: str
    user_id: str = "default-user"

# HTML Dashboard Page
DASHBOARD_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>BasketWiseAI - Dashboard</title>
    <link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@300;400;500;600;700;800&display=swap" rel="stylesheet">
    <style>
        * {
            box-sizing: border-box;
            margin: 0;
            padding: 0;
            font-family: 'Plus Jakarta Sans', sans-serif;
        }
        body {
            background: linear-gradient(135deg, #070913, #0f1123);
            color: #f3f4f6;
            min-height: 100vh;
            display: flex;
            flex-direction: column;
            overflow-x: hidden;
        }
        header {
            background: rgba(15, 17, 35, 0.6);
            backdrop-filter: blur(12px);
            border-bottom: 1px solid rgba(255, 255, 255, 0.05);
            padding: 16px 40px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            position: sticky;
            top: 0;
            z-index: 100;
        }
        .header-logo {
            display: flex;
            align-items: center;
            gap: 12px;
        }
        .header-logo span {
            font-size: 28px;
        }
        .header-title h1 {
            font-size: 20px;
            font-weight: 800;
            background: linear-gradient(90deg, #10b981, #3b82f6);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
        }
        .header-title p {
            font-size: 11px;
            color: #9ca3af;
            font-weight: 500;
        }
        .refresh-btn {
            background: rgba(255, 255, 255, 0.03);
            border: 1px solid rgba(255, 255, 255, 0.08);
            color: #ffffff;
            padding: 8px 16px;
            border-radius: 8px;
            font-weight: 600;
            font-size: 13px;
            cursor: pointer;
            display: flex;
            align-items: center;
            gap: 8px;
            transition: all 0.2s ease;
        }
        .refresh-btn:hover {
            background: rgba(255, 255, 255, 0.08);
            border-color: rgba(255, 255, 255, 0.15);
        }
        .container {
            max-width: 1600px;
            width: 100%;
            margin: 0 auto;
            padding: 30px 40px;
            display: grid;
            grid-template-columns: 380px 1fr;
            gap: 30px;
            flex-grow: 1;
        }
        .sidebar {
            display: flex;
            flex-direction: column;
            gap: 25px;
        }
        .card {
            background: rgba(15, 17, 35, 0.55);
            backdrop-filter: blur(16px);
            border: 1px solid rgba(255, 255, 255, 0.06);
            border-radius: 16px;
            padding: 24px;
            transition: all 0.3s cubic-bezier(0.4, 0, 0.2, 1);
        }
        .card-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 16px;
        }
        .card-title {
            font-size: 15px;
            font-weight: 700;
            color: #ffffff;
            letter-spacing: 0.5px;
            display: flex;
            align-items: center;
            gap: 8px;
        }
        .textarea-input {
            width: 100%;
            height: 120px;
            background: rgba(255, 255, 255, 0.02);
            border: 1px solid rgba(255, 255, 255, 0.08);
            border-radius: 10px;
            color: #ffffff;
            padding: 12px;
            font-size: 13px;
            resize: none;
            outline: none;
            transition: all 0.2s ease;
            margin-bottom: 12px;
        }
        .textarea-input:focus {
            border-color: #3b82f6;
            background: rgba(255, 255, 255, 0.04);
        }
        .btn {
            width: 100%;
            padding: 12px;
            border-radius: 10px;
            font-weight: 700;
            font-size: 13px;
            cursor: pointer;
            border: none;
            transition: all 0.2s ease;
            display: flex;
            justify-content: center;
            align-items: center;
            gap: 8px;
        }
        .btn-primary {
            background: linear-gradient(135deg, #10b981, #059669);
            color: #ffffff;
            box-shadow: 0 4px 15px rgba(16, 185, 129, 0.2);
        }
        .btn-primary:hover {
            opacity: 0.95;
            box-shadow: 0 6px 20px rgba(16, 185, 129, 0.35);
        }
        .btn-secondary {
            background: rgba(255, 255, 255, 0.04);
            border: 1px solid rgba(255, 255, 255, 0.08);
            color: #ffffff;
        }
        .btn-secondary:hover {
            background: rgba(255, 255, 255, 0.08);
        }
        .btn-reject {
            background: linear-gradient(135deg, #ef4444, #dc2626);
            color: #ffffff;
            box-shadow: 0 4px 15px rgba(239, 68, 68, 0.2);
        }
        .btn-reject:hover {
            opacity: 0.95;
            box-shadow: 0 6px 20px rgba(239, 68, 68, 0.35);
        }
        .main-content {
            display: flex;
            flex-direction: column;
            gap: 25px;
        }
        .section-header {
            font-size: 18px;
            font-weight: 800;
            color: #ffffff;
            margin-bottom: 5px;
        }
        .baskets-list {
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
            gap: 20px;
        }
        .basket-card {
            cursor: pointer;
        }
        .basket-card:hover {
            transform: translateY(-4px);
            border-color: rgba(59, 130, 246, 0.4);
            box-shadow: 0 10px 20px rgba(59, 130, 246, 0.08);
        }
        .basket-id {
            font-size: 14px;
            font-weight: 800;
            color: #3b82f6;
        }
        .basket-date {
            font-size: 11px;
            color: #9ca3af;
        }
        .active-workspace {
            display: grid;
            grid-template-columns: 1fr;
            gap: 25px;
        }
        .metrics-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
            gap: 20px;
        }
        .metric-card {
            background: rgba(255, 255, 255, 0.02);
            border: 1px solid rgba(255, 255, 255, 0.05);
            border-radius: 12px;
            padding: 16px;
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            text-align: center;
        }
        .metric-title {
            font-size: 11px;
            color: #9ca3af;
            font-weight: 600;
            letter-spacing: 0.5px;
            text-transform: uppercase;
            margin-bottom: 10px;
        }
        .metric-val {
            font-size: 24px;
            font-weight: 800;
            margin-top: 8px;
        }
        .gauge-container {
            position: relative;
            width: 110px;
            height: 110px;
        }
        .gauge-container svg {
            transform: rotate(-90deg);
        }
        .gauge-track {
            fill: none;
            stroke: rgba(255, 255, 255, 0.06);
            stroke-width: 8;
        }
        .gauge-fill {
            fill: none;
            stroke-width: 8;
            stroke-linecap: round;
            transition: stroke-dashoffset 0.8s cubic-bezier(0.4, 0, 0.2, 1);
        }
        .gauge-label {
            position: absolute;
            top: 50%;
            left: 50%;
            transform: translate(-50%, -50%);
            text-align: center;
            line-height: 1.2;
        }
        .gauge-label .gauge-pct {
            font-size: 20px;
            font-weight: 800;
            display: block;
        }
        .gauge-label .gauge-detail {
            font-size: 9px;
            color: #9ca3af;
            display: block;
            margin-top: 2px;
        }
        .report-bubble {
            background: linear-gradient(135deg, rgba(59, 130, 246, 0.08), rgba(59, 130, 246, 0.02));
            border: 1px solid rgba(59, 130, 246, 0.15);
            border-radius: 16px;
            padding: 20px;
            position: relative;
            display: flex;
            gap: 15px;
            align-items: flex-start;
        }
        .report-avatar {
            font-size: 24px;
            background: rgba(59, 130, 246, 0.15);
            width: 44px;
            height: 44px;
            border-radius: 50%;
            display: flex;
            align-items: center;
            justify-content: center;
            flex-shrink: 0;
        }
        .report-text {
            font-size: 14px;
            line-height: 1.5;
            color: #e5e7eb;
        }
        .cart-table-wrapper {
            overflow-x: auto;
            border: 1px solid rgba(255, 255, 255, 0.05);
            border-radius: 12px;
            background: rgba(0, 0, 0, 0.1);
        }
        .cart-table {
            width: 100%;
            border-collapse: collapse;
            font-size: 13px;
            text-align: left;
        }
        .cart-table th {
            padding: 14px 18px;
            background: rgba(255, 255, 255, 0.03);
            font-weight: 700;
            color: #9ca3af;
            border-bottom: 1px solid rgba(255, 255, 255, 0.06);
        }
        .cart-table td {
            padding: 14px 18px;
            border-bottom: 1px solid rgba(255, 255, 255, 0.04);
            color: #d1d5db;
        }
        .qty-input {
            width: 60px;
            background: rgba(255, 255, 255, 0.03);
            border: 1px solid rgba(255, 255, 255, 0.1);
            color: #ffffff;
            border-radius: 6px;
            padding: 5px;
            font-size: 12px;
            text-align: center;
            outline: none;
        }
        .qty-input:focus {
            border-color: #3b82f6;
        }
        .trash-btn {
            background: none;
            border: none;
            color: #ef4444;
            font-size: 16px;
            cursor: pointer;
            transition: opacity 0.2s ease;
        }
        .trash-btn:hover {
            opacity: 0.8;
        }
        .badge {
            padding: 4px 8px;
            border-radius: 6px;
            font-size: 11px;
            font-weight: 700;
            display: inline-block;
        }
        .badge-eco-excellent {
            background: rgba(16, 185, 129, 0.15);
            color: #10b981;
            border: 1px solid rgba(16, 185, 129, 0.3);
        }
        .badge-eco-good {
            background: rgba(59, 130, 246, 0.15);
            color: #3b82f6;
            border: 1px solid rgba(59, 130, 246, 0.3);
        }
        .badge-eco-fair {
            background: rgba(245, 158, 11, 0.15);
            color: #f59e0b;
            border: 1px solid rgba(245, 158, 11, 0.3);
        }
        .badge-eco-poor {
            background: rgba(239, 68, 68, 0.15);
            color: #ef4444;
            border: 1px solid rgba(239, 68, 68, 0.3);
        }
        .warning-pill {
            background: rgba(239, 68, 68, 0.1);
            border: 1px solid rgba(239, 68, 68, 0.2);
            color: #f87171;
            padding: 8px 12px;
            border-radius: 8px;
            font-size: 12px;
            margin-bottom: 8px;
            display: flex;
            align-items: center;
            gap: 8px;
        }
        .chat-input-wrapper {
            display: grid;
            grid-template-columns: 1fr 140px;
            gap: 15px;
            margin-top: 15px;
        }
        .chat-text {
            background: rgba(255, 255, 255, 0.02);
            border: 1px solid rgba(255, 255, 255, 0.08);
            color: #ffffff;
            border-radius: 10px;
            padding: 12px;
            font-size: 13px;
            outline: none;
            transition: all 0.2s ease;
        }
        .chat-text:focus {
            border-color: #3b82f6;
            background: rgba(255, 255, 255, 0.04);
        }
        .empty-state {
            text-align: center;
            padding: 40px;
            border: 2px dashed rgba(255, 255, 255, 0.06);
            border-radius: 16px;
            display: flex;
            flex-direction: column;
            align-items: center;
            gap: 12px;
        }
        .empty-icon {
            font-size: 40px;
            background: rgba(255, 255, 255, 0.02);
            padding: 16px;
            border-radius: 50%;
        }
        .empty-state h3 {
            font-size: 16px;
            font-weight: 700;
        }
        .empty-state p {
            font-size: 12px;
            color: #9ca3af;
            max-width: 320px;
            line-height: 1.4;
        }
        .loader-overlay {
            position: fixed;
            top: 0;
            left: 0;
            right: 0;
            bottom: 0;
            background: rgba(7, 9, 19, 0.85);
            backdrop-filter: blur(8px);
            z-index: 1000;
            display: none;
            align-items: center;
            justify-content: center;
            flex-direction: column;
            gap: 20px;
        }
        .loader-overlay.active {
            display: flex;
        }
        .spinner {
            width: 50px;
            height: 50px;
            border: 4px solid rgba(59, 130, 246, 0.1);
            border-top: 4px solid #3b82f6;
            border-radius: 50%;
            animation: spin 1s linear infinite;
        }
        .loader-text {
            font-size: 14px;
            font-weight: 600;
            color: #9ca3af;
        }
        @keyframes spin {
            0% { transform: rotate(0deg); }
            100% { transform: rotate(360deg); }
        }
        .active-tag {
            background: rgba(59, 130, 246, 0.1);
            border: 1px solid rgba(59, 130, 246, 0.25);
            color: #3b82f6;
            padding: 4px 8px;
            border-radius: 6px;
            font-size: 10px;
            font-weight: 800;
            letter-spacing: 0.5px;
        }
    </style>
</head>
<body>
    <header>
        <div class="header-logo">
            <span>🛒</span>
            <div class="header-title">
                <h1>BasketWiseAI</h1>
                <p>Personal Grocery Basket Health & Sustainability Analyst</p>
            </div>
        </div>
        <button class="refresh-btn" onclick="refreshAll()">
            <span>🔄</span> Refresh Dashboard
        </button>
    </header>

    <div class="container">
        <div class="sidebar">
            <!-- Analyze Basket -->
            <div class="card">
                <div class="card-header">
                    <h3 class="card-title">📝 New Basket</h3>
                </div>
                <p style="font-size: 12px; color: #9ca3af; margin-bottom: 12px; line-height: 1.4;">
                    Paste your grocery list below. Specify weights or portion sizes if known (e.g. "milk 1L", "yogurt 500g").
                </p>
                <textarea id="rawListInput" class="textarea-input" placeholder="e.g.&#10;milk 1L&#10;bananas&#10;Ovomaltine 400g"></textarea>
                <button class="btn btn-primary" onclick="analyzeNewBasket()">
                    🚀 Analyze Shopping List
                </button>
            </div>

            <!-- Weekly Sugar Limit -->
            <div class="card">
                <div class="card-header" style="border-bottom: 1px solid rgba(255,255,255,0.06); padding-bottom: 12px; margin-bottom: 12px;">
                    <h3 class="card-title">🍯 Weekly Sugar Target</h3>
                </div>
                <div style="display: flex; flex-direction: column; gap: 12px;">
                    <div style="display: flex; justify-content: space-between; align-items: center;">
                        <span style="font-size: 12px; color: #9ca3af; font-weight: 600;">Active limit</span>
                        <span id="currentSugarLimit" style="font-size: 20px; font-weight: 800; color: #10b981;">--</span>
                    </div>
                    <div style="display: flex; justify-content: space-between; align-items: center;">
                        <span style="font-size: 12px; color: #9ca3af; font-weight: 600;">Last adjusted</span>
                        <span id="lastAdjustedDate" style="color: #9ca3af; font-size: 13px;">--</span>
                    </div>
                    <button class="btn btn-secondary" style="font-size: 12px;" onclick="triggerCronJob()">
                        ⚡ Simulate Weekly Cron Job
                    </button>
                </div>
            </div>

            <!-- Proposal Widget -->
            <div class="card" id="sugarProposalCard" style="display: none; border-color: rgba(245, 158, 11, 0.3); background: rgba(245, 158, 11, 0.03);">
                <div class="card-header" style="border-bottom: 1px solid rgba(245, 158, 11, 0.15); padding-bottom: 10px; margin-bottom: 10px;">
                    <h3 class="card-title" style="color: #f59e0b;">📈 Sugar Reduction Step</h3>
                </div>
                <div style="display: flex; flex-direction: column; gap: 10px;">
                    <div style="display: flex; justify-content: space-between; align-items: center;">
                        <span style="font-size: 12px; color: #9ca3af; font-weight: 600;">Proposed limit</span>
                        <span id="proposedSugarLimit" style="font-size: 20px; font-weight: 800; color: #f59e0b;">--</span>
                    </div>
                    <p id="proposalReason" style="font-size: 11px; color: #d1d5db; line-height: 1.4; background: rgba(255,255,255,0.02); padding: 8px; border-radius: 6px; border: 1px solid rgba(255,255,255,0.04);"></p>
                    <div style="display: flex; gap: 10px; margin-top: 5px;">
                        <button class="btn btn-secondary" style="flex: 1; padding: 8px;" onclick="respondToProposal(false)">Decline</button>
                        <button class="btn btn-primary" style="flex: 1; padding: 8px; background: linear-gradient(135deg, #f59e0b, #d97706); box-shadow: 0 4px 10px rgba(245, 158, 11, 0.2);" onclick="respondToProposal(true)">Approve</button>
                    </div>
                </div>
            </div>
        </div>

        <div class="main-content">
            <!-- Active Baskets Header & Grid -->
            <div>
                <div style="display: flex; gap: 20px; border-bottom: 1px solid rgba(255,255,255,0.06); padding-bottom: 10px; margin-bottom: 15px;">
                    <button class="tab-btn" id="tabPending" onclick="switchTab('pending')" style="background: none; border: none; font-size: 14px; font-weight: 800; color: #3b82f6; cursor: pointer; border-bottom: 2px solid #3b82f6; padding-bottom: 8px; font-family: 'Plus Jakarta Sans', sans-serif;">
                        Pending Reviews
                    </button>
                    <button class="tab-btn" id="tabHistory" onclick="switchTab('history')" style="background: none; border: none; font-size: 14px; font-weight: 600; color: #9ca3af; cursor: pointer; padding-bottom: 8px; font-family: 'Plus Jakarta Sans', sans-serif;">
                        Purchase History
                    </button>
                </div>
                <div class="baskets-list" id="basketsList">
                    <!-- Loaded dynamically -->
                </div>
            </div>

            <!-- Workspace Details -->
            <div id="activeWorkspace" style="display: none;">
                <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid rgba(255,255,255,0.06); padding-bottom: 15px; margin-bottom: 20px;">
                    <div>
                        <h2 class="section-title" id="workspaceTitle" style="font-size: 20px;">Basket Review</h2>
                        <p id="workspaceSessionId" style="font-size: 12px; color: #6b7280; font-weight: 600; font-family: monospace;"></p>
                    </div>
                    <span class="active-tag">IN REVIEW</span>
                </div>

                <div class="active-workspace">
                    <!-- report summary bubble -->
                    <div class="report-bubble">
                        <div class="report-avatar">🤖</div>
                        <div>
                            <h4 style="font-size: 13px; font-weight: 800; color: #3b82f6; margin-bottom: 4px;">Health & Sustainability Assistant</h4>
                            <p class="report-text" id="reportText">Reviewing basket...</p>
                        </div>
                    </div>

                    <!-- Targets Gauges -->
                    <div class="metrics-grid" id="metricsGrid">
                        <!-- Loaded dynamically -->
                    </div>

                    <!-- Warnings List -->
                    <div id="warningsListContainer" style="display: none;">
                        <h3 style="font-size: 13px; font-weight: 800; color: #9ca3af; margin-bottom: 10px;">Alerts & Flags</h3>
                        <div id="warningsList"></div>
                    </div>

                    <!-- Cart table -->
                    <div class="card" style="padding: 20px;">
                        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 15px;">
                            <h3 class="card-title">🛒 Basket Items</h3>
                            <button id="applyCartEditsBtn" class="btn btn-secondary" style="width: auto; padding: 6px 12px; font-size: 11px;" onclick="applyDirectCartEdits()">
                                Apply Cart Edits
                            </button>
                        </div>
                        <div class="cart-table-wrapper">
                            <table class="cart-table">
                                <thead>
                                    <tr>
                                        <th>Product Name</th>
                                        <th>Source</th>
                                        <th style="width: 140px;">Quantity</th>
                                        <th>Sugar (g)</th>
                                        <th>Salt (g)</th>
                                        <th>Eco Score</th>
                                        <th style="width: 60px; text-align: center;">Delete</th>
                                    </tr>
                                </thead>
                                <tbody id="cartTableBody">
                                    <!-- Loaded dynamically -->
                                </tbody>
                            </table>
                        </div>
                    </div>

                    <!-- Chat modifications -->
                    <div id="chatCommandCard" class="card" style="padding: 20px;">
                        <h3 class="card-title">💬 Chat Modifications</h3>
                        <p style="font-size: 11px; color: #9ca3af; margin-top: 4px; line-height: 1.4;">
                            Ask the assistant to add or remove products using natural language (e.g. "actually, remove ovomaltine and add 2 apples").
                        </p>
                        <div class="chat-input-wrapper">
                            <input type="text" id="chatMessage" class="chat-text" placeholder="Type instructions here..." onkeydown="if(event.key === 'Enter') sendChatCommand()">
                            <button class="btn btn-secondary" onclick="sendChatCommand()">
                                Send Instruction
                            </button>
                        </div>
                    </div>

                    <!-- Approve/Decline actions -->
                    <div id="workspaceActionRow" style="display: grid; grid-template-columns: 1fr 1fr; gap: 20px; margin-top: 10px;">
                        <button class="btn btn-reject" style="padding: 16px; font-size: 14px;" onclick="resolveBasket(false)">
                            ❌ Decline & Clear Basket
                        </button>
                        <button class="btn btn-primary" style="padding: 16px; font-size: 14px;" onclick="resolveBasket(true)">
                            ✅ Approve & Finalize Purchase
                        </button>
                    </div>
                </div>
            </div>
        </div>
    </div>

    <!-- Loader -->
    <div class="loader-overlay" id="loaderOverlay">
        <div class="spinner"></div>
        <div class="loader-text" id="loaderText">Running compliance review...</div>
    </div>

    <script>
        function getEcoBadge(score) {
            if (score >= 80) return `<span class="badge badge-eco-excellent">🍃 A (${score})</span>`;
            if (score >= 50) return `<span class="badge badge-eco-good">B (${score})</span>`;
            if (score >= 30) return `<span class="badge badge-eco-fair">C (${score})</span>`;
            return `<span class="badge badge-eco-poor">D (${score})</span>`;
        }

        let pendingBaskets = [];
        let historyBaskets = [];
        let activeSessionId = null;
        let activeSessionData = null;
        let activeTab = 'pending'; // 'pending' or 'history'

        async function switchTab(tab) {
            activeTab = tab;
            activeSessionId = null;
            activeSessionData = null;
            document.getElementById("activeWorkspace").style.display = "none";

            const btnPending = document.getElementById("tabPending");
            const btnHistory = document.getElementById("tabHistory");

            if (tab === 'pending') {
                btnPending.style.color = "#3b82f6";
                btnPending.style.borderBottom = "2px solid #3b82f6";
                btnPending.style.fontWeight = "800";

                btnHistory.style.color = "#9ca3af";
                btnHistory.style.borderBottom = "none";
                btnHistory.style.fontWeight = "600";

                await loadPending();
            } else {
                btnHistory.style.color = "#3b82f6";
                btnHistory.style.borderBottom = "2px solid #3b82f6";
                btnHistory.style.fontWeight = "800";

                btnPending.style.color = "#9ca3af";
                btnPending.style.borderBottom = "none";
                btnPending.style.fontWeight = "600";

                await loadHistory();
            }
        }

        async function loadPending() {
            if (activeTab !== 'pending') return;
            const listContainer = document.getElementById("basketsList");
            listContainer.innerHTML = `
                <div class="empty-state" style="grid-column: 1 / -1; border: none; padding: 20px;">
                    <div class="spinner" style="width: 24px; height: 24px;"></div>
                    <p>Loading sessions...</p>
                </div>
            `;

            try {
                const response = await fetch("/api/pending");
                pendingBaskets = await response.json();

                listContainer.innerHTML = "";

                if (pendingBaskets.length === 0) {
                    listContainer.innerHTML = `
                        <div class="empty-state" style="grid-column: 1 / -1; width: 100%;">
                            <span class="empty-icon">📂</span>
                            <h3>No Pending Baskets</h3>
                            <p>Paste a raw list in the sidebar to start a new analysis session!</p>
                        </div>
                    `;
                    document.getElementById("activeWorkspace").style.display = "none";
                    activeSessionId = null;
                    return;
                }

                pendingBaskets.forEach(item => {
                    const card = document.createElement("div");
                    card.className = "card basket-card";
                    if (activeSessionId === item.session_id) {
                        card.style.borderColor = "#3b82f6";
                        card.style.background = "rgba(59, 130, 246, 0.05)";
                    }

                    const time = new Date(item.timestamp).toLocaleTimeString([], {hour: '2-digit', minute:'2-digit'});
                    const itemsCount = item.evaluation?.products?.length || 0;
                    const totalSugar = item.evaluation?.metrics?.find(m => m.category === 'sugar')?.total_g || 0.0;

                    card.innerHTML = `
                        <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 8px;">
                            <span class="basket-id">${item.session_id}</span>
                            <span class="basket-date">${time}</span>
                        </div>
                        <p style="font-size: 13px; color: #d1d5db; margin-bottom: 6px;"><b>${itemsCount} products</b> in basket</p>
                        <p style="font-size: 12px; color: #9ca3af;">Sugar content: <b style="color: ${totalSugar > 250 ? '#ef4444' : '#10b981'}">${totalSugar}g</b></p>
                    `;
                    card.onclick = () => selectBasket(item.session_id);
                    listContainer.appendChild(card);
                });

                // Auto-select if none selected
                if (!activeSessionId && pendingBaskets.length > 0) {
                    selectBasket(pendingBaskets[0].session_id);
                } else if (activeSessionId) {
                    const updated = pendingBaskets.find(b => b.session_id === activeSessionId);
                    if (updated) {
                        activeSessionData = updated;
                        renderWorkspace();
                    } else {
                        selectBasket(pendingBaskets[0].session_id);
                    }
                }

            } catch (err) {
                console.error("Error loading pending approvals:", err);
            }
        }

        async function loadHistory() {
            if (activeTab !== 'history') return;
            const listContainer = document.getElementById("basketsList");
            listContainer.innerHTML = `
                <div class="empty-state" style="grid-column: 1 / -1; border: none; padding: 20px;">
                    <div class="spinner" style="width: 24px; height: 24px;"></div>
                    <p>Loading history...</p>
                </div>
            `;

            try {
                const response = await fetch("/api/history");
                historyBaskets = await response.json();

                listContainer.innerHTML = "";

                if (historyBaskets.length === 0) {
                    listContainer.innerHTML = `
                        <div class="empty-state" style="grid-column: 1 / -1; width: 100%;">
                            <span class="empty-icon">📂</span>
                            <h3>No Past Purchases</h3>
                            <p>Approve a pending basket to see it in your history!</p>
                        </div>
                    `;
                    document.getElementById("activeWorkspace").style.display = "none";
                    activeSessionId = null;
                    return;
                }

                historyBaskets.forEach(item => {
                    const card = document.createElement("div");
                    card.className = "card basket-card";
                    if (activeSessionId === item.session_id) {
                        card.style.borderColor = "#3b82f6";
                        card.style.background = "rgba(59, 130, 246, 0.05)";
                    }

                    const time = item.timestamp ? new Date(item.timestamp * 1000).toLocaleString() : "Unknown date";
                    const itemsCount = item.evaluation?.products?.length || 0;
                    const totalSugar = item.evaluation?.metrics?.find(m => m.category === 'sugar')?.total_g || 0.0;

                    const isApproved = item.status === "approved";
                    const statusBadge = isApproved
                        ? `<span class="badge" style="background: rgba(16, 185, 129, 0.15); color: #10b981; border: 1px solid rgba(16, 185, 129, 0.3);">APPROVED</span>`
                        : `<span class="badge" style="background: rgba(239, 68, 68, 0.15); color: #ef4444; border: 1px solid rgba(239, 68, 68, 0.3);">DECLINED</span>`;

                    card.innerHTML = `
                        <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 8px;">
                            <span class="basket-id">${item.session_id}</span>
                            ${statusBadge}
                        </div>
                        <p style="font-size: 11px; color: #9ca3af; margin-bottom: 6px;">${time}</p>
                        <p style="font-size: 13px; color: #d1d5db; margin-bottom: 6px;"><b>${itemsCount} products</b></p>
                        <p style="font-size: 12px; color: #9ca3af;">Sugar content: <b>${totalSugar}g</b></p>
                    `;
                    card.onclick = () => selectHistoryBasket(item.session_id);
                    listContainer.appendChild(card);
                });

                // Auto-select if none selected
                if (!activeSessionId && historyBaskets.length > 0) {
                    selectHistoryBasket(historyBaskets[0].session_id);
                } else if (activeSessionId) {
                    const updated = historyBaskets.find(b => b.session_id === activeSessionId);
                    if (updated) {
                        activeSessionData = { ...updated, is_history: true };
                        renderWorkspace();
                    } else {
                        selectHistoryBasket(historyBaskets[0].session_id);
                    }
                }

            } catch (err) {
                console.error("Error loading history:", err);
            }
        }

        function selectBasket(sessionId) {
            activeSessionId = sessionId;
            activeSessionData = pendingBaskets.find(b => b.session_id === sessionId);
            if (activeSessionData) {
                activeSessionData.is_history = false;
            }

            const listCards = document.getElementById("basketsList").children;
            for (let card of listCards) {
                const idSpan = card.querySelector(".basket-id");
                if (idSpan && idSpan.innerText === sessionId) {
                    card.style.borderColor = "#3b82f6";
                    card.style.background = "rgba(59, 130, 246, 0.05)";
                } else {
                    card.style.borderColor = "rgba(255,255,255,0.06)";
                    card.style.background = "none";
                }
            }

            renderWorkspace();
        }

        function selectHistoryBasket(sessionId) {
            activeSessionId = sessionId;
            const data = historyBaskets.find(b => b.session_id === sessionId);
            if (data) {
                activeSessionData = { ...data, is_history: true };
            }

            const listCards = document.getElementById("basketsList").children;
            for (let card of listCards) {
                const idSpan = card.querySelector(".basket-id");
                if (idSpan && idSpan.innerText === sessionId) {
                    card.style.borderColor = "#3b82f6";
                    card.style.background = "rgba(59, 130, 246, 0.05)";
                } else {
                    card.style.borderColor = "rgba(255,255,255,0.06)";
                    card.style.background = "none";
                }
            }

            renderWorkspace();
        }

        function renderWorkspace() {
            if (!activeSessionData) return;

            document.getElementById("activeWorkspace").style.display = "block";
            document.getElementById("workspaceSessionId").innerText = `Session ID: ${activeSessionData.session_id}`;
            document.getElementById("reportText").innerText = activeSessionData.human_report || "Reviewing basket...";

            const isHistory = !!activeSessionData.is_history;

            // Update workspace header tag
            const tagSpan = document.querySelector(".active-tag");
            if (isHistory) {
                const isApproved = activeSessionData.status === "approved";
                tagSpan.innerText = isApproved ? "COMPLETED: APPROVED" : "COMPLETED: DECLINED";
                tagSpan.style.background = isApproved ? "rgba(16, 185, 129, 0.1)" : "rgba(239, 68, 68, 0.1)";
                tagSpan.style.borderColor = isApproved ? "rgba(16, 185, 129, 0.25)" : "rgba(239, 68, 68, 0.25)";
                tagSpan.style.color = isApproved ? "#10b981" : "#ef4444";
            } else {
                tagSpan.innerText = "IN REVIEW";
                tagSpan.style.background = "rgba(59, 130, 246, 0.1)";
                tagSpan.style.borderColor = "rgba(59, 130, 246, 0.25)";
                tagSpan.style.color = "#3b82f6";
            }

            // Hide action cards and buttons in history view
            document.getElementById("applyCartEditsBtn").style.display = isHistory ? "none" : "block";
            document.getElementById("chatCommandCard").style.display = isHistory ? "none" : "block";
            document.getElementById("workspaceActionRow").style.display = isHistory ? "none" : "grid";

            // Render Metrics Grid
            const metricsContainer = document.getElementById("metricsGrid");
            metricsContainer.innerHTML = "";

            const metrics = activeSessionData.evaluation?.metrics || [];
            const gaugeRadius = 45;
            const gaugeCircumference = 2 * Math.PI * gaugeRadius;

            // Loop through all metrics dynamically and render circular gauges for basket targets only
            metrics.forEach(metric => {
                const title = `WEEKLY ${metric.category.toUpperCase()}`;
                const card = document.createElement("div");
                card.className = "metric-card";

                if (metric.limit_g !== null && metric.limit_g !== undefined) {
                    const exceeded = metric.exceeded;
                    const pct = Math.min((metric.total_g / metric.limit_g) * 100, 100);
                    const color = exceeded ? '#ef4444' : (pct > 75 ? '#f59e0b' : '#10b981');
                    const dashOffset = gaugeCircumference - (pct / 100) * gaugeCircumference;
                    card.innerHTML = `
                        <span class="metric-title">${title}</span>
                        <div class="gauge-container">
                            <svg width="110" height="110" viewBox="0 0 110 110">
                                <circle class="gauge-track" cx="55" cy="55" r="${gaugeRadius}"></circle>
                                <circle class="gauge-fill" cx="55" cy="55" r="${gaugeRadius}"
                                    stroke="${color}"
                                    stroke-dasharray="${gaugeCircumference}"
                                    stroke-dashoffset="${dashOffset}"></circle>
                            </svg>
                            <div class="gauge-label">
                                <span class="gauge-pct" style="color: ${color}">${Math.round(pct)}%</span>
                                <span class="gauge-detail">${metric.total_g}g / ${metric.limit_g}g</span>
                            </div>
                        </div>
                    `;
                    metricsContainer.appendChild(card);
                }
            });

            // Eco Rating Card
            const avgEco = activeSessionData.evaluation?.average_eco_score || 0;
            const ecoCard = document.createElement("div");
            ecoCard.className = "metric-card";
            ecoCard.innerHTML = `
                <span class="metric-title">AVERAGE ECO SCORE</span>
                <span class="metric-val">${getEcoBadge(avgEco)}</span>
                <p style="font-size: 10px; color: #9ca3af; margin-top: 8px;">Calculated using labels, packaging, origin</p>
            `;
            metricsContainer.appendChild(ecoCard);

            // Render Warnings Lists
            const warnContainer = document.getElementById("warningsListContainer");
            const warnList = document.getElementById("warningsList");
            warnList.innerHTML = "";

            const avoidFlags = activeSessionData.evaluation?.avoid_flags || [];
            const warnFlags = activeSessionData.evaluation?.warn_flags || [];

            const allFlags = [...avoidFlags, ...warnFlags];

            if (allFlags.length > 0) {
                warnContainer.style.display = "block";
                allFlags.forEach(msg => {
                    const pill = document.createElement("div");
                    pill.className = "warning-pill";
                    const isAvoid = msg.includes("AVOID:");
                    pill.style.background = isAvoid ? "rgba(239, 68, 68, 0.12)" : "rgba(245, 158, 11, 0.12)";
                    pill.style.borderColor = isAvoid ? "rgba(239, 68, 68, 0.25)" : "rgba(245, 158, 11, 0.25)";
                    pill.style.color = isAvoid ? "#f87171" : "#fbbf24";
                    pill.innerHTML = `<span>${isAvoid ? '⚠️' : '🔔'}</span> ${msg}`;
                    warnList.appendChild(pill);
                });
            } else {
                warnContainer.style.display = "none";
            }

            // Render Cart Table Body
            const tbody = document.getElementById("cartTableBody");
            tbody.innerHTML = "";

            const products = activeSessionData.evaluation?.products || [];
            products.forEach((prod, index) => {
                const tr = document.createElement("tr");
                const disableAttr = isHistory ? "disabled" : "";
                const deleteAction = isHistory
                    ? `<button class="trash-btn" style="opacity: 0.15; cursor: not-allowed;" disabled>🗑️</button>`
                    : `<button class="trash-btn" onclick="deleteCartRow(${index})">🗑️</button>`;

                tr.innerHTML = `
                    <td style="font-weight: 700; color: #ffffff;">${prod.name}</td>
                    <td><span style="font-size: 11px; color: #9ca3af; background: rgba(255,255,255,0.03); padding: 4px 8px; border-radius: 4px;">${prod.source}</span></td>
                    <td>
                        <div style="display: flex; align-items: center; gap: 6px;">
                            <input type="number" step="any" class="qty-input" value="${prod.quantity || ''}" placeholder="null" id="qty-${index}" onchange="applyDirectCartEdits()" onkeydown="if(event.key === 'Enter') applyDirectCartEdits()" ${disableAttr}>
                            <span style="color: #9ca3af; font-size: 11px;">${prod.quantity_unit || ''}</span>
                        </div>
                    </td>
                    <td>${prod.calculated_sugar_g}g</td>
                    <td>${prod.calculated_salt_g}g</td>
                    <td>${getEcoBadge(prod.eco_score)}</td>
                    <td style="text-align: center;">
                        ${deleteAction}
                    </td>
                `;
                tbody.appendChild(tr);
            });
        }

        async function analyzeNewBasket() {
            const rawList = document.getElementById("rawListInput").value.trim();
            if (!rawList) {
                alert("Please paste or type a shopping list first.");
                return;
            }

            const overlay = document.getElementById("loaderOverlay");
            const loaderText = document.getElementById("loaderText");
            loaderText.innerText = "Analyzing grocery list (running LLM parse & catalogs retrieval)...";
            overlay.classList.add("active");

            try {
                const response = await fetch("/api/analyze", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ text: rawList })
                });

                if (!response.ok) {
                    throw new Error(await response.text());
                }

                const result = await response.json();
                document.getElementById("rawListInput").value = "";
                overlay.classList.remove("active");

                // Force switch tab focus to Pending Reviews tab
                activeTab = 'pending';
                const btnPending = document.getElementById("tabPending");
                const btnHistory = document.getElementById("tabHistory");
                btnPending.style.color = "#3b82f6";
                btnPending.style.borderBottom = "2px solid #3b82f6";
                btnPending.style.fontWeight = "800";
                btnHistory.style.color = "#9ca3af";
                btnHistory.style.borderBottom = "none";
                btnHistory.style.fontWeight = "600";

                activeSessionId = result.session_id;
                await loadPending();

            } catch (err) {
                overlay.classList.remove("active");
                alert("Analysis failed: " + err.message);
            }
        }

        async function deleteCartRow(index) {
            if (!activeSessionData) return;

            // Re-construct the list of items excluding this index
            const originalProducts = activeSessionData.evaluation.products;
            const updatedProductsList = [];

            originalProducts.forEach((p, idx) => {
                if (idx !== index) {
                    // Re-bind input quantity from table input field
                    const qtyField = document.getElementById(`qty-${idx}`);
                    const parsedQty = qtyField && qtyField.value ? parseFloat(qtyField.value) : null;

                    updatedProductsList.push({
                        raw_name: p.name,
                        normalized_query: p.name.toLowerCase(),
                        quantity: parsedQty,
                        quantity_unit: p.quantity_unit === "pcs" ? null : p.quantity_unit
                    });
                }
            });

            submitDirectUpdate(updatedProductsList);
        }

        async function applyDirectCartEdits() {
            if (!activeSessionData) return;

            const originalProducts = activeSessionData.evaluation.products;
            const updatedProductsList = [];

            originalProducts.forEach((p, idx) => {
                const qtyField = document.getElementById(`qty-${idx}`);
                const parsedQty = qtyField && qtyField.value ? parseFloat(qtyField.value) : null;

                updatedProductsList.push({
                    raw_name: p.name,
                    normalized_query: p.name.toLowerCase(),
                    quantity: parsedQty,
                    quantity_unit: p.quantity_unit === "pcs" ? null : p.quantity_unit
                });
            });

            submitDirectUpdate(updatedProductsList);
        }

        async function submitDirectUpdate(productsList) {
            const overlay = document.getElementById("loaderOverlay");
            const loaderText = document.getElementById("loaderText");
            loaderText.innerText = "Applying changes (re-evaluating rules)...";
            overlay.classList.add("active");

            try {
                const response = await fetch(`/api/action/${activeSessionId}`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        action: "modify",
                        updated_basket: {
                            products: productsList
                        },
                        interrupt_id: activeSessionData.interrupt_id || "decision"
                    })
                });

                if (!response.ok) {
                    throw new Error(await response.text());
                }

                overlay.classList.remove("active");
                await loadPending();

            } catch (err) {
                overlay.classList.remove("active");
                alert("Modification failed: " + err.message);
            }
        }

        async function sendChatCommand() {
            const cmd = document.getElementById("chatMessage").value.trim();
            if (!cmd || !activeSessionId) return;

            const overlay = document.getElementById("loaderOverlay");
            const loaderText = document.getElementById("loaderText");
            loaderText.innerText = "Parsing change request (updating shopping list)...";
            overlay.classList.add("active");

            try {
                const response = await fetch(`/api/action/${activeSessionId}`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        action: "modify",
                        modification_text: cmd,
                        interrupt_id: activeSessionData.interrupt_id || "decision"
                    })
                });

                if (!response.ok) {
                    throw new Error(await response.text());
                }

                document.getElementById("chatMessage").value = "";
                overlay.classList.remove("active");
                await loadPending();

            } catch (err) {
                overlay.classList.remove("active");
                alert("Chat modification failed: " + err.message);
            }
        }

        async function resolveBasket(approved) {
            if (!activeSessionId) return;

            const overlay = document.getElementById("loaderOverlay");
            const loaderText = document.getElementById("loaderText");
            loaderText.innerText = approved ? "Finalizing purchase decision..." : "Declining grocery basket...";
            overlay.classList.add("active");

            try {
                const response = await fetch(`/api/action/${activeSessionId}`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        action: approved ? "approve" : "decline",
                        interrupt_id: activeSessionData.interrupt_id || "decision"
                    })
                });

                if (!response.ok) {
                    throw new Error(await response.text());
                }

                overlay.classList.remove("active");

                // Clear selection
                activeSessionId = null;
                activeSessionData = null;

                await loadPending();

            } catch (err) {
                overlay.classList.remove("active");
                alert("Action failed: " + err.message);
            }
        }

        async function loadSugarLimit() {
            try {
                const response = await fetch("/api/sugar-limit/state");
                const data = await response.json();

                document.getElementById("currentSugarLimit").innerText = `${data.current_weekly_limit_g}g`;

                const lastAdj = (data.last_adjusted_at && data.last_adjusted_at !== "Never") ? new Date(data.last_adjusted_at).toLocaleDateString() : "Never";
                document.getElementById("lastAdjustedDate").innerText = lastAdj;

                const propCard = document.getElementById("sugarProposalCard");
                if (data.pending_proposal && data.pending_proposal.status === "pending") {
                    propCard.style.display = "block";
                    document.getElementById("proposedSugarLimit").innerText = `${data.pending_proposal.proposed_weekly_limit_g}g`;
                    document.getElementById("proposalReason").innerText = `Reason: ${data.pending_proposal.reason}`;
                } else {
                    propCard.style.display = "none";
                }
            } catch (err) {
                console.error("Error loading sugar limit state:", err);
            }
        }

        async function triggerCronJob() {
            const overlay = document.getElementById("loaderOverlay");
            const loaderText = document.getElementById("loaderText");
            loaderText.innerText = "Simulating weekly cron job...";
            overlay.classList.add("active");

            try {
                const response = await fetch("/api/cron/adjust-limit", { method: "POST" });
                if (!response.ok) {
                    throw new Error(await response.text());
                }
                overlay.classList.remove("active");
                await loadSugarLimit();
            } catch (err) {
                overlay.classList.remove("active");
                alert("Cron simulation failed: " + err.message);
            }
        }

        async function respondToProposal(approved) {
            const overlay = document.getElementById("loaderOverlay");
            const loaderText = document.getElementById("loaderText");
            loaderText.innerText = approved ? "Approving proposal..." : "Declining proposal...";
            overlay.classList.add("active");

            try {
                const response = await fetch("/api/sugar-limit/respond", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ approved })
                });
                if (!response.ok) {
                    throw new Error(await response.text());
                }
                overlay.classList.remove("active");
                await loadSugarLimit();
            } catch (err) {
                overlay.classList.remove("active");
                alert("Action failed: " + err.message);
            }
        }

        function refreshAll() {
            loadPending();
            loadSugarLimit();
        }

        window.onload = refreshAll;
    </script>
</body>
</html>
"""

@app.get("/", response_class=HTMLResponse)
async def serve_dashboard():
    """Serves the dashboard HTML interface."""
    return HTMLResponse(content=DASHBOARD_HTML)

@app.get("/api/pending")
async def get_pending():
    """Queries session histories and lists unresolved human-in-the-loop interrupts."""
    if LOCAL_TESTING:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(f"{AGENT_RUN_SERVICE_URL}/api/pending")
                if response.status_code != 200:
                    raise HTTPException(status_code=response.status_code, detail=response.text)
                return response.json()
        except Exception as e:
            logger.exception("Error fetching pending local sessions: %s", e)
            raise HTTPException(status_code=500, detail=str(e))

    try:
        # Enumerate all sessions using the Vertex AI Session Service
        list_response = await session_service.list_sessions(app_name="basketwise_ai")

        pending_list = []

        for session in list_response.sessions:
            # Retrieve the full session history to inspect events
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

        # Sort pending items by timestamp so oldest is shown first
        pending_list.sort(key=lambda x: x["timestamp"])
        return pending_list

    except Exception as e:
        logger.exception("Error loading pending approvals: %s", e)
        raise HTTPException(status_code=500, detail=str(e)) from e

@app.post("/api/action/{session_id}")
async def submit_action(session_id: str, action: ActionRequest):
    """Resumes the paused Agent Runtime session with an approval/modify/decline decision."""
    if LOCAL_TESTING:
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                payload = {
                    "session_id": session_id,
                    "action": action.action,
                }
                if action.modification_text:
                    payload["modification_text"] = action.modification_text
                if action.updated_basket:
                    payload["updated_basket"] = action.updated_basket

                response = await client.post(f"{AGENT_RUN_SERVICE_URL}/resume", json=payload)
                if response.status_code != 200:
                    raise HTTPException(status_code=response.status_code, detail=response.text)
                return {"status": "success"}
        except Exception as e:
            logger.exception("Error executing local action: %s", e)
            raise HTTPException(status_code=500, detail=str(e))

    try:
        # Build the response payload matching HumanBasketDecision
        response_payload = {"action": action.action}
        if action.modification_text:
            response_payload["modification_text"] = action.modification_text
        if action.updated_basket:
            response_payload["updated_basket"] = action.updated_basket

        # Construct the resumption payload structure exactly as expected by ADK
        resume_payload = {
            "role": "user",
            "parts": [
                {
                    "function_response": {
                        "id": action.interrupt_id,
                        "name": "adk_request_input",
                        "response": response_payload
                    }
                }
            ]
        }

        # Retrieve GCP credentials and refresh token
        credentials, _ = default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        auth_req = google.auth.transport.requests.Request()
        credentials.refresh(auth_req)

        headers = {
            "Authorization": f"Bearer {credentials.token}",
            "Content-Type": "application/json"
        }

        stream_url = f"https://{gcp_location}-aiplatform.googleapis.com/v1/{AGENT_RUNTIME_ID}:streamQuery"

        input_payload = {
            "user_id": action.user_id,
            "session_id": session_id,
            "message": resume_payload,
        }

        payload = {
            "class_method": "async_stream_query",
            "input": input_payload,
        }

        logger.info(f"Resuming session: {session_id} with action={action.action} via HTTP streamQuery")

        async with httpx.AsyncClient(timeout=120.0) as http_client:
            async with http_client.stream("POST", stream_url, json=payload, headers=headers) as response:
                if response.status_code != 200:
                    response_text = await response.aread()
                    raise RuntimeError(f"HTTP {response.status_code} error from Agent Runtime: {response_text.decode('utf-8')}")

                # Read stream lines to force execution
                async for _line in response.aiter_lines():
                    pass

        return {"status": "success"}

    except Exception as e:
        logger.exception("Error executing action: %s", e)
        raise HTTPException(status_code=500, detail=str(e)) from e

@app.post("/api/analyze")
async def start_analysis(request: AnalyzeRequest):
    """Triggers a new grocery basket analysis session in the background."""
    if LOCAL_TESTING:
        try:
            # We trigger the run_service directly on port 8080
            pubsub_payload = {
                "subscription": "projects/local/subscriptions/dashboard-trigger",
                "message": {
                    "data": request.text,
                    "messageId": f"local-{uuid.uuid4().hex[:6]}"
                }
            }
            async with httpx.AsyncClient(timeout=120.0) as client:
                response = await client.post(f"{AGENT_RUN_SERVICE_URL}/", json=pubsub_payload)
                if response.status_code != 200:
                    raise HTTPException(status_code=response.status_code, detail=response.text)
                res_data = response.json()
                return {"status": "success", "session_id": res_data.get("session_id")}
        except Exception as e:
            logger.exception("Error starting local analysis: %s", e)
            raise HTTPException(status_code=500, detail=str(e))

    try:
        session_id = f"basket-{uuid.uuid4().hex[:8]}"

        # Initialize session in session service
        await session_service.create_session(
            app_name="basketwise_ai",
            user_id=request.user_id,
            session_id=session_id
        )

        # Build first input message payload
        input_payload = {
            "text": request.text
        }
        user_message = {
            "role": "user",
            "parts": [
                {
                    "text": json.dumps(input_payload)
                }
            ]
        }

        # Retrieve GCP credentials and refresh token
        credentials, _ = default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        auth_req = google.auth.transport.requests.Request()
        credentials.refresh(auth_req)

        headers = {
            "Authorization": f"Bearer {credentials.token}",
            "Content-Type": "application/json"
        }

        stream_url = f"https://{gcp_location}-aiplatform.googleapis.com/v1/{AGENT_RUNTIME_ID}:streamQuery"

        payload = {
            "class_method": "async_stream_query",
            "input": {
                "user_id": request.user_id,
                "session_id": session_id,
                "message": user_message,
            }
        }

        logger.info(f"Triggering new basket analysis session: {session_id} via HTTP streamQuery")

        async with httpx.AsyncClient(timeout=120.0) as http_client:
            async with http_client.stream("POST", stream_url, json=payload, headers=headers) as response:
                if response.status_code != 200:
                    response_text = await response.aread()
                    raise RuntimeError(f"HTTP {response.status_code} error from Agent Runtime: {response_text.decode('utf-8')}")
                async for _line in response.aiter_lines():
                    pass

        return {"status": "success", "session_id": session_id}

    except Exception as e:
        logger.exception("Error starting analysis: %s", e)
        raise HTTPException(status_code=500, detail=str(e))

class SugarLimitResponse(BaseModel):
    approved: bool

@app.get("/api/sugar-limit/state")
async def get_sugar_limit_state():
    """Proxies GET request to the Agent Server to retrieve current sugar limit state."""
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(f"{AGENT_SERVICE_URL}/api/sugar-limit/state")
            if response.status_code != 200:
                raise HTTPException(status_code=response.status_code, detail=response.text)
            return response.json()
    except Exception as e:
        logger.exception("Error proxying get_sugar_limit_state: %s", e)
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/cron/adjust-limit")
async def cron_adjust_limit():
    """Proxies POST request to the Agent Server to simulate the weekly cron job."""
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(f"{AGENT_SERVICE_URL}/api/cron/adjust-limit")
            if response.status_code != 200:
                raise HTTPException(status_code=response.status_code, detail=response.text)
            return response.json()
    except Exception as e:
        logger.exception("Error proxying cron_adjust_limit: %s", e)
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/sugar-limit/respond")
async def respond_to_proposal(action: SugarLimitResponse):
    """Proxies POST request to the Agent Server to submit approval/decline decision."""
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                f"{AGENT_SERVICE_URL}/api/sugar-limit/respond",
                json=action.model_dump()
            )
            if response.status_code != 200:
                raise HTTPException(status_code=response.status_code, detail=response.text)
            return response.json()
    except Exception as e:
        logger.exception("Error proxying respond_to_proposal: %s", e)
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/history")
async def get_history():
    """Queries completed sessions and returns purchase history."""
    if LOCAL_TESTING:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(f"{AGENT_RUN_SERVICE_URL}/api/history")
                if response.status_code != 200:
                    raise HTTPException(status_code=response.status_code, detail=response.text)
                return response.json()
        except Exception as e:
            logger.exception("Error proxying history: %s", e)
            raise HTTPException(status_code=500, detail=str(e))

    try:
        # Enumerate all sessions using the Vertex AI Session Service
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
                out = event.output
                if out and isinstance(out, dict) and "status" in out and "evaluation" in out:
                    final_outcome = out
                    last_timestamp = event.timestamp
                    break

            if final_outcome:
                history_list.append({
                    "session_id": session.id,
                    "user_id": session.user_id,
                    "status": final_outcome.get("status"),
                    "human_report": final_outcome.get("human_report"),
                    "evaluation": final_outcome.get("evaluation"),
                    "timestamp": last_timestamp
                })

        history_list.sort(key=lambda x: x["timestamp"] or 0, reverse=True)
        return history_list

    except Exception as e:
        logger.exception("Error loading session history: %s", e)
        raise HTTPException(status_code=500, detail=str(e)) from e

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8001)
