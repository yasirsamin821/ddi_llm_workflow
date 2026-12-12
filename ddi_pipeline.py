import json
import time
from itertools import combinations
from concurrent.futures import ThreadPoolExecutor, as_completed

from data_ingestion import find_interaction_fastest
from llm import llm


def stream_interactions_for_drugs(drugs, max_labels=50, grace_seconds=5,
                                  max_parallel_pairs=None, skip_empty=False,
                                  max_search_seconds=None):
    """
    Check every pair of drugs, all pairs at once, and YIELD each pair's
    result as soon as it is ready.

    Yields tuples: (drug_a, drug_b, hit, error)
        hit:   {"source", "found_in", "results"} or None (no interaction)
        error: TimeoutError if the deadline passed with no usable hit,
               another exception if every search failed, else None
    """
    # Remove duplicates (case-insensitive), keep original order
    seen, unique = set(), []
    for d in drugs:
        key = d.strip().lower()
        if key and key not in seen:
            seen.add(key)
            unique.append(d.strip())

    if len(unique) < 2:
        raise ValueError("Need at least 2 different drugs.")

    pairs = list(combinations(unique, 2))
    workers = max_parallel_pairs or len(pairs)

    deadline = (time.monotonic() + max_search_seconds
                if max_search_seconds is not None else None)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(find_interaction_fastest, a, b,
                        max_labels, grace_seconds, deadline): (a, b)
            for a, b in pairs
        }

        for future in as_completed(futures):
            a, b = futures[future]
            try:
                hit, error = future.result(), None
            except Exception as err:
                hit, error = None, err

            if skip_empty and hit is None and error is None:
                continue

            yield a, b, hit, error


def build_llm_text(a, b, hit):
    """Turn one hit into the text passed to the LLM."""
    lines = []
    for item in hit["results"]:
        if isinstance(item, dict):
            lines.append(json.dumps(item, ensure_ascii=False))   # table row
        else:
            lines.append(str(item))                              # paragraph sentence

    return (
        f"Drug pair: {a} + {b}\n"
        f"Source: {hit['source']} ({hit['found_in']})\n"
        + "\n".join(lines)
    )


def analyze_drug_interaction(prompt, drugs):
    drugs_text = ", ".join(drugs)

    system_prompt = (
        "You are a medical assistant agent. From the input text, generate a "
        "human readable, easy to understand for all, Drug Drug Interaction "
        "one line summary only for these drugs (ignore other drugs): "
        f"{drugs_text}. Plain text only, no markdown."
    )

    return llm(prompt=prompt, system_prompt=system_prompt)


def process_drugs(drugs, max_labels=50, grace_seconds=5,
                  max_llm_parallel=8, max_search_seconds=30):
    """
    Search all pairs. Whenever a pair has a result, start
    analyze_drug_interaction(text, [a, b]) in the background right away.

    Returns {(a, b): {...}}. Each value has one of:
        {"hit": hit_dict, "llm": summary}           # interaction found
        {"hit": hit_dict, "llm_error": exception}   # LLM call failed
        {"hit": None}                               # no interaction found
        {"hit": None, "timed_out": True}            # search hit the deadline
        {"hit": None, "search_error": exception}    # every search failed
    """
    start = time.perf_counter()
    output = {}
    llm_pool = ThreadPoolExecutor(max_workers=max_llm_parallel)

    def on_llm_done(future, pair):
        elapsed = time.perf_counter() - start
        try:
            output[pair]["llm"] = future.result()
            print(f"[{elapsed:6.2f}s] LLM done: {pair[0]} + {pair[1]}")
            print(f"   {output[pair]['llm']}\n")
        except Exception as err:
            output[pair]["llm_error"] = err
            print(f"[{elapsed:6.2f}s] LLM FAILED: {pair[0]} + {pair[1]} ({err})")

    for a, b, hit, error in stream_interactions_for_drugs(
        drugs,
        max_labels=max_labels,
        grace_seconds=grace_seconds,
        max_search_seconds=max_search_seconds,
    ):
        pair = (a, b)
        elapsed = time.perf_counter() - start

        if isinstance(error, TimeoutError):
            print(f"[{elapsed:6.2f}s] search TIMED OUT: {a} + {b}")
            output[pair] = {"hit": None, "timed_out": True}
            continue

        if error is not None:
            print(f"[{elapsed:6.2f}s] search FAILED: {a} + {b} ({error})")
            output[pair] = {"hit": None, "search_error": error}
            continue

        print(f"[{elapsed:6.2f}s] search done: {a} + {b}")
        output[pair] = {"hit": hit}

        if hit is None:
            continue   # nothing to send to the LLM

        text = build_llm_text(a, b, hit)
        future = llm_pool.submit(analyze_drug_interaction, text, [a, b])
        future.add_done_callback(lambda f, p=pair: on_llm_done(f, p))

    llm_pool.shutdown(wait=True)   # wait for LLM calls still running
    return output