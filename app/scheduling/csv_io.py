import csv
import io
import re
from graphlib import CycleError, TopologicalSorter

from fastapi import HTTPException

MAX_BYTES = 1024 * 1024
ACTIVITY_HEADERS = ["activity_id", "name", "duration_workdays"]
DEPENDENCY_HEADERS = ["predecessor", "successor", "relationship", "lag_workdays"]


def rows(raw: bytes, headers: list[str], limit: int):
    if len(raw) > MAX_BYTES:
        raise HTTPException(413, "Each CSV must be at most 1 MiB")
    try:
        text = raw.decode("utf-8-sig")
        if any((ord(c) < 32 and c not in "\r\n\t") or ord(c) == 127 for c in text):
            raise ValueError("Control characters")
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        if next(reader, None) != headers:
            raise ValueError("Headers must match the template exactly")
        result = []
        for number, cells in enumerate(reader, 2):
            if len(result) >= limit:
                raise ValueError(f"Maximum {limit} rows")
            if len(cells) != len(headers):
                raise ValueError(f"Row {number}: incorrect column count")
            original = dict(zip(headers, cells, strict=True))
            if any(any(ord(c) < 32 or ord(c) == 127 for c in v) for v in cells):
                raise ValueError(f"Row {number}: single-line values required")
            result.append((number, original, {k: v.strip() for k, v in original.items()}))
        return result
    except (UnicodeDecodeError, ValueError, csv.Error) as exc:
        raise HTTPException(422, f"Invalid UTF-8 CSV: {exc}") from exc


def topological(keys, edges):
    predecessors = {key: [] for key in sorted(keys)}
    for predecessor, successor in sorted(edges):
        predecessors[successor].append(predecessor)
    try:
        return list(TopologicalSorter(predecessors).static_order()), predecessors
    except CycleError as exc:
        raise HTTPException(422, "Dependency cycle: import rejected") from exc


def parse_graph(activities: bytes, dependencies: bytes):
    nodes = rows(activities, ACTIVITY_HEADERS, 500)
    edges = rows(dependencies, DEPENDENCY_HEADERS, 2000)
    if not nodes:
        raise HTTPException(422, "At least one activity required")
    keys = set()
    folded = set()
    parsed_nodes = []
    for number, original, data in nodes:
        key = data["activity_id"]
        duration = data["duration_workdays"]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", key) or key.casefold() in folded:
            raise HTTPException(422, f"Row {number}: invalid or duplicate activity ID")
        if not 1 <= len(data["name"]) <= 200:
            raise HTTPException(
                422, f"Row {number}: activity name required (maximum 200 characters)"
            )
        if duration and (not re.fullmatch(r"[0-9]{1,5}", duration) or int(duration) > 10000):
            raise HTTPException(422, f"Row {number}: duration must be blank or integer 0–10000")
        keys.add(key)
        folded.add(key.casefold())
        parsed_nodes.append(
            dict(
                key=key,
                name=data["name"],
                duration_workdays=int(duration) if duration else None,
                source_row=number,
                original_row=original,
            )
        )
    pairs = set()
    parsed_edges = []
    for number, original, data in edges:
        pair = (data["predecessor"], data["successor"])
        if pair[0] not in keys or pair[1] not in keys or pair[0] == pair[1] or pair in pairs:
            raise HTTPException(
                422, f"Dependency row {number}: unknown, self or duplicate reference"
            )
        if data["relationship"] != "FS" or data["lag_workdays"] != "0":
            raise HTTPException(422, f"Dependency row {number}: only FS with zero lag is supported")
        pairs.add(pair)
        parsed_edges.append(
            dict(predecessor=pair[0], successor=pair[1], source_row=number, original_row=original)
        )
    topological(keys, pairs)
    return parsed_nodes, parsed_edges


def template(headers):
    stream = io.StringIO(newline="")
    csv.writer(stream).writerow(headers)
    return stream.getvalue()
