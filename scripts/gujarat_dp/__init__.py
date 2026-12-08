"""Gujarat District Panchayat seats (SEC Gujarat final delimitation orders, 2026) from scanned Gujarati PDFs.

Pass 1 is automatic: render each page, find its ruled table grid, OCR every cell (Tesseract, Gujarati), read the
three tables of an order (Annexure-1 seat list, main DP -> TP table, Annexure-2 TP seat -> villages), match the
villages to LGD and draw each seat from village polygons. The pure modules (translit, names, match, tables,
checks, draw) need only the standard library and duckdb; grid and ocr need numpy, scipy, Pillow and tesseract.
"""
