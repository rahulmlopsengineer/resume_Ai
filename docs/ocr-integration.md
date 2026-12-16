# OCR Integration Preparation

Tesseract installation and language data are detected by the model health endpoint. `backend/app/ingestion/ocr.py` defines a provider contract with per-page text and confidence fields for future asynchronous extraction. The current resume parser remains authoritative; this phase does not route scanned documents through OCR. Existing page evidence and extraction errors must be preserved when an OCR adapter is implemented. Install Tesseract and English trained data separately, then verify with `tesseract --version` and `tesseract --list-langs`.
