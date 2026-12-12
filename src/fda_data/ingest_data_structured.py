import json
import re

from bs4 import BeautifulSoup

from src.fda_data.openfda_client import iter_labels

# ------------------------------- PARSING -----------------------------------

def _cell_text(cell):
    for tag in cell.find_all(["br", "item", "paragraph", "list"]):
        tag.insert_after(" ")

    return " ".join(cell.get_text().split())


def _key(text, position):
    return re.sub(r"\W+", "_", text.lower()).strip("_") or f"col_{position}"


def _parse_table(html):
    """Parse an FDA interaction table (grid, category, or raw rows)."""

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
        keys = [_key(h, i + 1) for i, h in enumerate(headers)]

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
    return title, [{"cells": r["cells"]} for r in rows]


# -------------------------- INGREDIENT CHECK -------------------------------

def _is_single_ingredient(openfda):
    return any(
        not re.search(r",| AND |/| WITH ", n.upper())
        for n in openfda.get("generic_name", [])
    )


# ------------------------------ MAIN FUNCTION ------------------------------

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

    Returns the matching entries from the FIRST table containing the
    keyword, or [] if nothing is found (or stop_event was set).
    """

    pattern = re.compile(r"\b" + re.escape(keyword.strip()), re.IGNORECASE)

    for label in iter_labels(drug, max_labels, stop_event=stop_event):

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

            if matches:
                if include_table_title:
                    return [{"table": title, **entry} for entry in matches]

                return matches

    return []