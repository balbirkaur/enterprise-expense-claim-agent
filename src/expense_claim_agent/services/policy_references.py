"""Extraction and validation of policy clause identifiers."""

import re
from collections.abc import Mapping

_CLAUSE_ID = re.compile(r"[1-9](?:\.[1-9]\d*)*")
_HEADING = re.compile(
    r"^[ \t]*(?P<reference>[1-9](?:\.[1-9]\d*)*)\.?"
    r"[ \t]+(?P<title>[A-Z][^:\r\n]*)[ \t]*$"
)


def is_clause_reference(value: str) -> bool:
    return bool(_CLAUSE_ID.fullmatch(value.strip()))


def extract_clause_references(text: str) -> list[str]:
    references = []
    for line in text.splitlines():
        match = _HEADING.fullmatch(line)
        if match:
            reference = match.group("reference")
            if reference not in references:
                references.append(reference)
    return references


def clause_reference_at(text: str, position: int) -> str | None:
    current_reference = None
    offset = 0
    for line in text.splitlines(keepends=True):
        if offset > position:
            break
        match = _HEADING.fullmatch(line.rstrip("\r\n"))
        if match:
            current_reference = match.group("reference")
        offset += len(line)
    return current_reference


def clause_references_from_document(
    text: str,
    metadata: Mapping[str, object],
) -> set[str]:
    references = set(extract_clause_references(text))
    stored_references = metadata.get("clause_refs", "")

    if isinstance(stored_references, str):
        references.update(
            reference.strip()
            for reference in stored_references.split(",")
            if is_clause_reference(reference)
        )

    return references
