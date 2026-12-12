from pypdf import PdfReader

import re

def extract_drug_names(file_path):
    reader = PdfReader(file_path)

    text = "\n".join(page.extract_text() or "" for page in reader.pages)

    medication_section = text.split("MEDICATIONS (Rx)")[1].split("INSTRUCTIONS")[0]

    drugs = re.findall(
        r"\d+\s+(.+?)\s+\d+(?:\.\d+)?\s*(?:mg|mcg|g|ml|%|units?)\b",
        medication_section,
        re.IGNORECASE
    )

    return [drug.strip() for drug in drugs]