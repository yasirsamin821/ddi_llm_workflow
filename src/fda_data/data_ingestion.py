import time
import threading
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED

from src.fda_data.ingest_data_structured import find_interactions              # table search
from src.fda_data.ingest_data_unstructured import drug_interaction_sentences   # paragraph search


def find_interaction_fastest(drug_a, drug_b, max_labels=50, grace_seconds=5,
                             deadline=None):
    """
    Search both drugs, both directions, in tables (structured) and
    drug_interactions paragraphs (unstructured). Unstructured is preferred.

    - A paragraph hit is returned immediately.
    - A table hit starts a grace period (`grace_seconds`). If a paragraph
      hit arrives within it, that is returned; otherwise the table hit.
    - `deadline` (a time.monotonic() value): if it passes, a table hit
      already found is returned, otherwise TimeoutError is raised.

    Returns {"source", "found_in", "results"} or None if nothing is found.
    If every search fails, the first error is raised.
    """
    table_stop = threading.Event()
    para_stop = threading.Event()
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
    table_hit = None
    grace_deadline = None
    timed_out = False

    try:
        while pending:
            now = time.monotonic()

            if deadline is not None and now >= deadline:
                timed_out = True
                break

            limits = [t for t in (grace_deadline, deadline) if t is not None]
            timeout = max(0.0, min(limits) - now) if limits else None

            done, pending = wait(pending, timeout=timeout,
                                 return_when=FIRST_COMPLETED)

            if not done:
                if deadline is not None and time.monotonic() >= deadline:
                    timed_out = True
                break   # grace period or deadline ran out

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
                    grace_deadline = time.monotonic() + grace_seconds

        if table_hit is not None:
            return table_hit

        if timed_out:
            raise TimeoutError(f"search timed out for {drug_a} + {drug_b}")

        if len(errors) == len(futures):
            raise errors[0]

        return None

    finally:
        table_stop.set()
        para_stop.set()
        executor.shutdown(wait=False, cancel_futures=True)