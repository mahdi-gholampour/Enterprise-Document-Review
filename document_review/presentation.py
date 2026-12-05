"""View data for proposed, confirmed and historical values."""

from .contracts import FIELDS, ReviewError, normalize_field


def _proposal(observation, regions):
    reasons = []
    normalized = None
    try:
        normalized = normalize_field(observation["field"], observation["raw_value"], observation["raw_unit"])
    except ReviewError as error:
        reasons.append(error.message)
    region = regions.get((observation["page_number"], observation["region_id"]))
    if region is None:
        reasons.append("Missing source evidence.")
    elif not region["eligible"]:
        reasons.append("Source region is unavailable for field confirmation.")
    elif region["status"] == "uncertain":
        reasons.append("Uncertain source region. Verify it visually before confirming.")
    return {**observation, "normalized": normalized, "reasons": reasons, "region": region}


def review_fields(observations, regions, confirmations, previous):
    rows = []
    for field, label in FIELDS.items():
        proposals = [_proposal(item, regions) for item in observations if item["field"] == field]
        normalized = {}
        for proposal in proposals:
            if proposal["normalized"] is not None:
                normalized.setdefault(proposal["normalized"], []).append(proposal["id"])
        blockers = []
        if not proposals:
            blockers.append("No source observation was supplied.")
        if len(normalized) > 1:
            blockers.append("Conflicting normalized observations.")
        confirmation = confirmations.get(field)
        old = previous.get(field)
        if not confirmation:
            blockers.append("Awaiting explicit confirmation in this revision.")
        suggested = confirmation or old or next((p for p in proposals if p["region"] and p["region"]["eligible"]),
                                               proposals[0] if proposals else {})
        rows.append({
            "name": field, "label": label, "proposals": proposals, "groups": normalized,
            "confirmation": confirmation, "previous": old, "suggested": suggested, "blockers": blockers,
        })
    return rows
