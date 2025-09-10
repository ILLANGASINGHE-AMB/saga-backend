
from io import BytesIO
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.lib.units import mm
from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

def make_sale_pdf(branch_name, sale):
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4
    y = h - 25*mm

    c.setFont("Helvetica-Bold", 16)
    c.drawString(20*mm, y, "SALE BILL")
    c.setFont("Helvetica", 10)
    c.drawString(20*mm, y-6*mm, f"Branch: {branch_name}")
    c.drawString(20*mm, y-12*mm, f"Date: {getattr(sale,'created_at',None)}")
    y -= 22*mm

    def row(lbl, val):
        nonlocal y
        c.setFont("Helvetica-Bold", 11)
        c.drawString(20*mm, y, lbl)
        c.setFont("Helvetica", 11)
        c.drawString(65*mm, y, str(val))
        y -= 7*mm

    row("Customer Name:", sale.buyer_name or "-")
    row("Customer Phone:", sale.buyer_phone or "-")
    row("Type:", sale.cube_type)
    row("No of Cubes:", sale.quantity)
    row("Unit Price (LKR):", f"{sale.unit_price:,.2f}")
    row("Cash/Credit:", sale.payment_method)
    row("Total Price (LKR):", f"{sale.total_amount:,.2f}")

    c.showPage()
    c.save()
    buf.seek(0)
    return buf

def make_debt_pdf(branch_name, entry, current_total=None, title="DEBT BILL"):
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4
    y = h - 25*mm

    c.setFont("Helvetica-Bold", 16)
    c.drawString(20*mm, y, title)
    c.setFont("Helvetica", 10)
    c.drawString(20*mm, y-6*mm, f"Branch: {branch_name}")
    c.drawString(20*mm, y-12*mm, f"Date: {getattr(entry,'created_at',None)}")
    y -= 22*mm

    def row(lbl, val):
        nonlocal y
        c.setFont("Helvetica-Bold", 11)
        c.drawString(20*mm, y, lbl)
        c.setFont("Helvetica", 11)
        c.drawString(65*mm, y, str(val))
        y -= 7*mm

    if entry.kind == "add":
        row("Customer Name:", entry.buyer_name or "-")
        row("Customer Phone:", entry.buyer_phone or "-")
        row("Debt Amount (LKR):", f"{entry.amount:,.2f}")
        row("Description:", entry.description or "-")
        if current_total is not None:
            row("Total Debt:", f"{current_total:,.2f}")
    else:
        row("Customer Name:", entry.buyer_name or "-")
        row("Customer Phone:", entry.buyer_phone or "-")
        row("Paid Amount (LKR):", f"{entry.amount:,.2f}")
        row("Description:", entry.description or "-")
        if current_total is not None:
            row("Remaining Debt:", f"{current_total:,.2f}")

    c.showPage()
    c.save()
    buf.seek(0)
    return buf

def make_monthly_excel(year, month, rows):
    wb = Workbook()
    ws = wb.active
    ws.title = f"{year}-{month:02d}"
    headers = ["Buyer’s Name","Phone No","No of Cubes","Unit Price","Credit","Cash","Total Sales","Debts"]
    ws.append(headers)
    for r in rows:
        ws.append([r.get("name"), r.get("phone"), r.get("cubes"), "", r.get("credit"), r.get("cash"), r.get("total_sales"), r.get("debts")])
    bold = Font(bold=True)
    for i in range(1, len(headers)+1):
        ws.cell(row=1, column=i).font = bold
        ws.column_dimensions[get_column_letter(i)].width = 18
    last = ws.max_row
    ws.append(["Totals","", f"=SUM(C2:C{last})","", f"=SUM(E2:E{last})", f"=SUM(F2:F{last})", f"=SUM(G2:G{last})", f"=SUM(H2:H{last})"])
    out = BytesIO()
    wb.save(out)
    out.seek(0)
    return out
