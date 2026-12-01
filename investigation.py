"""Structured, evidence-bounded investigation with an optional injected provider."""


def summarize(snapshot, code, provider=None, authorized=False):
    test = next((item for item in snapshot["report"]["tests"] if item["code"] == code), None)
    if test is None:
        raise LookupError("Financial test not found.")
    refs = list({f"{ref['source']}:{ref['line']}": ref for ref in test.get("evidence_refs", ())}.keys())[:50]
    result = dict(
        mode="deterministic",
        explanation=f"{test['title']} returned {test['status']}. {test.get('methodology', '')}",
        evidence_ids=refs,
        alternatives=["Check the reporting cutoff, the scope of the source export and the relationship keys."],
        missing_evidence=[] if refs else ["Source rows or a comparison input were not cited by this check."],
        questions=["Can you confirm that the provided exports are complete for this reporting period?"],
        recommendation="Compare the cited records against the source export and record an analyst decision.",
        limitations="The result reflects the uploaded data and configured methodology.",
    )
    if provider is None or not authorized:
        return result
    context = {"code": code, "status": test["status"], "expected": test.get("expected"),
               "observed": test.get("observed"), "evidence_ids": refs}
    proposal = provider(context)
    if not isinstance(proposal, dict) or set(proposal) != set(result) - {"mode"}:
        raise ValueError("Invalid investigation response shape.")
    for field in ("explanation", "recommendation", "limitations"):
        if not isinstance(proposal[field], str) or not 1 <= len(proposal[field]) <= 2000:
            raise ValueError("Invalid investigation text.")
    for field in ("evidence_ids", "alternatives", "missing_evidence", "questions"):
        if not isinstance(proposal[field], list) or len(proposal[field]) > 50 or any(
            not isinstance(item, str) or len(item) > 1000 for item in proposal[field]
        ):
            raise ValueError("Invalid investigation evidence or list.")
    if not set(proposal["evidence_ids"]) <= set(refs):
        raise ValueError("Investigation cited an unauthorized evidence identifier.")
    return dict(proposal, mode="provider draft")
