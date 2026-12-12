import re

from src.fda_data.openfda_client import iter_labels

def find_sentences(paragraph, keyword):
    """Return the sentences in `paragraph` that contain `keyword` (case-insensitive)."""
    if isinstance(paragraph, list):
        paragraph = " ".join(paragraph)

    pattern = re.compile(r"\b" + re.escape(keyword.strip()), re.IGNORECASE)
    sentences = re.split(r"(?<=[.!?])\s+", paragraph)

    return [s.strip() for s in sentences if pattern.search(s)]


def drug_interaction_sentences(drug, keyword, max_labels=50,
                               exact=False, stop_event=None):
    """
    Search up to `max_labels` of `drug`'s labels. Returns the matching
    sentences from the FIRST label whose drug_interactions text mentions
    `keyword`, or [] if none does.
    """
    for label in iter_labels(drug, max_labels, exact=exact, stop_event=stop_event):

        if stop_event is not None and stop_event.is_set():
            return []

        hits = find_sentences(label.get("drug_interactions", []), keyword)

        if hits:
            return hits

    return []