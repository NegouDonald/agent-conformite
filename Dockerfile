FROM python:3.12-slim

# Pango pour l'export PDF (WeasyPrint) ; Tesseract + Poppler pour l'OCR des scans
RUN apt-get update && apt-get install -y --no-install-recommends \
        libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-dejavu-core \
        tesseract-ocr tesseract-ocr-fra poppler-utils \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
        weasyprint pytesseract pdf2image "psycopg[binary]"

COPY conformite ./conformite
COPY data ./data
COPY exemples ./exemples

ENV CONFORMITE_DOSSIER_FICHIERS=/app/donnees/fichiers
EXPOSE 8000
# Un seul processus : les analyses tournent sur les fils d'exécution (CONFORMITE_WORKERS).
CMD ["uvicorn", "conformite.web.app:app", "--host", "0.0.0.0", "--port", "8000"]
