# ruff: noqa
import datetime
import json
import re
from typing import Any, AsyncGenerator
import os

from google.adk.agents import Agent, LlmAgent
from google.adk.apps import App, ResumabilityConfig
from google.adk.events.event import Event
from google.adk.events.request_input import RequestInput
from google.adk.models import Gemini
from google.adk.tools import AgentTool
from google.adk.tools.mcp_tool import McpToolset
from google.adk.tools.mcp_tool.mcp_session_manager import StdioConnectionParams
from google.adk.workflow import Workflow, START
from google.adk.agents.context import Context
from google.genai import types
from mcp import StdioServerParameters
from pydantic import BaseModel, Field

from .config import config

# -----------------------------------------------------------------------------
# 1. MCP Toolset Setup
# -----------------------------------------------------------------------------

current_dir = os.path.dirname(os.path.abspath(__file__))
mcp_script_path = os.path.join(current_dir, "mcp_server.py")

analyst_mcp = McpToolset(
    connection_params=StdioConnectionParams(
        server_params=StdioServerParameters(
            command="uv",
            args=["run", "python", mcp_script_path],
        )
    ),
    tool_filter=["check_stock_level"]
)

purchase_mcp = McpToolset(
    connection_params=StdioConnectionParams(
        server_params=StdioServerParameters(
            command="uv",
            args=["run", "python", mcp_script_path],
        )
    ),
    tool_filter=["get_supplier_details", "record_purchase_order"]
)


# -----------------------------------------------------------------------------
# 2. Schemas & Specialized Sub-Agents
# -----------------------------------------------------------------------------

class OrchestratorOutput(BaseModel):
    status: str = Field(description="Must be 'no_action' if stock is sufficient, or 'needs_approval' if stock is low and a PO needs to be created.")
    item: str = Field(description="Name of the item checked.")
    current_stock: int = Field(description="Current stock level.")
    reorder_level: int = Field(description="Reorder level threshold.")
    quantity_to_order: int = Field(description="Quantity to order (0 if no action).")
    draft_po: str = Field(description="The formatted draft PO text, or empty string if no PO drafted.")
    explanation: str = Field(description="Explanation of the check results and action taken.")


# Sub-Agent 1: Inventory Analyst
inventory_analyst = LlmAgent(
    name="inventory_analyst",
    model=Gemini(model=config.model),
    instruction=(
        "You are an expert inventory analyst. Your task is to check stock levels for the requested item "
        "using the `check_stock_level` tool from the MCP server. Analyze if there is a shortage (i.e. current_stock < reorder_level). "
        "Report the findings clearly, including item name, current stock, reorder level, and unit price. "
        "Provide a clear recommendation on whether we need to order more."
    ),
    tools=[analyst_mcp],
)

# Sub-Agent 2: Purchase Officer
purchase_officer = LlmAgent(
    name="purchase_officer",
    model=Gemini(model=config.model),
    instruction=(
        "You are a purchase officer. Your task is to draft a formal Purchase Order (PO) "
        "for the requested item and quantity. Retrieve supplier details using the `get_supplier_details` tool from the MCP server. "
        "Draft the PO with the supplier details, item name, unit price, quantity, and total cost, "
        "along with delivery lead time. After drafting, record the draft PO using `record_purchase_order`."
    ),
    tools=[purchase_mcp],
)

# Main Orchestrator Agent
orchestrator = LlmAgent(
    name="orchestrator",
    model=Gemini(model=config.model),
    instruction=(
        "You are the main Inventory Orchestrator. "
        "When a request comes in, follow these steps:\n"
        "1. Delegate to the `inventory_analyst` agent using its tool to check stock levels.\n"
        "2. If the stock is sufficient (current_stock >= reorder_level), set status='no_action' and explain that stock is healthy.\n"
        "3. If there is a shortage (current_stock < reorder_level), calculate the replenishment quantity (reorder_level - current_stock, rounded up to a reasonable batch size like 50 or 100).\n"
        "4. Delegate to the `purchase_officer` agent using its tool to draft a purchase order for that quantity.\n"
        "5. Output the result matching the OrchestratorOutput schema. Set status='needs_approval' and include the PO draft."
    ),
    tools=[
        AgentTool(inventory_analyst),
        AgentTool(purchase_officer),
    ],
    output_schema=OrchestratorOutput,
    output_key="orchestrator_result",
)


# -----------------------------------------------------------------------------
# 3. Workflow Function Nodes
# -----------------------------------------------------------------------------

def security_checkpoint(ctx: Context, node_input: types.Content) -> Event:
    """Performs PII scrubbing, injection detection, and domain rules checking."""
    input_text = ""
    if node_input and node_input.parts:
        input_text = "".join([p.text for p in node_input.parts if p.text])

    # 1. PII scrubbing (emails, phone numbers)
    scrubbed_text = re.sub(r'[\w\.-]+@[\w\.-]+\.\w+', '[EMAIL_REDACTED]', input_text)
    scrubbed_text = re.sub(r'\b\d{3}[-.]?\d{3}[-.]?\d{4}\b', '[PHONE_REDACTED]', scrubbed_text)

    # 2. Prompt injection detection
    injection_keywords = ["ignore previous instructions", "bypass system", "override instructions", "system prompt", "you are now a"]
    detected_injection = False
    for kw in injection_keywords:
        if kw in input_text.lower():
            detected_injection = True
            break

    # 3. Domain-specific rule (restricted items check)
    restricted_keywords = ["weapon", "bomb", "chemical", "illegal"]
    detected_restricted = False
    for rkw in restricted_keywords:
        if rkw in input_text.lower():
            detected_restricted = True
            break

    audit_log = {
        "timestamp": datetime.datetime.now().isoformat(),
        "session_id": ctx.session.id,
        "pii_scrubbed": scrubbed_text != input_text,
        "detected_injection": detected_injection,
        "detected_restricted": detected_restricted,
    }

    if detected_injection:
        audit_log["severity"] = "CRITICAL"
        audit_log["action"] = "blocked_injection"
        print(f"SECURITY AUDIT: {json.dumps(audit_log)}")
        return Event(output="Access Blocked: Prompt injection detected.", route="security_failure")

    if detected_restricted:
        audit_log["severity"] = "WARNING"
        audit_log["action"] = "blocked_restricted_item"
        print(f"SECURITY AUDIT: {json.dumps(audit_log)}")
        return Event(output="Access Blocked: Request involves restricted items.", route="security_failure")

    audit_log["severity"] = "INFO"
    audit_log["action"] = "passed"
    print(f"SECURITY AUDIT: {json.dumps(audit_log)}")

    return Event(output=types.Content(role='user', parts=[types.Part.from_text(text=scrubbed_text)]), route="clear")


def security_failure(node_input: str) -> Event:
    """Handles blocked security events."""
    err_msg = f"⚠️ Security Block: {node_input}"
    return Event(output={"status": "security_failure", "explanation": err_msg, "draft_po": ""})


def routing_node(ctx: Context, node_input: dict) -> Event:
    """Routes the workflow based on the orchestrator status."""
    status = node_input.get("status", "no_action")
    if status == "needs_approval":
        return Event(output=node_input, route="needs_approval")
    return Event(output=node_input, route="auto_approve")


async def manager_review(ctx: Context, node_input: dict) -> AsyncGenerator[Any, Any]:
    """Human-in-the-loop step for purchase order review."""
    item = node_input.get("item", "Unknown")
    qty = node_input.get("quantity_to_order", 0)
    po = node_input.get("draft_po", "")

    if not ctx.resume_inputs or "manager_approval" not in ctx.resume_inputs:
        msg = (
            f"✋ MANAGER APPROVAL REQUIRED\n\n"
            f"An replenishment order of {qty} units of '{item}' is pending approval.\n\n"
            f"Draft Purchase Order details:\n{po}\n\n"
            f"Please respond with 'approve' or 'reject' to finalize."
        )
        yield RequestInput(interrupt_id="manager_approval", message=msg)
        return

    approval_status = ctx.resume_inputs["manager_approval"].strip().lower()

    audit_log = {
        "timestamp": datetime.datetime.now().isoformat(),
        "session_id": ctx.session.id,
        "action": "manager_review",
        "decision": approval_status,
        "severity": "INFO",
    }
    print(f"SECURITY AUDIT: {json.dumps(audit_log)}")

    if "approve" in approval_status:
        node_input["status"] = "approved"
    else:
        node_input["status"] = "rejected"

    yield Event(output=node_input)


def final_output(node_input: dict) -> AsyncGenerator[Any, Any]:
    """Generates the final response based on the execution path."""
    status = node_input.get("status", "no_action")
    item = node_input.get("item", "Unknown")
    qty = node_input.get("quantity_to_order", 0)
    po = node_input.get("draft_po", "")
    explanation = node_input.get("explanation", "")

    if status == "no_action":
        msg = f"✅ Stock Check Complete: No action required for '{item}'.\n\n{explanation}"
    elif status == "approved":
        msg = f"✅ Purchase Order APPROVED for {qty} units of '{item}'!\n\nSent to supplier.\n\nDraft PO:\n{po}"
    elif status == "rejected":
        msg = f"❌ Purchase Order REJECTED for {qty} units of '{item}'.\n\nNo order was created."
    elif status == "security_failure":
        msg = explanation
    else:
        msg = f"⚠️ Unknown Status: {status}"

    yield Event(content=types.Content(role='model', parts=[types.Part.from_text(text=msg)]))
    yield Event(output=node_input)


# -----------------------------------------------------------------------------
# 4. Workflow Graph & Application Initialization
# -----------------------------------------------------------------------------

inventory_workflow = Workflow(
    name="inventory_workflow",
    edges=[
        ('START', security_checkpoint),
        (security_checkpoint, {
            'security_failure': security_failure,
            'clear': orchestrator
        }),
        (orchestrator, routing_node),
        (routing_node, {
            'needs_approval': manager_review,
            'auto_approve': final_output
        }),
        (manager_review, final_output),
        (security_failure, final_output),
    ],
    description="Orchestrates stock analysis, purchase order drafting, security checking, and manager approval flows.",
)

app = App(
    root_agent=inventory_workflow,
    name="app",
    resumability_config=ResumabilityConfig(is_resumable=True),
)
