import re
from src.parse_pdf import extract_drug_names


def prepare_drug_names(pdf_path=None, manual_drugs=None):
    drugs = []

    # Extract drugs from PDF, if provided
    if pdf_path:
        pdf_drugs = extract_drug_names(pdf_path)
        drugs.extend(pdf_drugs)

    # Parse manually entered drug names
    if manual_drugs:
        if not isinstance(manual_drugs, str):
            raise ValueError("Manual drug input must be text.")

        manual_list = re.split(r"[,;\n]+", manual_drugs)
        drugs.extend(manual_list)

    # Normalize and remove duplicates
    unique_drugs = []
    seen = set()

    for drug in drugs:
        if not isinstance(drug, str):
            continue

        drug = drug.strip()

        if not drug:
            continue

        normalized = drug.casefold()

        if normalized not in seen:
            seen.add(normalized)
            unique_drugs.append(drug)

    if len(unique_drugs) < 2:
        raise ValueError("Please provide at least two different drugs.")

    return unique_drugs