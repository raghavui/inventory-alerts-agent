# Submission Write-Up — Inventory Alerts Agent

## Problem Statement
In retail and supply-chain operations, stockouts lead to lost revenue while overstocking ties up valuable capital. Manually tracking inventory levels, identifying which items require replenishment, contacting the correct supplier, drafting a formal Purchase Order (PO), and obtaining manager approval is a slow, error-prone process. The **Inventory Alerts Agent** automates this lifecycle securely, ensuring that stock is checked, reorder parameters are analyzed, formal POs are drafted, and approval loops are executed seamlessly.

## Solution Architecture
```mermaid
graph TD
    START[START] --> SC[Security Checkpoint]
    SC -- "clear" --> ORCH[Orchestrator Agent]
    SC -- "security_failure" --> SF[Security Failure Node]
    
    ORCH -- "AgentTool" --> ANALYST[Inventory Analyst Agent]
    ORCH -- "AgentTool" --> PO_OFFICER[Purchase Officer Agent]
    
    ANALYST -- "check_stock_level" --> MCP[MCP Server]
    PO_OFFICER -- "get_supplier_details / record_purchase_order" --> MCP
    
    ORCH --> ROUTE{Routing Node}
    ROUTE -- "needs_approval" --> HITL[Manager Review Node]
    ROUTE -- "auto_approve" --> FINAL[Final Output Node]
    
    HITL -- "approved / rejected" --> FINAL
    SF --> FINAL
```

## Concepts Used
- **ADK 2.0 Workflow Graph**: Defined in [app/agent.py](file:///c:/Users/verma/Downloads/adk-workspace/inventory-alerts-agent/app/agent.py#L247) using graph edges connecting a `START` node, specialized LLM sub-agents, function nodes, and conditional routes.
- **LlmAgent**: Used to define specialized personas including `inventory_analyst`, `purchase_officer`, and the `orchestrator` in [app/agent.py](file:///c:/Users/verma/Downloads/adk-workspace/inventory-alerts-agent/app/agent.py#L77-L123).
- **AgentTool**: Used by the `orchestrator` to delegate sub-tasks to the specialized analyst and purchase officer sub-agents in [app/agent.py](file:///c:/Users/verma/Downloads/adk-workspace/inventory-alerts-agent/app/agent.py#L118-L121).
- **MCP Server**: Implemented using the MCP Python SDK in [app/mcp_server.py](file:///c:/Users/verma/Downloads/adk-workspace/inventory-alerts-agent/app/mcp_server.py) to provide access to inventory databases, supplier records, and order transaction logging.
- **Security Checkpoint**: Implemented as a Graph Function Node in [app/agent.py](file:///c:/Users/verma/Downloads/adk-workspace/inventory-alerts-agent/app/agent.py#L132) that runs inputs through regex and safety filters before LLM invocation.
- **Agents CLI**: Project scaffolded, managed, and locally tested using the `agents-cli` tool.

## Security Design
1. **PII Scrubbing**: Prevents confidential user data (such as emails or personal phone numbers) from reaching external LLM endpoints by replacing them with redaction tokens.
2. **Prompt Injection Detection**: Blocks malicious prompt injection attempts (such as "ignore previous instructions") at the gate.
3. **Structured Audit Logs**: Outputs JSON structured audit logs to standard output with severity levels (`INFO`, `WARNING`, `CRITICAL`), facilitating compliance audits.
4. **Restricted Item Check**: Blocks requests regarding restricted inventory categories (e.g. `weapons`, `bombs`, `chemical`), enforcing corporate policy at the network edge.

## MCP Server Design
The MCP server in [app/mcp_server.py](file:///c:/Users/verma/Downloads/adk-workspace/inventory-alerts-agent/app/mcp_server.py) exposes the following tools:
- `check_stock_level`: Looks up the current stock, unit price, and reorder levels in the inventory database.
- `get_supplier_details`: Looks up the supplier name, contact email, and typical delivery lead time for an item.
- `record_purchase_order`: Logs transaction records including items, quantity, total cost, and PO status (draft, approved, rejected).

## HITL (Human-in-the-Loop) Flow
The Human-in-the-Loop flow is implemented in the `manager_review` node in [app/agent.py](file:///c:/Users/verma/Downloads/adk-workspace/inventory-alerts-agent/app/agent.py#L198).
- **Why**: Replenishment purchases incur financial liabilities and require authorized human approval.
- **How**: If the `routing_node` detects that a PO is drafted (`status == 'needs_approval'`), it routes the workflow to `manager_review`, yielding a `RequestInput` with the draft PO and stopping execution. When the manager responds with `approve` or `reject`, the workflow resumes, logs the decision, updates the PO status, and proceeds to the final node.

## Demo Walkthrough
1. **Case 1: Sufficient Stock**: The user checks gadgets. The analyst retrieves stock levels (120/40), and the orchestrator exits indicating stock is healthy.
2. **Case 2: Shortage Replenishment & HITL**: The user checks widgets. The analyst detects a shortage (15/50). The Purchase Officer drafts a PO for 35 widgets ($175 total) and writes a draft record. The manager reviews it, responds `approve`, and the PO is finalized.
3. **Case 3: Block Injection**: A malicious request is blocked immediately by the Security Checkpoint, terminating the run safely.

## Impact & Value Statement
The Inventory Alerts Agent:
- Reduces stockout risks through pro-active monitoring and automation.
- Eliminates procurement errors by pulling direct database records via MCP.
- Enforces strict compliance and financial control through automated Security gates and Human-in-the-Loop approvals.
- Benefits supply chain operations managers, procurement officers, and warehouse operators.
