from ddi_pipeline import process_drugs

if __name__ == "__main__":
    drugs = ["Ciprofloxacin", "Tizanidine", "warfarin", "aspirin"]
    results = process_drugs(drugs, max_search_seconds=30)
    print(f"\nPairs processed: {len(results)}")