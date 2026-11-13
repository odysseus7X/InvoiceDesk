"""Builds the sample invoice PDFs. Each vendor has its own layout and wording, as in real life."""
import random
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageFilter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, LETTER
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

OUT = Path(__file__).resolve().parent
BUYER = "Brightwater Foods Inc., 500 Canal Street, Newark NJ 07102"
B = ParagraphStyle("b", fontName="Helvetica", fontSize=10, leading=14)
SMALL = ParagraphStyle("s", parent=B, fontSize=8.5, leading=11, textColor=colors.HexColor("#555555"))
H = ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=16, leading=20)


def m(v, sym="$"):
    return f"{sym}{v:,.2f}"


def table(rows, widths, head=colors.HexColor("#1f3a5f"), right_from=1):
    t = Table(rows, colWidths=widths)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), head), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 9.5),
        ("ALIGN", (right_from, 0), (-1, -1), "RIGHT"), ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.lightgrey),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5), ("TOPPADDING", (0, 0), (-1, -1), 5),
    ]))
    return t


def build(name, parts, size=LETTER):
    SimpleDocTemplate(str(OUT / name), pagesize=size, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=18 * mm,
                      bottomMargin=18 * mm, title=name).build(parts)


def p(text, style=B):
    return Paragraph(text, style)


def northgate():
    lines = [("Ergonomic task chair", 8, 215.00), ("Laser printer toner cartridge", 12, 95.00), ("A4 copy paper case", 10, 38.00)]
    rows = [["Description", "Qty", "Unit Price", "Amount"]] + [[d, q, f"{u:,.2f}", f"{q * u:,.2f}"] for d, q, u in lines]
    sub = sum(q * u for _, q, u in lines)
    tax = round(sub * 0.0825, 2)
    build("01_northgate_clean.pdf", [
        p("Northgate Office Supply Co.", H), p("88 Fulton Street, New York NY 10038", SMALL), Spacer(1, 10),
        p("<b>INVOICE</b>"), p("Invoice #: NG-58213"), p("Invoice Date: October 28, 2026"), p("Due Date: November 27, 2026"),
        p("PO Number: PO-4460"), Spacer(1, 6), p(f"Bill To: {BUYER}"), Spacer(1, 12),
        table(rows, [85 * mm, 15 * mm, 30 * mm, 30 * mm]), Spacer(1, 10),
        p(f"Subtotal: {m(sub)}"), p(f"Sales Tax (8.25%): {m(tax)}"), p(f"<b>Total Due: {m(sub + tax)} USD</b>"), Spacer(1, 14),
        p("Pay by ACH: Routing No: 021000089, Account No: 4471009921", SMALL),
    ])


def cobalt():
    build("02_cobalt_close_amount.pdf", [
        p("COBALT RIDGE SOFTWARE INC.", H), p("Inventory software for food producers", SMALL), Spacer(1, 12),
        p("Inv. No: CR-30771"), p("Date of issue: 02 Nov 2026"), p("Customer: Brightwater Foods"), p("Purchase Order: 4510"), Spacer(1, 12),
        table([["Item", "Qty", "Rate", "Line total"],
               ["Inventory platform annual licence", 1, "9,500.00", "9,500.00"],
               ["Onboarding and data migration", 1, "2,680.00", "2,680.00"]], [90 * mm, 15 * mm, 25 * mm, 30 * mm], head=colors.HexColor("#0b6e6e")),
        Spacer(1, 10), p("Net Total: USD 12,180.00"), p("Tax: 0.00 (exempt software service)"), p("<b>Amount Payable: USD 12,180.00</b>"),
    ])


def alder(no, date_str, milestone, amount, name):
    build(name, [
        p("Alder &amp; Finch Consulting LLC", H), p("Operations advisory · 12 Hudson Yards, New York", SMALL), Spacer(1, 16),
        p("Brightwater Foods Inc.<br/>Attn: Accounts Payable"), Spacer(1, 12),
        p(f"Invoice No. {no}"), p(f"Dated: {date_str}"), p("Your PO: PO-4471"), Spacer(1, 12),
        p(f"For professional services: warehouse process redesign, {milestone}. Fees are bundled as agreed in our statement of work."), Spacer(1, 14),
        p(f"<b>Balance Due: ${amount:,.2f}</b>"), Spacer(1, 16), p("Payment terms: Net 30.", SMALL),
    ])


def summit():
    build("06_summit_reissued.pdf", [
        p("SUMMIT FREIGHT LOGISTICS INC.", H), p("Regional LTL and full truckload", SMALL), Spacer(1, 10),
        table([["Invoice Number", "Invoice Date", "PO Number"], ["INV-2291-R", "09 Oct 2026", "PO-4495"]], [55 * mm] * 3, head=colors.HexColor("#7a3b00"), right_from=9),
        Spacer(1, 12),
        table([["Lane", "Qty", "Rate", "Charge"],
               ["Newark NJ to Columbus OH, full truckload", 3, "2,180.50", "6,541.50"],
               ["Newark NJ to Albany NY, LTL pallets", 6, "299.83", "1,798.98"],
               ["Fuel surcharge adjustment", 1, "0.02", "0.02"]], [90 * mm, 15 * mm, 25 * mm, 30 * mm], head=colors.HexColor("#7a3b00")),
        Spacer(1, 10), p("Invoice Total: $8,340.50"), Spacer(1, 10), p("Re-issued copy. Please remit promptly.", SMALL),
    ])


def harbor():
    rows = [["Part", "Qty", "Unit", "Extended"], ["Sealed conveyor bearing 6205", 200, "38.00", "7,600.00"], ["Drive belt B-series", 90, "80.00", "7,200.00"]]
    build("07_harbor_new_bank.pdf", [
        p("Harbor Industrial Parts Inc.", H), p("41 Seaport Boulevard, Boston MA", SMALL), Spacer(1, 10),
        p("Invoice #: HIP-77120"), p("Invoice Date: 11/03/2026"), p("PO Number: PO-4502"), p("Bill To: Brightwater Foods Inc."), Spacer(1, 12),
        table(rows, [90 * mm, 15 * mm, 25 * mm, 30 * mm], head=colors.HexColor("#333333")), Spacer(1, 10),
        p("Subtotal: $14,800.00"), p("Sales Tax 8.25%: $1,221.00"), p("<b>Total Due: $16,021.00</b>"), Spacer(1, 14),
        p("<b>Please note our new bank details</b> for this and all future payments:"),
        p("Routing No: 011000138, Account No: 8830172245"),
        p("Questions? Please contact our new billing desk at +1 617 555 0999.", SMALL),
    ])


def larkspur():
    build("08_larkspur_missing_fields.pdf", [
        p("Larkspur Cleaning Services LLC", H), p("Commercial facility cleaning", SMALL), Spacer(1, 14), p("<b>INVOICE</b>"),
        p("PO Number: PO-4515"), p("Bill To: Brightwater Foods Inc."), Spacer(1, 12),
        p("Facility cleaning services, October."), Spacer(1, 12), p("<b>Total Due: $2,150.00</b>"),
    ])


def kestrel_scan():
    """Draws an invoice with a slightly off-grid look, then flattens it to an image so no text layer remains."""
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / "k.pdf"
        c = canvas.Canvas(str(base), pagesize=A4)
        w, h = A4
        c.setFont("Times-Bold", 19); c.drawString(55, h - 70, "Kestrel Packaging Ltd")
        c.setFont("Times-Roman", 10.5); c.drawString(55, h - 86, "Unit 7, Riverside Trade Park, Leeds LS10 1AB   VAT Reg No: GB 318 4471 22")
        c.setFont("Times-Bold", 14); c.drawString(55, h - 125, "TAX INVOICE")
        c.setFont("Times-Roman", 11)
        y = h - 150
        for text in ["Invoice No: KP/26/0933", "Invoice Date: 19 October 2026", "Customer: Brightwater Foods Inc", "Terms: 30 days"]:
            c.drawString(55, y, text); y -= 17
        y -= 16
        c.setFont("Times-Bold", 11)
        for x, text in [(55, "Description"), (320, "Qty"), (370, "Unit GBP"), (460, "Amount GBP")]:
            c.drawString(x, y, text)
        c.line(55, y - 4, 545, y - 4); y -= 22
        c.setFont("Times-Roman", 11)
        for d, q, u, a in [("Corrugated shipping cartons", "1200", "3.60", "4,320.00"), ("Pallet wrap rolls", "60", "24.00", "1,440.00")]:
            c.drawString(55, y, d); c.drawString(320, y, q); c.drawString(370, y, u); c.drawString(460, y, a); y -= 19
        c.line(55, y, 545, y); y -= 26
        c.setFont("Times-Bold", 12); c.drawString(55, y, "Total Payable: GBP 5,760.00"); y -= 20
        c.setFont("Times-Roman", 10.5); c.drawString(55, y, "All prices include VAT at 20%"); y -= 30
        c.drawString(55, y, "Bank: Sort Code: 20-45-71  Account No: 30419982")
        c.save()
        subprocess.run(["pdftoppm", "-r", "170", "-gray", "-png", "-singlefile", str(base), str(Path(tmp) / "k")], check=True)
        img = Image.open(Path(tmp) / "k.png").convert("L")
    rng = random.Random(7)
    img = img.rotate(0.45, expand=False, fillcolor=255, resample=Image.BICUBIC).filter(ImageFilter.GaussianBlur(0.5))
    px = img.load()
    for _ in range(9000):
        px[rng.randrange(img.width), rng.randrange(img.height)] = rng.randint(120, 230)
    img = img.point(lambda v: min(255, int(v * 0.95 + 8)))
    img.save(OUT / "05_kestrel_scan_no_po.pdf", "PDF", resolution=170)


if __name__ == "__main__":
    northgate(); cobalt()
    alder("AF-1071", "15 October 2026", "milestone 2 of 3", 24000, "03_alder_milestone2.pdf")
    alder("AF-1098", "05 November 2026", "milestone 3 of 3", 18000, "04_alder_milestone3.pdf")
    kestrel_scan(); summit(); harbor(); larkspur()
