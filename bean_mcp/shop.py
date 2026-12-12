"""Business logic. Knows nothing about MCP, so it can be tested on its own.

Functions raise ShopError with a message written for the model: say what went
wrong AND what to do instead, so Claude can correct itself.
"""
import json
from datetime import date, datetime, timezone

from .db import DOCS_DIR, connect

ROASTS = {"light", "medium", "dark"}
# Allowed status changes. Cancelling goes through cancel_order() only.
TRANSITIONS = {"new": {"paid"}, "paid": {"shipped"}, "shipped": set(), "cancelled": set()}
CANCELLABLE = {"new", "paid"}
MAX_PAGE = 50


class ShopError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _parse_date(value: str, field: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ShopError(f"{field} must be a date like 2026-12-01, got '{value}'.") from None


def audit(tool: str, args: dict, result: str) -> None:
    """Every write is recorded, so you can see exactly what Claude changed."""
    with connect() as c:
        c.execute(
            "INSERT INTO audit_log (ts, tool, args, result) VALUES (?, ?, ?, ?)",
            (_now(), tool, json.dumps(args, default=str), result),
        )


# ---------------------------------------------------------------- read


def search_products(query: str | None = None, roast: str | None = None, low_stock_only: bool = False) -> list[dict]:
    sql = "SELECT *, stock_kg <= reorder_level_kg AS needs_reorder FROM products WHERE 1=1"
    params: list = []
    if query:
        sql += " AND (name LIKE ? OR origin LIKE ?)"
        params += [f"%{query}%", f"%{query}%"]
    if roast:
        if roast not in ROASTS:
            raise ShopError(f"roast must be one of {sorted(ROASTS)}.")
        sql += " AND roast = ?"
        params.append(roast)
    if low_stock_only:
        sql += " AND stock_kg <= reorder_level_kg"
    sql += " ORDER BY name"
    with connect() as c:
        return [dict(r) for r in c.execute(sql, params)]


def get_customer(email_or_id: str) -> dict:
    key = email_or_id.strip()
    with connect() as c:
        if key.isdigit():
            row = c.execute("SELECT * FROM customers WHERE id = ?", (int(key),)).fetchone()
        else:
            row = c.execute("SELECT * FROM customers WHERE email = ?", (key,)).fetchone()
        if row is None:
            raise ShopError(f"No customer found for '{key}'. Use an exact email address or a numeric customer id.")
        orders = [
            dict(o)
            for o in c.execute(
                """SELECT o.id, o.status, o.created_at,
                          ROUND(SUM(l.qty_kg * l.unit_price), 2) AS total_eur
                   FROM orders o JOIN order_lines l ON l.order_id = o.id
                   WHERE o.customer_id = ?
                   GROUP BY o.id ORDER BY o.created_at DESC""",
                (row["id"],),
            )
        ]
    status_counts: dict[str, int] = {}
    for o in orders:
        status_counts[o["status"]] = status_counts.get(o["status"], 0) + 1
    return {
        "customer": dict(row),
        "order_count": len(orders),
        "orders_by_status": status_counts,
        "lifetime_value_eur": round(sum(o["total_eur"] for o in orders if o["status"] != "cancelled"), 2),
        "recent_orders": orders[:10],
    }


def get_order(order_id: int) -> dict:
    with connect() as c:
        o = c.execute(
            """SELECT o.*, cu.name AS customer_name, cu.email AS customer_email
               FROM orders o JOIN customers cu ON cu.id = o.customer_id WHERE o.id = ?""",
            (order_id,),
        ).fetchone()
        if o is None:
            raise ShopError(f"Order {order_id} does not exist. Use list_orders to find order ids.")
        lines = [
            dict(r)
            for r in c.execute(
                """SELECT l.product_id, p.name AS product, l.qty_kg, l.unit_price,
                          ROUND(l.qty_kg * l.unit_price, 2) AS line_total_eur
                   FROM order_lines l JOIN products p ON p.id = l.product_id
                   WHERE l.order_id = ?""",
                (order_id,),
            )
        ]
    return {**dict(o), "lines": lines, "total_eur": round(sum(l["line_total_eur"] for l in lines), 2)}


def list_orders(status: str | None = None, since: str | None = None, customer_id: int | None = None,
                limit: int = 20, offset: int = 0) -> dict:
    limit = max(1, min(limit, MAX_PAGE))
    where, params = ["1=1"], []
    if status:
        if status not in TRANSITIONS:
            raise ShopError(f"status must be one of {sorted(TRANSITIONS)}.")
        where.append("o.status = ?")
        params.append(status)
    if since:
        where.append("date(o.created_at) >= ?")
        params.append(_parse_date(since, "since").isoformat())
    if customer_id is not None:
        where.append("o.customer_id = ?")
        params.append(customer_id)
    w = " AND ".join(where)
    with connect() as c:
        total = c.execute(f"SELECT COUNT(*) FROM orders o WHERE {w}", params).fetchone()[0]
        rows = c.execute(
            f"""SELECT o.id, o.status, o.created_at, cu.name AS customer,
                       ROUND(SUM(l.qty_kg * l.unit_price), 2) AS total_eur
                FROM orders o
                JOIN customers cu ON cu.id = o.customer_id
                JOIN order_lines l ON l.order_id = o.id
                WHERE {w}
                GROUP BY o.id ORDER BY o.created_at DESC LIMIT ? OFFSET ?""",
            params + [limit, offset],
        ).fetchall()
    nxt = offset + limit
    return {"total": total, "orders": [dict(r) for r in rows], "next_offset": nxt if nxt < total else None}


GROUP_EXPR = {  # fixed whitelist, so it is safe to put in SQL
    "product": "p.name",
    "city": "cu.city",
    "week": "strftime('%Y-W%W', o.created_at)",
    "month": "strftime('%Y-%m', o.created_at)",
}


def sales_summary(start: str, end: str, group_by: str = "product") -> dict:
    s, e = _parse_date(start, "start"), _parse_date(end, "end")
    if s > e:
        raise ShopError("start must be on or before end.")
    expr = GROUP_EXPR.get(group_by)
    if expr is None:
        raise ShopError(f"group_by must be one of {sorted(GROUP_EXPR)}.")
    base = """FROM orders o
              JOIN order_lines l ON l.order_id = o.id
              JOIN products p ON p.id = l.product_id
              JOIN customers cu ON cu.id = o.customer_id
              WHERE o.status != 'cancelled' AND date(o.created_at) BETWEEN ? AND ?"""
    params = [s.isoformat(), e.isoformat()]
    with connect() as c:
        rows = c.execute(
            f"""SELECT {expr} AS grp, COUNT(DISTINCT o.id) AS orders,
                       ROUND(SUM(l.qty_kg), 1) AS kg, ROUND(SUM(l.qty_kg * l.unit_price), 2) AS revenue_eur
                {base} GROUP BY grp ORDER BY revenue_eur DESC""",
            params,
        ).fetchall()
        tot = c.execute(
            f"""SELECT COUNT(DISTINCT o.id) AS orders, ROUND(COALESCE(SUM(l.qty_kg), 0), 1) AS kg,
                       ROUND(COALESCE(SUM(l.qty_kg * l.unit_price), 0), 2) AS revenue_eur {base}""",
            params,
        ).fetchone()
        cancelled = c.execute(
            "SELECT COUNT(*) FROM orders WHERE status = 'cancelled' AND date(created_at) BETWEEN ? AND ?", params
        ).fetchone()[0]
    return {
        "period": {"start": s.isoformat(), "end": e.isoformat()},
        "totals": {**dict(tot), "cancelled_orders": cancelled},
        "group_by": group_by,
        "groups": [dict(r) for r in rows],
    }


def stats_today() -> dict:
    today = date.today().isoformat()
    summary = sales_summary(today, today)
    low = search_products(low_stock_only=True)
    with connect() as c:
        open_orders = c.execute("SELECT COUNT(*) FROM orders WHERE status IN ('new', 'paid')").fetchone()[0]
    return {
        "date": today,
        "orders_today": summary["totals"]["orders"],
        "revenue_today_eur": summary["totals"]["revenue_eur"],
        "open_orders": open_orders,
        "low_stock_products": [p["name"] for p in low],
    }


def doc_names() -> list[str]:
    return sorted(p.stem for p in DOCS_DIR.glob("*.md"))


def read_doc(name: str) -> str:
    # Only names that exist in docs/ are allowed: no "../../etc/passwd" tricks.
    if name not in doc_names():
        raise ShopError(f"Unknown document '{name}'. Available: {doc_names()}.")
    return (DOCS_DIR / f"{name}.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------- write


def create_order(customer_id: int, lines: list[dict]) -> dict:
    if not lines:
        raise ShopError("An order needs at least one line.")
    wanted: dict[int, float] = {}
    for line in lines:
        wanted[line["product_id"]] = wanted.get(line["product_id"], 0) + line["qty_kg"]
    with connect() as c:
        if c.execute("SELECT 1 FROM customers WHERE id = ?", (customer_id,)).fetchone() is None:
            raise ShopError(f"Customer {customer_id} does not exist. Look the customer up with get_customer first.")
        products = {}
        for pid, qty in wanted.items():
            p = c.execute("SELECT * FROM products WHERE id = ?", (pid,)).fetchone()
            if p is None:
                raise ShopError(f"Product {pid} does not exist. Use search_products to find product ids.")
            if p["stock_kg"] < qty:
                raise ShopError(
                    f"Not enough stock for {p['name']}: {p['stock_kg']} kg available, {qty} kg requested. "
                    "Lower the quantity or restock first."
                )
            products[pid] = p
        cur = c.execute(
            "INSERT INTO orders (customer_id, status, created_at) VALUES (?, 'new', ?)", (customer_id, _now())
        )
        order_id = cur.lastrowid
        for pid, qty in wanted.items():
            c.execute(
                "INSERT INTO order_lines (order_id, product_id, qty_kg, unit_price) VALUES (?, ?, ?, ?)",
                (order_id, pid, qty, products[pid]["price_eur"]),
            )
            c.execute("UPDATE products SET stock_kg = stock_kg - ? WHERE id = ?", (qty, pid))
    result = get_order(order_id)
    audit("create_order", {"customer_id": customer_id, "lines": lines}, f"order {order_id}, EUR {result['total_eur']}")
    return result


def update_order_status(order_id: int, status: str) -> dict:
    if status == "cancelled":
        raise ShopError("Use cancel_order to cancel an order.")
    order = get_order(order_id)
    allowed = TRANSITIONS[order["status"]]
    if status not in allowed:
        raise ShopError(
            f"Order {order_id} is '{order['status']}' and cannot move to '{status}'. "
            f"Allowed next status: {sorted(allowed) or 'none'}."
        )
    with connect() as c:
        c.execute("UPDATE orders SET status = ? WHERE id = ?", (status, order_id))
    audit("update_order_status", {"order_id": order_id, "status": status}, f"{order['status']} -> {status}")
    return get_order(order_id)


def restock_product(product_id: int, kg: float) -> dict:
    if not 0 < kg <= 500:
        raise ShopError("kg must be more than 0 and at most 500 per restock.")
    with connect() as c:
        cur = c.execute("UPDATE products SET stock_kg = stock_kg + ? WHERE id = ?", (kg, product_id))
        if cur.rowcount == 0:
            raise ShopError(f"Product {product_id} does not exist.")
        p = dict(c.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone())
    audit("restock_product", {"product_id": product_id, "kg": kg}, f"{p['name']} now {p['stock_kg']} kg")
    return p


def cancel_order(order_id: int, reason: str, confirm: bool) -> dict:
    order = get_order(order_id)
    if order["status"] not in CANCELLABLE:
        raise ShopError(f"Order {order_id} is '{order['status']}'; only new or paid orders can be cancelled.")
    if not confirm:
        # Two-step pattern: the first call only previews. The model has to show
        # this to the user and call again with confirm=true.
        return {
            "cancelled": False,
            "preview": order,
            "next_step": "Nothing changed yet. Show this order to the user, ask them to confirm, "
                         "then call cancel_order again with confirm=true.",
        }
    with connect() as c:
        c.execute("UPDATE orders SET status = 'cancelled', cancel_reason = ? WHERE id = ?", (reason, order_id))
        for line in order["lines"]:
            c.execute("UPDATE products SET stock_kg = stock_kg + ? WHERE id = ?", (line["qty_kg"], line["product_id"]))
    audit("cancel_order", {"order_id": order_id, "reason": reason}, f"cancelled, EUR {order['total_eur']}")
    return {"cancelled": True, "order": get_order(order_id)}