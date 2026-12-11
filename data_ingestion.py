import time
import threading
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED

from ingest_data_structured import find_interactions              # table search
from ingest_data_unstructured import drug_interaction_sentences   # paragraph search


def find_interaction_fastest(drug_a, drug_b, max_labels=50, grace_seconds=5):
    """
    Search both drugs, both directions, in tables (structured) and
    drug_interactions paragraphs (unstructured). Unstructured is preferred.

    - A paragraph hit is returned immediately.
    - A table hit starts a grace period (`grace_seconds`). If a paragraph
      hit arrives within it, the paragraph hit is returned. Otherwise the
      table hit is returned.

    Returns:
        {"source": "table" | "paragraph", "found_in": str, "results": list}
        or None if nothing is found anywhere.

    If some searches fail, the others are still used.
    If all of them fail, the first error is raised.
    """
    table_stop = threading.Event()   # stops the table searches
    para_stop = threading.Event()    # stops the paragraph searches
    executor = ThreadPoolExecutor(max_workers=4)

    futures = {}
    for drug, keyword in ((drug_a, drug_b), (drug_b, drug_a)):
        label = f"{keyword} in {drug} labels"

        f_table = executor.submit(
            find_interactions, drug, keyword,
            max_labels=max_labels, stop_event=table_stop,
        )
        futures[f_table] = ("table", label)

        f_para = executor.submit(
            drug_interaction_sentences, drug, keyword,
            max_labels=max_labels, stop_event=para_stop,
        )
        futures[f_para] = ("paragraph", label)

    pending = set(futures)
    errors = []
    table_hit = None     # first table result, kept as a fallback
    deadline = None      # when the grace period ends

    try:
        while pending:
            timeout = None
            if deadline is not None:
                timeout = max(0.0, deadline - time.monotonic())

            done, pending = wait(pending, timeout=timeout,
                                 return_when=FIRST_COMPLETED)

            if not done:   # grace period ran out
                break

            for future in done:
                try:
                    results = future.result()
                except Exception as err:
                    errors.append(err)
                    continue

                if not results:
                    continue

                source, label = futures[future]
                hit = {"source": source, "found_in": label, "results": results}

                if source == "paragraph":
                    return hit                      # preferred: return now

                if table_hit is None:               # first table hit
                    table_hit = hit
                    table_stop.set()                # other table search can stop
                    deadline = time.monotonic() + grace_seconds

        if table_hit is not None:
            return table_hit

        if len(errors) == len(futures):             # every search failed
            raise errors[0]

        return None

    finally:
        table_stop.set()
        para_stop.set()
        executor.shutdown(wait=False, cancel_futures=True)


# if __name__ == "__main__":
#     start = time.perf_counter()
#     answer = find_interaction_fastest("Ciprofloxacin", "Tizanidine", grace_seconds=5)

#     print(f"Execution time: {time.perf_counter() - start:.2f} seconds")

#     if answer is None:
#         print("No interaction found.")
#     else:
#         print(f"Source:   {answer['source']}")
#         print(f"Found in: {answer['found_in']}\n")
#         for item in answer["results"]:
#             print("-", item)