
def route_claim(
    validation_issues: list[str],
    duplicate_matches: list[str],
    overall_confidence: float,
) -> dict:

    needs_review = (
        bool(validation_issues)
        or bool(duplicate_matches)
        or overall_confidence < 0.85
    )

    if needs_review:
        return {
            "status": "HUMAN_REVIEW",
            "reason": "One or more checks require reviewer attention.",
        }

    return {
        "status": "AUTO_APPROVAL",
        "reason": "All configured checks passed.",
    }
