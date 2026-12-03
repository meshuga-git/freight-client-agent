"""Generate a second synthetic pack family. Never reads the original corpus."""

from __future__ import annotations

import argparse
from datetime import date, timedelta
from io import BytesIO
import json
from pathlib import Path
import random

import fitz
from PIL import Image, ImageDraw
from reportlab.pdfgen.canvas import Canvas


TITLES = {
    "bill_of_lading": "BILL OF LADING",
    "invoice": "COMMERCIAL INVOICE",
    "packing_list": "PACKING LIST",
}
LABELS = {
    "package_count": "Packages",
    "document_number": "Document Number",
    "goods_description": "Description",
    "currency": "Currency",
    "total": "Total",
    "consignee": "Consignee",
    "gross_weight_kg": "Gross Weight (kg)",
    "seal_number": "Seal",
    "shipping_marks": "Shipping Marks",
    "country_of_origin": "Origin",
    "invoice_date": "Invoice Date",
    "on_board_date": "On Board Date",
    "eta": "ETA",
    "lines": "Lines",
}
CITIES = [
    "Oak Harbor",
    "Silver Brook",
    "Stone Ridge",
    "Clear Water",
    "Cedar Point",
    "Golden Valley",
]
GOODS = [
    "Copper pipe fittings",
    "Wool blankets",
    "Plastic storage bins",
    "Paper notebooks",
    "Cotton towels",
    "Wooden shelving",
]


def render(path, kind, values, index, rng, scan):
    pdf = Canvas(str(path), pagesize=(612, 792), invariant=1)
    margin = 46 + 16 * (index % 3)
    font = ("Helvetica", "Times-Roman", "Courier")[index % 3]
    pdf.setFont(font, 21)
    pdf.drawString(margin, 726, TITLES[kind])
    pdf.setFont(font, 13)
    rows = list(values.items())
    rng.shuffle(rows)
    for row, (key, value) in enumerate(rows):
        y = 676 - 28 * row
        if isinstance(value, list):
            value = json.dumps(value, separators=(",", ":"))
            pdf.setFont(font, 11)
        else:
            pdf.setFont(font, 13)
        pdf.drawString(margin, y, f"{LABELS[key]}: {value}")
    pdf.setFont("Helvetica", 9)
    pdf.drawString(margin, 52, "Fictional acceptance fixture. Not a shipping document.")
    pdf.save()
    if scan:
        with fitz.open(path) as original:
            pix = original[0].get_pixmap(dpi=(115, 145, 175)[index % 3], colorspace=fitz.csGRAY)
            image = Image.frombytes("L", (pix.width, pix.height), pix.samples)
        image = image.rotate(rng.uniform(-1.7, 1.7), fillcolor=255)
        draw = ImageDraw.Draw(image)
        for _ in range(300):
            draw.point((rng.randrange(image.width), rng.randrange(image.height)), fill=170)
        jpeg = BytesIO()
        image.save(jpeg, format="JPEG", quality=64)
        with fitz.open() as raster:
            page = raster.new_page(width=612, height=792)
            page.insert_image(page.rect, stream=jpeg.getvalue())
            path.write_bytes(raster.tobytes(no_new_id=True))


def generate(root, seed, count):
    rng = random.Random(seed)
    root.mkdir(parents=True, exist_ok=True)
    manifest = {"version": 1, "seed": seed, "synthetic_only": True, "packs": []}
    for i in range(count):
        identity = f"release-{i + 1:03}"
        folder = root / identity
        folder.mkdir(exist_ok=True)
        scan = i % 5 == 0
        issue = "R03" if i % 4 == 1 else "R16" if i % 4 == 2 else None
        common = dict(
            consignee=f"{rng.choice(CITIES)} Distribution {rng.randint(11, 89)}",
            package_count=rng.randint(7, 95),
            gross_weight_kg=rng.randint(140, 3900),
            goods_description=rng.choice(GOODS),
            country_of_origin="US",
            seal_number=f"FZ{rng.randint(1000, 9999)}",
            shipping_marks=f"CR-{rng.randint(100, 999)}",
        )
        day = date(2026, 2, 1) + timedelta(days=rng.randrange(275))
        quantity, price = rng.randint(3, 48), rng.randint(19, 275)
        line = dict(sku=f"MX{i + 1:03}", quantity=quantity)
        data = {
            "bill_of_lading": dict(
                common,
                document_number=f"T-{i + 1:04}",
                on_board_date=str(day),
                eta=str(day + timedelta(days=4)),
            ),
            "invoice": dict(
                common,
                document_number=f"I-{i + 1:04}",
                invoice_date=str(day),
                total=quantity * price,
                lines=[dict(line, unit_price=price)],
                currency="USD",
            ),
            "packing_list": dict(common, lines=[line]),
        }
        if issue == "R03":
            data["packing_list"]["package_count"] += 2
        if issue == "R16":
            data["packing_list"]["seal_number"] = f"EX{i:04}"
        truth = []
        for kind, fields in data.items():
            file = f"{kind}.pdf"
            render(folder / file, kind, fields, i, rng, scan)
            truth.append(dict(file=file, page=1, type=kind, fields=fields))
        shipment = dict(
            id=identity,
            mode="road",
            direction="domestic",
            destination="US",
            incoterm="FCA",
            containerized=False,
        )
        entry = dict(
            id=identity,
            split="heldout",
            clean=issue is None,
            scan=scan,
            adversarial=None,
            shipment=shipment,
            files=[d["file"] for d in truth],
        )
        manifest["packs"].append(entry)
        (folder / "ground_truth.json").write_text(
            json.dumps(dict(documents=truth, seeded_errors=[issue] if issue else [])),
            encoding="utf-8",
        )
    (root / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--seed", type=int, default=731952)
    parser.add_argument("--packs", type=int, default=80)
    args = parser.parse_args()
    generate(args.output, args.seed, args.packs)
