import json
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

API_URL = "https://api.fda.gov/drug/label.json"
API_KEY = ""       # Optional free API key from open.fda.gov
BATCH_SIZE = 5     # Labels per request


# ------------------------------ FETCHING -----------------------------------

def _fetch_batch(drug, skip, limit, exact=False):
    """Fetch one batch of labels for `drug`."""
    name = drug.strip()

    if exact:
        search = f'openfda.generic_name.exact:"{name.upper()}"'
    else:
        search = f'openfda.generic_name:"{name}"'

    params = {"search": search, "limit": limit, "skip": skip}

    if API_KEY:
        params["api_key"] = API_KEY

    url = API_URL + "?" + urllib.parse.urlencode(params)

    try:
        with urllib.request.urlopen(url, timeout=60) as resp:
            return json.load(resp).get("results", [])

    except urllib.error.HTTPError as err:
        if err.code == 404:   # openFDA returns 404 for "no results"
            return []
        if err.code == 429:
            raise RuntimeError(
                "openFDA rate limit reached. Wait a minute, or set API_KEY."
            ) from err
        raise


def _iter_labels(drug, max_labels, batch_size=BATCH_SIZE,
                 exact=False, stop_event=None):
    """Lazily yield labels, one small batch at a time."""
    skip = 0

    while skip < max_labels:
        if stop_event is not None and stop_event.is_set():
            return

        limit = min(batch_size, max_labels - skip)
        batch = _fetch_batch(drug, skip, limit, exact=exact)

        if not batch:
            return

        yield from batch

        if len(batch) < limit:   # last page
            return

        skip += limit


# ------------------------------- SEARCH ------------------------------------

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
    for label in _iter_labels(drug, max_labels, exact=exact, stop_event=stop_event):

        if stop_event is not None and stop_event.is_set():
            return []

        hits = find_sentences(label.get("drug_interactions", []), keyword)

        if hits:
            return hits

    return []