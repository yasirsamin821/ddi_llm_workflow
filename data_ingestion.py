import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

from ingest_data_structured import find_interactions                 # table search
from ingest_data_unstructured import drug_interaction_sentences   # paragraph search


def find_interaction_fastest(drug_a, drug_b, max_labels=50):
    """
    Search for an interaction between two drugs in both the DDI tables
    and the drug_interactions paragraphs, in both directions, all at once.

    Returns a dict from whichever search finds a match first:
        {
            "source":   "table" or "paragraph",
            "found_in": e.g. "Tizanidine in Ciprofloxacin labels",
            "results":  list of table entries (dicts) or sentences (strings),
        }
    Returns None if nothing is found anywhere.

    If some searches fail (e.g. rate limit), the others are still used.
    If all of them fail, the first error is raised.
    """
    stop_event = threading.Event()
    executor = ThreadPoolExecutor(max_workers=4)

    futures = {}
    for drug, keyword in ((drug_a, drug_b), (drug_b, drug_a)):
        label = f"{keyword} in {drug} labels"

        f_table = executor.submit(
            find_interactions,
            drug, keyword,
            max_labels=max_labels,
            stop_event=stop_event,
        )
        futures[f_table] = ("table", label)

        f_para = executor.submit(
            drug_interaction_sentences,
            drug, keyword,
            max_labels=max_labels,
            stop_event=stop_event,
        )
        futures[f_para] = ("paragraph", label)

    errors = []

    try:
        for future in as_completed(futures):
            try:
                results = future.result()
            except Exception as err:
                errors.append(err)
                continue

            if results:
                stop_event.set()   # tell the other three to stop
                source, label = futures[future]
                return {"source": source, "found_in": label, "results": results}

        if len(errors) == len(futures):   # every search failed
            raise errors[0]

        return None                       # no match anywhere

    finally:
        stop_event.set()
        executor.shutdown(wait=False, cancel_futures=True)