import gzip
import json
import urllib.error
import urllib.parse
import urllib.request

API_URL = "https://api.fda.gov/drug/label.json"
API_KEY = ""         # Optional free API key from open.fda.gov
BATCH_SIZE = 5       # Labels per request
REQUEST_TIMEOUT = 20 # Seconds; lower = losing threads stop sooner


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
    req = urllib.request.Request(url, headers={"Accept-Encoding": "gzip"})

    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
            raw = resp.read()

            if resp.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)

            return json.loads(raw).get("results", [])

    except urllib.error.HTTPError as err:
        if err.code == 404:   # openFDA returns 404 for "no results"
            return []
        if err.code == 429:
            raise RuntimeError(
                "openFDA rate limit reached. Wait a minute, or set API_KEY."
            ) from err
        raise


def iter_labels(drug, max_labels, batch_size=BATCH_SIZE,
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