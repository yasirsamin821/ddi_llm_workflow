from src.ddi_pipeline import process_drugs
from src.parse_pdf import extract_drug_names


if __name__ == "__main__":
    drugs = extract_drug_names('/home/samin96/mock_pdf/mock_prescription_P003.pdf')
    results = process_drugs(drugs, max_search_seconds=6)
    print(f"\nPairs processed: {len(results)}")