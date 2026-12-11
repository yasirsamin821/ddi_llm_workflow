"""
ingest_ddi_fda.py - Search FDA drug interaction tables.

Install:
    pip install beautifulsoup4

Usage:
    from ingest_ddi_fda import find_interactions, find_interactions_both

    matches = find_interactions("Ciprofloxacin", "Tizanidine")
    matches, found_in = find_interactions_both("Ciprofloxacin", "Tizanidine")
"""

import gzip
import json
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

from bs4 import BeautifulSoup


API_URL = "https://api.fda.gov/drug/label.json"
API_KEY = ""       # Optional free API key from open.fda.gov
BATCH_SIZE = 3   # Labels are large; small batches keep each request fast


# ------------------------------ FETCHING -----------------------------------

def _fetch_batch(drug, skip, limit):
    """Fetch one batch of labels for `drug`."""

    search = f'openfda.generic_name:"{drug}"'

    params = {"search": search, "limit": limit, "skip": skip}

    if API_KEY:
        params["api_key"] = API_KEY

    url = API_URL + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"Accept-Encoding": "gzip"})

    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read()

            if resp.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)

            return json.loads(raw).get("results", [])

    except urllib.error.HTTPError as err:

        if err.code == 404:  # openFDA returns 404 for "no results"
            return []

        if err.code == 429:
            raise RuntimeError(
                "openFDA rate limit reached. Wait a minute, "
                "or set API_KEY."
            ) from err

        raise


def _iter_labels(drug, max_labels, batch_size=BATCH_SIZE, stop_event=None):
    """Lazily yield labels, one small batch at a time."""

    skip = 0

    while skip < max_labels:

        if stop_event is not None and stop_event.is_set():
            return

        limit = min(batch_size, max_labels - skip)
        batch = _fetch_batch(drug, skip, limit)

        if not batch:
            return

        yield from batch

        if len(batch) < limit:  # last page
            return

        skip += limit


# ------------------------------- PARSING -----------------------------------

def _cell_text(cell):
    for tag in cell.find_all(["br", "item", "paragraph", "list"]):
        tag.insert_after(" ")

    return " ".join(cell.get_text().split())


def _key(text, position):
    return re.sub(r"\W+", "_", text.lower()).strip("_") or f"col_{position}"


def _parse_table(html):
    """
    Parse an FDA interaction table.

    Supports:
    - Category-style tables
    - Grid-style tables
    - Raw table rows
    """

    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table") or soup

    caption = table.find("caption")
    title = _cell_text(caption) if caption else None

    rows = []

    for tr in table.find_all("tr"):
        cells = tr.find_all(["td", "th"])

        if cells:
            rows.append({
                "cells": [_cell_text(c) for c in cells],
                "all_th": all(c.name == "th" for c in cells)
            })

    # Extract title from first row if present
    if (
        title is None
        and rows
        and len(rows[0]["cells"]) == 1
        and re.match(r"(?i)table\s*\d", rows[0]["cells"][0])
    ):
        title = rows.pop(0)["cells"][0]

    headers = None

    if rows and rows[0]["all_th"] and len(rows[0]["cells"]) > 1:
        headers = rows.pop(0)["cells"]

    elif rows and rows[0]["all_th"] and title is None:
        title = rows.pop(0)["cells"][0]

    # Grid-style table
    if headers:

        keys = [
            _key(h, i + 1)
            for i, h in enumerate(headers)
        ]

        entries = []
        section = None

        for r in rows:
            c = r["cells"]

            if len(c) == 1:
                section = c[0]
                continue

            entry = {"section": section} if section else {}

            entry.update(
                dict(zip(keys, c))
                if len(c) == len(keys)
                else {"cells": c}
            )

            entries.append(entry)

        return title, entries

    # Category-style table
    if any(
        len(r["cells"]) == 2 and r["cells"][0].endswith(":")
        for r in rows
    ):

        entries = []
        current = None

        for r in rows:
            c = r["cells"]

            if len(c) == 1:
                current = {"category": c[0]}
                entries.append(current)

            elif len(c) == 2:

                if current is None:
                    current = {"category": None}
                    entries.append(current)

                k = _key(c[0].rstrip(":"), 1)

                current[k] = (
                    f"{current[k]} | {c[1]}"
                    if k in current
                    else c[1]
                )

        return title, entries

    # Fallback: raw rows
    return title, [
        {"cells": r["cells"]}
        for r in rows
    ]


# -------------------------- INGREDIENT CHECK -------------------------------

def _is_single_ingredient(openfda):
    return any(
        not re.search(r",| AND |/| WITH ", n.upper())
        for n in openfda.get("generic_name", [])
    )


# ------------------------------ SINGLE SEARCH ------------------------------

def find_interactions(
    drug,
    keyword,
    max_labels=1000,
    skip_combinations=False,
    include_table_title=False,
    stop_event=None,
):
    """
    Search `drug`'s FDA labels for an interaction table mentioning `keyword`.

    Parameters:
        drug:                First drug's generic name.
        keyword:             Second drug name or keyword to search for.
        max_labels:          Maximum number of FDA labels to retrieve.
        skip_combinations:   Ignore combination products.
        include_table_title: Include the source table title in the result.
        stop_event:          Optional threading.Event; if set, the search
                             stops early and returns [].

    Returns:
        A list of matching entries from the FIRST table containing the
        keyword, or [] if nothing is found.
    """

    pattern = re.compile(
        r"\b" + re.escape(keyword.strip()),
        re.IGNORECASE
    )

    for label in _iter_labels(drug, max_labels, stop_event=stop_event):

        if stop_event is not None and stop_event.is_set():
            return []

        if (
            skip_combinations
            and not _is_single_ingredient(label.get("openfda", {}))
        ):
            continue

        for html in label.get("drug_interactions_table") or []:

            # Cheap check first: don't parse tables that can't match
            if not pattern.search(html):
                continue

            title, entries = _parse_table(html)

            matches = [
                entry
                for entry in entries
                if pattern.search(json.dumps(entry, ensure_ascii=False))
            ]

            # Stop immediately after finding the first matching table
            if matches:

                if include_table_title:
                    return [
                        {"table": title, **entry}
                        for entry in matches
                    ]

                return matches

    return []