from flask import Flask, render_template, request, send_file, jsonify
import os
import uuid
import json
import re
import zipfile
import io
from pathlib import Path
from playwright.sync_api import sync_playwright
import pdfplumber
import fitz  # PyMuPDF
from PIL import Image

app = Flask(__name__)

UPLOAD_FOLDER = "uploads"
OUTPUT_FOLDER = "outputs"
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(OUTPUT_FOLDER, exist_ok=True)


# ─────────────────────────────────────────────
#  CONVERSION : HTML / URL → PDF
# ─────────────────────────────────────────────

def convert_to_pdf(source: str, is_url: bool = True, options: dict = None) -> str:
    options = options or {}
    pdf_name = str(uuid.uuid4()) + ".pdf"
    pdf_path = os.path.join(OUTPUT_FOLDER, pdf_name)

    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(
            viewport={"width": int(options.get("width", 1280)), "height": 900}
        )
        page = context.new_page()

        if is_url:
            page.goto(source, wait_until="networkidle", timeout=60000)
        else:
            page.goto(f"file:///{os.path.abspath(source)}", wait_until="networkidle")

        # Optional: wait extra time for dynamic content
        if options.get("wait_extra"):
            page.wait_for_timeout(int(options["wait_extra"]) * 1000)

        # Remove cookie banners / overlays if requested
        if options.get("remove_overlays"):
            page.evaluate("""
                document.querySelectorAll('[class*="cookie"],[class*="banner"],[class*="popup"],[id*="cookie"],[id*="modal"]')
                  .forEach(el => el.remove());
            """)

        pdf_opts = {
            "path": pdf_path,
            "format": options.get("format", "A4"),
            "print_background": options.get("print_background", True),
            "margin": {
                "top": options.get("margin_top", "10mm"),
                "right": options.get("margin_right", "10mm"),
                "bottom": options.get("margin_bottom", "10mm"),
                "left": options.get("margin_left", "10mm"),
            }
        }

        if options.get("landscape"):
            pdf_opts["landscape"] = True

        if options.get("scale"):
            pdf_opts["scale"] = float(options["scale"])

        page.pdf(**pdf_opts)
        browser.close()

    return pdf_path


# ─────────────────────────────────────────────
#  EXTRACTION : PDF → données structurées
# ─────────────────────────────────────────────

def extract_pdf(pdf_path: str, modes: list) -> dict:
    result = {}

    # ── pdfplumber: texte propre + tableaux ──
    if "text" in modes or "tables" in modes or "metadata" in modes:
        with pdfplumber.open(pdf_path) as pdf:

            if "metadata" in modes:
                result["metadata"] = pdf.metadata
                result["page_count"] = len(pdf.pages)

            if "text" in modes:
                pages_text = []
                for i, page in enumerate(pdf.pages):
                    text = page.extract_text() or ""
                    pages_text.append({"page": i + 1, "text": text, "char_count": len(text)})
                result["text"] = pages_text
                result["full_text"] = "\n\n".join(p["text"] for p in pages_text)

            if "tables" in modes:
                all_tables = []
                for i, page in enumerate(pdf.pages):
                    tables = page.extract_tables()
                    for t_idx, table in enumerate(tables):
                        # Clean None cells
                        cleaned = [[cell or "" for cell in row] for row in table]
                        all_tables.append({
                            "page": i + 1,
                            "table_index": t_idx,
                            "rows": len(cleaned),
                            "cols": len(cleaned[0]) if cleaned else 0,
                            "data": cleaned
                        })
                result["tables"] = all_tables

    # ── PyMuPDF: images + liens + structure avancée ──
    if "images" in modes or "links" in modes or "structure" in modes:
        doc = fitz.open(pdf_path)

        if "images" in modes:
            images_info = []
            images_folder = os.path.join(OUTPUT_FOLDER, "images_" + str(uuid.uuid4()))
            os.makedirs(images_folder, exist_ok=True)

            for page_num in range(len(doc)):
                page = doc[page_num]
                for img_index, img in enumerate(page.get_images(full=True)):
                    xref = img[0]
                    base_image = doc.extract_image(xref)
                    img_bytes = base_image["image"]
                    ext = base_image["ext"]
                    img_filename = f"page{page_num+1}_img{img_index+1}.{ext}"
                    img_path = os.path.join(images_folder, img_filename)
                    with open(img_path, "wb") as f:
                        f.write(img_bytes)
                    images_info.append({
                        "page": page_num + 1,
                        "index": img_index + 1,
                        "filename": img_filename,
                        "path": img_path,
                        "size_bytes": len(img_bytes),
                        "ext": ext
                    })

            result["images"] = images_info
            result["images_folder"] = images_folder

        if "links" in modes:
            all_links = []
            for page_num in range(len(doc)):
                page = doc[page_num]
                for link in page.get_links():
                    if link.get("uri"):
                        all_links.append({"page": page_num + 1, "url": link["uri"]})
            result["links"] = all_links

        if "structure" in modes:
            toc = doc.get_toc()
            result["toc"] = [{"level": item[0], "title": item[1], "page": item[2]} for item in toc]
            result["page_sizes"] = [
                {"page": i + 1, "width": page.rect.width, "height": page.rect.height}
                for i, page in enumerate(doc)
            ]

        doc.close()

    return result


# ─────────────────────────────────────────────
#  EXPORT helpers
# ─────────────────────────────────────────────

def export_as_json(data: dict, filename="extraction.json") -> str:
    path = os.path.join(OUTPUT_FOLDER, filename)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return path


def export_as_txt(data: dict, filename="extraction.txt") -> str:
    path = os.path.join(OUTPUT_FOLDER, filename)
    with open(path, "w", encoding="utf-8") as f:
        if "metadata" in data:
            f.write("=== MÉTADONNÉES ===\n")
            for k, v in data["metadata"].items():
                f.write(f"{k}: {v}\n")
            f.write(f"Pages: {data.get('page_count', '?')}\n\n")

        if "toc" in data and data["toc"]:
            f.write("=== TABLE DES MATIÈRES ===\n")
            for item in data["toc"]:
                indent = "  " * (item["level"] - 1)
                f.write(f"{indent}{item['title']} (p.{item['page']})\n")
            f.write("\n")

        if "full_text" in data:
            f.write("=== TEXTE EXTRAIT ===\n")
            f.write(data["full_text"])
            f.write("\n\n")

        if "tables" in data and data["tables"]:
            f.write("=== TABLEAUX ===\n")
            for table in data["tables"]:
                f.write(f"\nTableau {table['table_index']+1} (page {table['page']}) — {table['rows']}×{table['cols']}\n")
                for row in table["data"]:
                    f.write(" | ".join(row) + "\n")
                f.write("\n")

        if "links" in data and data["links"]:
            f.write("=== LIENS ===\n")
            for link in data["links"]:
                f.write(f"[p.{link['page']}] {link['url']}\n")

    return path


def export_as_csv(data: dict, filename="tables.csv") -> str:
    import csv
    path = os.path.join(OUTPUT_FOLDER, filename)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        for table in data.get("tables", []):
            writer.writerow([f"--- Tableau {table['table_index']+1} page {table['page']} ---"])
            for row in table["data"]:
                writer.writerow(row)
            writer.writerow([])
    return path


def build_zip(files: list, zip_name="extraction.zip") -> str:
    zip_path = os.path.join(OUTPUT_FOLDER, zip_name)
    with zipfile.ZipFile(zip_path, "w") as zf:
        for fp in files:
            if fp and os.path.exists(fp):
                if os.path.isdir(fp):
                    for img_file in Path(fp).iterdir():
                        zf.write(img_file, arcname=f"images/{img_file.name}")
                else:
                    zf.write(fp, arcname=os.path.basename(fp))
    return zip_path


# ─────────────────────────────────────────────
#  ROUTES
# ─────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/convert", methods=["POST"])
def convert():
    """URL or HTML file → PDF"""
    try:
        options = {
            "format": request.form.get("format", "A4"),
            "landscape": request.form.get("landscape") == "on",
            "print_background": request.form.get("print_background", "on") == "on",
            "remove_overlays": request.form.get("remove_overlays") == "on",
            "wait_extra": request.form.get("wait_extra", "0"),
            "margin_top": request.form.get("margin_top", "10mm"),
            "margin_right": request.form.get("margin_right", "10mm"),
            "margin_bottom": request.form.get("margin_bottom", "10mm"),
            "margin_left": request.form.get("margin_left", "10mm"),
            "scale": request.form.get("scale", "1"),
            "width": request.form.get("viewport_width", "1280"),
        }

        url = request.form.get("url", "").strip()
        if url and url.startswith("http"):
            pdf_path = convert_to_pdf(url, is_url=True, options=options)
            return send_file(pdf_path, as_attachment=True, download_name="page.pdf")

        file = request.files.get("html_file")
        if file and file.filename:
            html_path = os.path.join(UPLOAD_FOLDER, file.filename)
            file.save(html_path)
            pdf_path = convert_to_pdf(html_path, is_url=False, options=options)
            return send_file(pdf_path, as_attachment=True, download_name="converted.pdf")

        return jsonify({"error": "Aucune source fournie."}), 400

    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/extract", methods=["POST"])
def extract():
    """PDF → texte / tableaux / images / liens / structure"""
    try:
        file = request.files.get("pdf_file")
        if not file or not file.filename.endswith(".pdf"):
            return jsonify({"error": "Veuillez uploader un fichier PDF."}), 400

        pdf_path = os.path.join(UPLOAD_FOLDER, str(uuid.uuid4()) + ".pdf")
        file.save(pdf_path)

        modes = request.form.getlist("modes")
        if not modes:
            modes = ["text", "metadata"]

        data = extract_pdf(pdf_path, modes)

        export_format = request.form.get("export_format", "json")
        files_to_zip = []

        if export_format == "json":
            out = export_as_json(data)
            return send_file(out, as_attachment=True, download_name="extraction.json")

        elif export_format == "txt":
            out = export_as_txt(data)
            return send_file(out, as_attachment=True, download_name="extraction.txt")

        elif export_format == "csv":
            out = export_as_csv(data)
            return send_file(out, as_attachment=True, download_name="tables.csv")

        elif export_format == "zip":
            json_path = export_as_json(data, "extraction.json")
            txt_path = export_as_txt(data, "extraction.txt")
            files_to_zip = [json_path, txt_path]
            if "images" in modes and data.get("images_folder"):
                files_to_zip.append(data["images_folder"])
            if "tables" in modes and data.get("tables"):
                files_to_zip.append(export_as_csv(data, "tables.csv"))
            zip_path = build_zip(files_to_zip)
            return send_file(zip_path, as_attachment=True, download_name="extraction_complete.zip")

        # Default: return JSON in response
        # Strip large binary data for inline display
        safe_data = {k: v for k, v in data.items() if k not in ("images_folder",)}
        return jsonify(safe_data)

    except Exception as e:
        import traceback
        return jsonify({"error": str(e), "trace": traceback.format_exc()}), 500


@app.route("/preview", methods=["POST"])
def preview():
    """Quick text preview of uploaded PDF"""
    try:
        file = request.files.get("pdf_file")
        if not file:
            return jsonify({"error": "Pas de fichier"}), 400

        pdf_path = os.path.join(UPLOAD_FOLDER, str(uuid.uuid4()) + ".pdf")
        file.save(pdf_path)

        with pdfplumber.open(pdf_path) as pdf:
            meta = pdf.metadata or {}
            pages = len(pdf.pages)
            preview_text = ""
            for page in pdf.pages[:3]:
                preview_text += (page.extract_text() or "") + "\n\n"

        doc = fitz.open(pdf_path)
        toc = doc.get_toc()
        image_count = sum(len(page.get_images()) for page in doc)
        doc.close()

        return jsonify({
            "page_count": pages,
            "metadata": meta,
            "preview_text": preview_text[:2000],
            "toc": toc[:10],
            "image_count": image_count
        })

    except Exception as e:
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    app.run(debug=True, port=5000)
