"""Bean There REST API: the system of record. Owns the data and the rules.

Run:  uvicorn api.main:app --host 127.0.0.1 --port 8001
Docs: http://127.0.0.1:8001/docs  (interactive, generated from this file)
"""
import json
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import shop
from .auth import require
from .db import connect

app = FastAPI(title="Bean There API", version="1.0")

# Role shortcuts: put one of these on an endpoint to protect it.
Viewer = Annotated[dict, Depends(require("viewer"))]
Staff = Annotated[dict, Depends(require("staff"))]
Owner = Annotated[dict, Depends(require("owner"))]


# ------------------------------------------------------------ error mapping
# Business errors become proper HTTP status codes with a readable "detail".


@app.exception_handler(shop.NotFound)
async def _not_found(_: Request, exc: shop.NotFound):
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(shop.Conflict)
async def _conflict(_: Request, exc: shop.Conflict):
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(shop.ShopError)
async def _bad_request(_: Request, exc: shop.ShopError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


# ------------------------------------------------------------ request bodies


class OrderLine(BaseModel):
    product_id: int
    qty_kg: float = Field(gt=0, le=50)


class NewOrder(BaseModel):
    customer_id: int
    lines: list[OrderLine] = Field(min_length=1)


class StatusChange(BaseModel):
    status: Literal["paid", "shipped"]


class Restock(BaseModel):
    kg: float = Field(gt=0, le=500)


class Cancellation(BaseModel):
    reason: str = Field(min_length=3, max_length=200)


# ------------------------------------------------------------ read endpoints (viewer+)


@app.get("/health")
def health():
    """No auth: for monitoring."""
    return {"status": "ok"}


@app.get("/me")
def me(user: Viewer):
    return user


@app.get("/products")
def products(user: Viewer, query: str | None = None,
             roast: Literal["light", "medium", "dark"] | None = None, low_stock_only: bool = False):
    return shop.search_products(query, roast, low_stock_only)


@app.get("/customers/{email_or_id}")
def customer(email_or_id: str, user: Viewer):
    return shop.get_customer(email_or_id)


@app.get("/orders")
def orders(user: Viewer,
           status: Literal["new", "paid", "shipped", "cancelled"] | None = None,
           since: str | None = None, customer_id: int | None = None,
           limit: int = Query(20, ge=1, le=50), offset: int = Query(0, ge=0)):
    return shop.list_orders(status, since, customer_id, limit, offset)


@app.get("/orders/{order_id}")
def order(order_id: int, user: Viewer):
    return shop.get_order(order_id)


@app.get("/reports/sales")
def sales(user: Viewer, start: str, end: str,
          group_by: Literal["product", "city", "customer", "week", "month"] = "product",
          top: int | None = Query(None, ge=1, le=100)):
    return shop.sales_summary(start, end, group_by, top)


@app.get("/reports/today")
def today(user: Viewer):
    return shop.stats_today()


@app.get("/policies/{name}")
def policy(name: str, user: Viewer):
    return {"name": name, "content": shop.read_doc(name)}


# ------------------------------------------------------------ write endpoints


@app.post("/orders", status_code=201)
def create_order(body: NewOrder, user: Staff,
                 idempotency_key: Annotated[str | None, Header(max_length=100)] = None):
    """Staff+. Send an Idempotency-Key header to make retries safe: the same key returns
    the original response instead of creating a second order."""
    if idempotency_key:
        with connect() as c:
            prev = c.execute("SELECT response FROM idempotency WHERE key = ? AND user_id = ?",
                             (idempotency_key, user["id"])).fetchone()
        if prev:
            return JSONResponse(status_code=201, content=json.loads(prev["response"]),
                                headers={"Idempotent-Replay": "true"})
    result = shop.create_order(body.customer_id, [line.model_dump() for line in body.lines])
    shop.audit(user["name"], "create_order", body.model_dump(), f"order {result['id']}, EUR {result['total_eur']}")
    if idempotency_key:
        with connect() as c:
            c.execute("INSERT OR IGNORE INTO idempotency (key, user_id, response, created_at) VALUES (?, ?, ?, ?)",
                      (idempotency_key, user["id"], json.dumps(result), shop.now()))
    return result


@app.post("/orders/{order_id}/status")
def change_status(order_id: int, body: StatusChange, user: Staff):
    before = shop.get_order(order_id)["status"]
    result = shop.update_order_status(order_id, body.status)
    shop.audit(user["name"], "update_order_status", {"order_id": order_id, **body.model_dump()},
               f"{before} -> {body.status}")
    return result


@app.post("/orders/{order_id}/cancel")
def cancel(order_id: int, body: Cancellation, user: Owner):
    """Owner only. The API simply cancels: confirming with a human is the client's job."""
    result = shop.cancel_order(order_id, body.reason)
    shop.audit(user["name"], "cancel_order", {"order_id": order_id, **body.model_dump()},
               f"cancelled, EUR {result['total_eur']}")
    return result


@app.post("/products/{product_id}/restock")
def restock(product_id: int, body: Restock, user: Owner):
    result = shop.restock_product(product_id, body.kg)
    shop.audit(user["name"], "restock_product", {"product_id": product_id, **body.model_dump()},
               f"{result['name']} now {result['stock_kg']} kg")
    return result


@app.get("/audit")
def audit_log(user: Owner, limit: int = Query(50, ge=1, le=500)):
    return shop.recent_audit(limit)
