"""Create synthetic documents for local parser and upload demonstrations."""

from pathlib import Path
import sys

from docx import Document
from reportlab.pdfgen import canvas


def main() -> None:
    output = Path(sys.argv[1] if len(sys.argv) > 1 else "sample-data").resolve()
    output.mkdir(parents=True, exist_ok=True)
    pdf = output / "synthetic-data-engineer.pdf"
    doc = canvas.Canvas(str(pdf))
    doc.setTitle("Synthetic Data Engineer Resume")
    doc.drawString(72, 760, "SYNTHETIC TEST RESUME — NOT A REAL PERSON")
    doc.drawString(
        72, 730, "Experience: Built Python and SQL data pipelines for a fictional team."
    )
    doc.drawString(
        72, 700, "Skills: Python, SQL, PostgreSQL, Airflow, cloud data systems."
    )
    doc.save()

    word = Document()
    word.add_heading("SYNTHETIC TEST RESUME — NOT A REAL PERSON", level=1)
    word.add_heading("Experience", level=2)
    word.add_paragraph(
        "Fictional data engineer. Built Python and SQL data pipelines for a fictional team."
    )
    word.add_heading("Skills", level=2)
    word.add_paragraph("Python, SQL, PostgreSQL, Airflow, cloud data systems.")
    word.save(output / "synthetic-data-engineer.docx")
    print(f"Created synthetic test documents in {output}")


if __name__ == "__main__":
    main()
