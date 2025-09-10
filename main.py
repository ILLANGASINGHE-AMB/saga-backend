
from fastapi import FastAPI, HTTPException, UploadFile, File, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, JSONResponse
from sqlalchemy.orm import Session
from sqlalchemy import select, func, text, inspect
from db import Base, engine, SessionLocal
from models import Branch, Inventory, Buyer, Sale, DebtEntry
from utils import make_sale_pdf, make_debt_pdf, make_monthly_excel
from datetime import datetime, date, timedelta
from typing import Optional, Dict, Any
import io, zipfile, json, datetime as dt

app = FastAPI(title="SAGA API — Final")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"]
)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# Initialize DB and seed
Base.metadata.create_all(bind=engine)
with SessionLocal() as dbseed:
    if not dbseed.scalar(select(func.count()).select_from(Branch)):
        dbseed.add_all([Branch(id=1, name="HQ"), Branch(id=2, name="Branch 1")])
        dbseed.commit()
    for b in dbseed.scalars(select(Branch)).all():
        for t in ["manufactured", "resell"]:
            inv = dbseed.scalar(select(Inventory).where(Inventory.branch_id == b.id, Inventory.cube_type == t))
            if not inv:
                dbseed.add(Inventory(branch_id=b.id, cube_type=t, quantity=0))
    dbseed.commit()

def ensure_buyer(db: Session, phone: str, name: Optional[str] = None) -> Buyer:
    buyer = db.scalar(select(Buyer).where(Buyer.phone == phone))
    if not buyer:
        buyer = Buyer(name=name or "Unknown", phone=phone)
        db.add(buyer)
        db.commit()
        db.refresh(buyer)
    elif name and buyer.name != name:
        buyer.name = name
        db.commit()
    return buyer

@app.get("/")
def root():
    return {"message": "SAGA API running"}

# ---------- Branches ----------
@app.get("/branches")
def branches(db: Session = Depends(get_db)):
    return [{"id": b.id, "name": b.name} for b in db.scalars(select(Branch)).all()]

# ---------- Inventory ----------
@app.get("/inventory/{branch_id}")
def get_inventory(branch_id: int, db: Session = Depends(get_db)):
    items = db.scalars(select(Inventory).where(Inventory.branch_id == branch_id)).all()
    return [{"cube_type": i.cube_type, "quantity": i.quantity} for i in items]

@app.post("/inventory/adjust")
def adjust_inventory(payload: Dict[str, Any], db: Session = Depends(get_db)):
    branch_id = int(payload["branch_id"])
    cube_type = payload["cube_type"]
    delta = int(payload["delta"])
    inv = db.scalar(select(Inventory).where(Inventory.branch_id == branch_id, Inventory.cube_type == cube_type))
    if not inv:
        raise HTTPException(404, "Inventory row not found")
    if inv.quantity + delta < 0:
        raise HTTPException(400, "Resulting inventory would be negative")
    inv.quantity += delta
    db.commit()
    return {"quantity": inv.quantity}

# ---------- Sales ----------
@app.post("/sales")
def add_sale(payload: Dict[str, Any], db: Session = Depends(get_db)):
    branch_id = int(payload["branch_id"])
    phone = payload.get("buyer_phone", "")
    name = payload.get("buyer_name") or "Unknown"
    cube_type = payload["cube_type"]
    unit_price = float(payload["unit_price"])
    qty = int(payload["quantity"])
    pay = payload["payment_method"]  # "cash" | "debt"

    inv = db.scalar(select(Inventory).where(Inventory.branch_id == branch_id, Inventory.cube_type == cube_type))
    if not inv:
        raise HTTPException(404, "Inventory not found")
    if inv.quantity < qty:
        raise HTTPException(400, f"Not enough inventory ({inv.quantity} available)")
    inv.quantity -= qty

    buyer = ensure_buyer(db, phone, name)
    total = unit_price * qty
    sale = Sale(branch_id=branch_id, buyer_id=buyer.id, buyer_name=buyer.name, buyer_phone=buyer.phone,
                cube_type=cube_type, unit_price=unit_price, quantity=qty, total_amount=total, payment_method=pay)
    db.add(sale)
    db.commit()
    db.refresh(sale)

    if pay == "debt":
        entry = DebtEntry(branch_id=branch_id, buyer_id=buyer.id, buyer_name=buyer.name, buyer_phone=buyer.phone,
                          amount=total, kind="add", description="Sale on credit")
        db.add(entry)
        db.commit()

    return {"id": sale.id}

@app.get("/sales/daily")
def sales_daily(date_str: str, branch_id: int, db: Session = Depends(get_db)):
    try:
        d0 = datetime.fromisoformat(date_str)
    except Exception:
        d0 = datetime.combine(date.today(), datetime.min.time())
    d1 = d0 + timedelta(days=1)
    rows = db.scalars(select(Sale).where(Sale.branch_id == branch_id, Sale.created_at >= d0, Sale.created_at < d1).order_by(Sale.created_at)).all()
    out = []
    cubes = 0
    total = 0.0
    for s in rows:
        out.append({
            "id": s.id,
            "created_at": s.created_at.isoformat(),
            "buyer_name": s.buyer_name,
            "buyer_phone": s.buyer_phone,
            "quantity": s.quantity,
            "unit_price": s.unit_price,
            "cube_type": s.cube_type,
            "payment_method": s.payment_method,
            "total_amount": s.total_amount
        })
        cubes += s.quantity
        total += s.total_amount
    return {"rows": out, "totals": {"cubes": cubes, "total_price": total}}

@app.get("/sales")
def sales_range(start: str, end: str, branch_id: int, db: Session = Depends(get_db)):
    s0 = datetime.fromisoformat(start)
    s1 = datetime.fromisoformat(end)
    rows = db.scalars(select(Sale).where(Sale.branch_id == branch_id, Sale.created_at >= s0, Sale.created_at < s1).order_by(Sale.created_at)).all()
    return [{
        "id": s.id,
        "created_at": s.created_at.isoformat(),
        "buyer_name": s.buyer_name,
        "buyer_phone": s.buyer_phone,
        "quantity": s.quantity,
        "unit_price": s.unit_price,
        "cube_type": s.cube_type,
        "payment_method": s.payment_method,
        "total_amount": s.total_amount
    } for s in rows]

@app.get("/sales/{sale_id}/bill")
def sale_bill(sale_id: int, branch_id: int, db: Session = Depends(get_db)):
    sale = db.get(Sale, sale_id)
    if not sale:
        raise HTTPException(404, "Sale not found")
    branch = db.get(Branch, branch_id)
    buf = make_sale_pdf(branch.name if branch else str(branch_id), sale)
    return StreamingResponse(buf, media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="sale_bill_{sale_id}.pdf"'} )

# ---------- Debts ----------
def current_debt_for_phone(db: Session, phone: str) -> float:
    add_sum = db.scalar(select(func.coalesce(func.sum(DebtEntry.amount), 0.0)).where(DebtEntry.buyer_phone == phone, DebtEntry.kind == "add"))
    settle_sum = db.scalar(select(func.coalesce(func.sum(DebtEntry.amount), 0.0)).where(DebtEntry.buyer_phone == phone, DebtEntry.kind == "settle"))
    return (add_sum or 0.0) - (settle_sum or 0.0)

@app.get("/debts/current")
def debts_current(db: Session = Depends(get_db)):
    phones = [p for (p,) in db.execute(text("SELECT DISTINCT buyer_phone FROM debt_entries")).all() if p]
    out = []
    for ph in phones:
        buyer = db.scalar(select(Buyer).where(Buyer.phone == ph))
        total = current_debt_for_phone(db, ph)
        if total > 0.0:
            last = db.scalar(select(func.max(DebtEntry.created_at)).where(DebtEntry.buyer_phone == ph))
            out.append({"phone": ph, "name": buyer.name if buyer else "Unknown", "debt": total, "date": last.isoformat() if last else None})
    out.sort(key=lambda x: x["name"])
    return out

@app.post("/debts/add")
def debts_add(payload: Dict[str, Any], db: Session = Depends(get_db)):
    phone = payload["buyer_phone"]
    name = payload.get("buyer_name") or "Unknown"
    amount = float(payload["amount"])
    desc = payload.get("description")
    buyer = ensure_buyer(db, phone, name)
    entry = DebtEntry(branch_id=None, buyer_id=buyer.id, buyer_name=buyer.name, buyer_phone=buyer.phone, amount=amount, kind="add", description=desc)
    db.add(entry)
    db.commit()
    db.refresh(entry)
    total = current_debt_for_phone(db, phone)
    return {"entry_id": entry.id, "current_total": total}

@app.post("/debts/settle")
def debts_settle(payload: Dict[str, Any], db: Session = Depends(get_db)):
    phone = payload["buyer_phone"]
    amount = float(payload["amount"])
    desc = payload.get("description")
    buyer = ensure_buyer(db, phone)
    entry = DebtEntry(branch_id=None, buyer_id=buyer.id, buyer_name=buyer.name, buyer_phone=buyer.phone, amount=amount, kind="settle", description=desc)
    db.add(entry)
    db.commit()
    db.refresh(entry)
    total = current_debt_for_phone(db, phone)
    return {"entry_id": entry.id, "current_total": total}

@app.get("/debts/{entry_id}/bill")
def debts_bill(entry_id: int, branch_id: int = 1, db: Session = Depends(get_db)):
    entry = db.get(DebtEntry, entry_id)
    if not entry:
        raise HTTPException(404, "Debt entry not found")
    branch = db.get(Branch, branch_id)
    total = current_debt_for_phone(db, entry.buyer_phone)
    title = "DEBT BILL" if entry.kind == "add" else "SETTLE BILL"
    buf = make_debt_pdf(branch.name if branch else str(branch_id), entry, current_total=total, title=title)
    filename = f'{title.lower().replace(" ", "_")}_{entry_id}.pdf'
    return StreamingResponse(buf, media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'} )

# ---------- Buyers ----------
@app.post("/buyers")
def add_buyer(payload: Dict[str, Any], db: Session = Depends(get_db)):
    name = payload["name"]
    phone = payload["phone"]
    if db.scalar(select(Buyer).where(Buyer.phone == phone)):
        raise HTTPException(400, "Buyer already exists")
    b = Buyer(name=name, phone=phone)
    db.add(b)
    db.commit()
    db.refresh(b)
    return {"id": b.id}

@app.delete("/buyers/{buyer_id}")
def delete_buyer(buyer_id: int, db: Session = Depends(get_db)):
    b = db.get(Buyer, buyer_id)
    if not b:
        raise HTTPException(404, "Not found")
    has_sales = db.scalar(select(func.count()).where(Sale.buyer_id == buyer_id)) or 0
    has_debts = db.scalar(select(func.count()).where(DebtEntry.buyer_id == buyer_id)) or 0
    if has_sales or has_debts:
        raise HTTPException(409, "Cannot delete buyer with history")
    db.delete(b)
    db.commit()
    return {"ok": True}

@app.get("/buyers/details")
def buyers_details(start: str, end: str, branch_id: Optional[int] = None, db: Session = Depends(get_db)):
    s0 = datetime.fromisoformat(start)
    s1 = datetime.fromisoformat(end)
    where_branch = "" if branch_id is None else "AND branch_id=:bid"
    params = {"s": s0, "e": s1}
    if branch_id is not None:
        params["bid"] = branch_id
    rows = db.execute(text(f"""
        SELECT buyer_name as name, buyer_phone as phone,
               SUM(quantity) as cubes, SUM(total_amount) as total_sale,
               SUM(CASE WHEN payment_method='debt' THEN total_amount ELSE 0 END) as debts,
               MAX(created_at) as last
        FROM sales
        WHERE created_at>=:s AND created_at<:e {where_branch}
        GROUP BY buyer_phone, buyer_name
        ORDER BY last DESC
    """), params).mappings().all()
    out = []
    totals = {"cubes": 0, "total_sale": 0.0, "debts": 0.0}
    for r in rows:
        dtv = r["last"]
        out.append({
            "name": r["name"],
            "phone": r["phone"],
            "cubes": int(r["cubes"] or 0),
            "total_sale": float(r["total_sale"] or 0.0),
            "debts": float(r["debts"] or 0.0),
            "last_date": dtv.date().isoformat() if dtv else None,
            "last_time": dtv.time().strftime("%H:%M:%S") if dtv else None
        })
        totals["cubes"] += int(r["cubes"] or 0)
        totals["total_sale"] += float(r["total_sale"] or 0.0)
        totals["debts"] += float(r["debts"] or 0.0)
    return {"rows": out, "totals": totals}

# ---------- Reports ----------
@app.get("/reports/monthly")
def reports_monthly(year: int, month: int, branch_id: int, db: Session = Depends(get_db)):
    start = datetime(year, month, 1)
    end = datetime(year + 1, 1, 1) if month == 12 else datetime(year, month + 1, 1)
    rows = db.execute(text("""
        SELECT buyer_name as name, buyer_phone as phone,
               SUM(quantity) as cubes,
               SUM(CASE WHEN payment_method='debt' THEN total_amount ELSE 0 END) as credit,
               SUM(CASE WHEN payment_method='cash' THEN total_amount ELSE 0 END) as cash,
               SUM(total_amount) as total_sales,
               SUM(CASE WHEN payment_method='debt' THEN total_amount ELSE 0 END) as debts
        FROM sales
        WHERE branch_id=:bid AND created_at>=:s AND created_at<:e
        GROUP BY buyer_phone, buyer_name
        ORDER BY buyer_name
    """), {"bid": branch_id, "s": start, "e": end}).mappings().all()
    out = [dict(r) for r in rows]
    totals = {"cubes": 0, "credit": 0.0, "cash": 0.0, "total_sales": 0.0, "debts": 0.0}
    for r in out:
        totals["cubes"] += int(r["cubes"] or 0)
        totals["credit"] += float(r["credit"] or 0.0)
        totals["cash"] += float(r["cash"] or 0.0)
        totals["total_sales"] += float(r["total_sales"] or 0.0)
        totals["debts"] += float(r["debts"] or 0.0)
    return {"rows": out, "totals": totals}

@app.get("/reports/monthly/export")
def monthly_export(year: int, month: int, branch_id: int, db: Session = Depends(get_db)):
    res = reports_monthly(year, month, branch_id, db)
    xls = make_monthly_excel(year, month, res["rows"])
    return StreamingResponse(xls, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="monthly_report_{year}_{month:02d}.xlsx"'} )

# ---------- Backup / Import ----------
@app.get("/backup/export")
def backup_export():
    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    try:
        insp = inspect(engine)
        tables = insp.get_table_names()
        payload = {}
        with engine.begin() as conn:
            for name in tables:
                rows = conn.execute(text(f"SELECT * FROM {name}")).mappings().all()
                payload[name] = [dict(r) for r in rows]
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("manifest.json", json.dumps({"generated_at": ts, "tables": tables}, indent=2))
            for name, rows in payload.items():
                z.writestr(f"{name}.json", json.dumps(rows, ensure_ascii=False))
        buf.seek(0)
        return StreamingResponse(buf, media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="saga_backup_{ts}.zip"'} )
    except Exception as e:
        data = {"generated_at": ts, "note": f"fallback due to {e}", "data": {}}
        return JSONResponse(content=data,
            headers={"Content-Disposition": f'attachment; filename="saga_backup_{ts}.json"'} )

@app.post("/backup/import")
async def backup_import(file: UploadFile = File(...)):
    blob = await file.read()
    if file.filename.lower().endswith(".zip"):
        z = zipfile.ZipFile(io.BytesIO(blob))
        with engine.begin() as conn:
            insp = inspect(engine)
            tables = set(insp.get_table_names())
            for zinfo in z.infolist():
                if zinfo.filename.endswith(".json") and zinfo.filename != "manifest.json":
                    table = zinfo.filename[:-5]
                    if table in tables:
                        conn.execute(text(f"DELETE FROM {table}"))
            for zinfo in z.infolist():
                if zinfo.filename.endswith(".json") and zinfo.filename != "manifest.json":
                    table = zinfo.filename[:-5]
                    if table not in tables:
                        continue
                    rows = json.loads(z.read(zinfo))
                    if not rows:
                        continue
                    cols = list(rows[0].keys())
                    placeholders = ",".join([f":{c}" for c in cols])
                    conn.execute(text(f"INSERT INTO {table} ({','.join(cols)}) VALUES ({placeholders})"), rows)
        return {"status": "ok"}
    else:
        with open("imported_backup.json", "wb") as f:
            f.write(blob)
        return {"status": "ok", "saved_to": "imported_backup.json"}
