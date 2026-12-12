from src.ddi_pipeline import stream_process_drugs

for event in stream_process_drugs(
    ["Warfarin", "Amlodipine", "Ibuprofen"],
    max_search_seconds=30
):
    print(event)