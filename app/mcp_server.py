import json
import datetime
from mcp.server.fastmcp import FastMCP

# Initialize FastMCP server
mcp = FastMCP("inventory-mcp-server")

# Mock database
INVENTORY_DB = {
    "widgets": {"item_name": "widgets", "current_stock": 15, "reorder_level": 50, "unit_price": 5.0},
    "gadgets": {"item_name": "gadgets", "current_stock": 120, "reorder_level": 40, "unit_price": 10.0},
    "gizmos": {"item_name": "gizmos", "current_stock": 5, "reorder_level": 20, "unit_price": 25.0},
}

SUPPLIER_DB = {
    "widgets": {"supplier_name": "Widget World Inc.", "email": "sales@widgetworld.com", "lead_time": "3 days"},
    "gadgets": {"supplier_name": "Gadget Corp", "email": "orders@gadgetcorp.com", "lead_time": "5 days"},
    "gizmos": {"supplier_name": "Gizmo Technologies", "email": "support@gizmotech.com", "lead_time": "7 days"},
}

@mcp.tool()
def check_stock_level(item_name: str) -> str:
    """Check current stock level, unit price, and reorder point for a given item.

    Args:
        item_name: The name of the item (e.g. 'widgets', 'gadgets', 'gizmos').
    """
    key = item_name.lower().strip()
    for k, v in INVENTORY_DB.items():
        if k in key:
            return json.dumps(v)
    # Default fallback
    fallback = {"item_name": item_name, "current_stock": 8, "reorder_level": 15, "unit_price": 15.0}
    return json.dumps(fallback)

@mcp.tool()
def get_supplier_details(item_name: str) -> str:
    """Get supplier name, contact email, and delivery lead time for a given item.

    Args:
        item_name: The name of the item.
    """
    key = item_name.lower().strip()
    for k, v in SUPPLIER_DB.items():
        if k in key:
            return json.dumps(v)
    fallback = {"supplier_name": "Global Supplies Ltd.", "email": "info@globalsupplies.com", "lead_time": "10 days"}
    return json.dumps(fallback)

@mcp.tool()
def record_purchase_order(item_name: str, quantity: int, unit_price: float, total_cost: float, status: str) -> str:
    """Record a purchase order status (draft, approved, rejected) to the database.

    Args:
        item_name: Name of the item ordered.
        quantity: Number of units.
        unit_price: Cost per unit.
        total_cost: Total order cost.
        status: The approval status ('draft', 'approved', 'rejected').
    """
    po_record = {
        "item_name": item_name,
        "quantity": quantity,
        "unit_price": unit_price,
        "total_cost": total_cost,
        "status": status,
        "timestamp": datetime.datetime.now().isoformat()
    }
    # Simulate DB write
    print(f"DATABASE WRITE: {json.dumps(po_record)}")
    return f"Success: Purchase order for {quantity} {item_name} recorded with status '{status}'."

if __name__ == "__main__":
    mcp.run()
