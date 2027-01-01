"""Forklar den eksisterende beslutningen uten å beregne en ny anbefaling."""

from .update_delta_service import UpdateDeltaService

# Samme faktor kan trekke i begge retninger. Bruk den registrerte effekten,
# ikke en antakelse om retningen basert på faktornavnet alene.
_SUPPORT = {
    ("readiness", "supports_training"): "Dagsformen taler for trening.",
    ("tsb", "supports_quality"): "Balansen mellom form og belastning gir rom for en kvalitetsøkt.",
    ("hard_session_spacing", "allows_quality"): "Det er gått nok tid siden siste registrerte harde økt.",
    ("easy_volume_7d", "supports_easy_volume"): "Du har fått mindre rolig trening enn planlagt den siste uken.",
}
_CAUTION = {
    ("readiness", "requires_rest"): "Dagsformen tilsier hvile.",
    ("readiness", "limits_intensity"): "Dagsformen taler for lavere intensitet.",
    ("tsb", "limits_hard_work"): "Belastningsbalansen ligger utenfor området for hard trening.",
    ("tsb", "requires_recovery"): "Belastningsbalansen tyder på at du trenger restitusjon.",
    ("hard_sessions_last_7d", "blocks_hard_session"): "Det er registrert flere harde treningsdager siste uke.",
    ("hard_session_spacing", "blocks_hard_session"): "Det er kort tid siden siste harde økt.",
    ("rapid_load_change", "limits_hard_work"): "Treningsbelastningen har økt raskt.",
    ("load_variability", "favors_easy_or_recovery"): "Belastningsmønsteret taler for en roligere økt.",
    ("hrv_delta_pct", "blocks_hard_session"): "HRV ligger lavere enn vanlig for deg.",
    ("rhr_delta_bpm", "blocks_hard_session"): "Hvilepulsen ligger høyere enn vanlig for deg.",
}
_QUALITY = {
    "hrv_baseline": "HRV-grunnlaget",
    "critical_speed": "Anslaget for kritisk fart",
    "lt2": "Terskelmålingen",
}
_STATE = {"missing": "mangler", "aging": "er noe eldre", "stale": "er utdatert"}


def _comparison(brief: dict, previous: dict | None, excluded: set[str]) -> dict | None:
    if not previous:
        return None
    rec = brief.get("recommendation") or {}
    inputs = (brief.get("decision_explanation") or {}).get("inputs") or []
    current = {
        "recommended_workout_type": rec.get("workout_type"),
        "input_context": {
            "context_summary": {item["metric"]: item.get("value") for item in inputs
                                if item.get("metric") and item["metric"] not in excluded},
            "training_phase": brief.get("training_phase"),
        },
    }
    delta = UpdateDeltaService().compute(previous, current)
    before = previous.get("decision_trace") or {}
    if isinstance(before, dict):
        before = before.get("items") or []
    previous_effects = {item.get("factor"): item.get("effect") for item in before}
    changes = []
    for item in brief.get("decision_trace") or []:
        key, effect = item.get("factor"), item.get("effect")
        if key in excluded or key not in previous_effects or previous_effects[key] == effect:
            continue
        reason = _CAUTION.get((key, effect)) or _SUPPORT.get((key, effect))
        if reason:
            changes.append(reason)
    if not changes:
        for change in delta["material_changes"]:
            if change["metric"] == "training_phase":
                changes.append("Du er i en annen treningsfase.")
            elif change["metric"] in {"readiness", "tsb", "hrv_delta_pct"}:
                label = {"readiness": "Dagsformen", "tsb": "Belastningsbalansen",
                         "hrv_delta_pct": "HRV sammenlignet med normalen"}[change["metric"]]
                direction = "høyere" if change["after"] > change["before"] else "lavere"
                changes.append(f"{label} er {direction} enn i går.")
    abstentions = {"abstain", "insufficient_data"}
    both_abstain = previous.get("decision_status") in abstentions and rec.get("decision_status") in abstentions
    status_changed = previous.get("decision_status") and previous["decision_status"] != rec.get("decision_status")
    return {
        "previous_workout": previous.get("recommended_workout_type"),
        "previous_status": previous.get("decision_status"),
        "changed": not both_abstain and bool(delta["recommendation_changed"] or status_changed),
        "changes": changes[:2],
    }


def explain_advice(brief: dict, quality: dict, previous: dict | None = None) -> dict:
    rec = brief.get("recommendation") or {}
    status = rec.get("decision_status")
    evidence = brief.get("evidence") or {}
    support, caution, limitations = [], [], []
    # TSB=0 og dagsform=50 kan være standardverdier uten underliggende data.
    # Ikke tilskriv fysiologisk effekt til disse, heller ikke i sammenligningen.
    excluded = set()
    if quality["activity"].get("with_load") == 0:
        excluded.update(("tsb", "readiness", "rapid_load_change", "load_variability"))
        limitations.append("Belastningsdata mangler i perioden. Dagsformen er usikker.")
    elif quality.get("sources") and not any(
        s["key"] in {"sleep", "hrv"} and s["age_days"] is not None and s["age_days"] <= 7
        for s in quality["sources"]
    ):
        excluded.add("readiness")
        limitations.append("Uten nyere søvn- eller HRV-målinger er dagsformen usikker.")
    # Prioriter krav og sperrer foran svakere signaler, behold ellers modellens rekkefølge.
    priority = {"requires_rest": 0, "requires_recovery": 0, "blocks_hard_session": 1}
    for item in sorted(brief.get("decision_trace") or [], key=lambda i: priority.get(i.get("effect"), 2)):
        if item.get("factor") in excluded:
            continue
        pair = (item.get("factor"), item.get("effect"))
        if pair in _CAUTION:
            caution.append(_CAUTION[pair])
        if pair in _SUPPORT:
            support.append(_SUPPORT[pair])

    # Dette er faktorene rådgiveren faktisk brukte, ikke en ny vekting.
    for factor in evidence.get("quality_factors") or []:
        state, _, key = factor.partition("_")
        if key in _QUALITY and state in _STATE:
            age = ((brief.get("data_freshness") or {}).get(key) or {}).get("age_days")
            suffix = f" ({age} dager)" if state != "missing" and age is not None and age >= 0 else ""
            limitations.append(f"{_QUALITY[key]} {_STATE[state]}{suffix}.")
        elif factor == "low_data_quality_score":
            limitations.append("Rådgiveren har et begrenset datagrunnlag.")
        elif factor == "derived_metrics_incomplete":
            limitations.append("Ufullstendige beregninger har redusert sikkerheten i rådet.")

    inputs = (brief.get("decision_explanation") or {}).get("inputs") or []
    for item in inputs:
        if item.get("value") is None:
            if item.get("metric") == "hrv_delta_pct":
                limitations.append("HRV kan ikke sammenlignes med ditt vanlige nivå.")
            elif item.get("metric") == "readiness":
                limitations.append("Dagsform er ikke beregnet.")

    sync = quality.get("latest_sync") or {}
    if sync.get("status") == "failed":
        limitations.insert(0, "Siste aktivitetsimport var ikke fullstendig. Nye økter kan mangle.")
    elif sync.get("status") in {"queued", "processing"}:
        limitations.insert(0, "Aktivitetssynken er ikke ferdig. Rådet kan endre seg.")
    if quality["derived"]["status"] in {"incomplete", "degraded"} and (
        "derived_metrics_incomplete" not in (evidence.get("quality_factors") or [])
    ):
        limitations.append("Noen beregninger er ikke ferdige.")
    if quality["activity"]["unverified_dates"]:
        limitations.append("Ubekreftede dager kan skjule belastning. De er ikke nødvendigvis hviledager.")
    basis = quality.get("health_basis") or {}
    missing_labels = basis.get("labels") or []
    if missing_labels:
        names = ", ".join(missing_labels)
        if basis.get("needs_sync"):
            limitations.insert(0, f"Dagsrådet venter på fersk {names}.")
        else:
            limitations.append(f"Mangler for valgt dag: {names}.")
    body_battery = basis.get("body_battery")
    if isinstance(body_battery, (int, float)) and body_battery < 30:
        caution.append("Body Battery er lav.")
    sleep_score = basis.get("sleep_score")
    if isinstance(sleep_score, (int, float)) and sleep_score < 60:
        caution.append("Søvnscoren er lav.")
    for source in quality.get("sources", []):
        if source["key"] in {"sleep", "resting_heart_rate", "hrv", "body_battery"} and source["age_days"] != 0:
            if source["key"] in (basis.get("missing") or []):
                continue
            age = source["age_days"]
            detail = "mangler i perioden" if age is None else f"sist målt for {age} dag{'er' if age != 1 else ''} siden"
            limitations.append(f"{source['label']}: {detail}.")

    readiness_value = next(
        (item.get("value") for item in inputs if item.get("metric") == "readiness"),
        None,
    )
    if status in {"abstain", "insufficient_data"} or not rec.get("workout_type"):
        if isinstance(readiness_value, (int, float)) and readiness_value < 35:
            assessment = "Hvile er tryggest i dag"
            adjustment = (
                "Dagsformen er lav. Velg hvile, eller en kort og rolig restitusjonsøkt "
                "hvis du kjenner deg klar."
            )
        elif isinstance(readiness_value, (int, float)):
            assessment = "Rolig økt er det tryggeste valget"
            adjustment = (
                "Hold deg til rolig trening. Senk intensiteten hvis kroppen kjennes "
                "tyngre enn vanlig."
            )
        else:
            assessment = "Ingen entydig anbefaling"
            adjustment = "Vent på fersk søvn, HRV og Body Battery før du velger økt. Ved smerter kan du stå over."
    elif rec["workout_type"] == "rest":
        assessment = "Hvile er anbefalt"
        adjustment = "Kjenn etter på nytt før neste økt. Ved uvanlig tretthet eller smerter kan du stå over."
    else:
        assessment = "Forsiktig forslag" if status == "weak_preference" else "Anbefalt økt"
        adjustment = "Hvis oppvarmingen føles uvanlig tung, senk intensiteten eller avbryt økten."
    return {
        "assessment": assessment,
        "confidence_reduced": bool(evidence.get("confidence_reduced")),
        "supporting": list(dict.fromkeys(support)),
        "cautions": list(dict.fromkeys(caution)),
        "limitations": list(dict.fromkeys(limitations)),
        "since_yesterday": _comparison(brief, previous, excluded),
        "adjustment": adjustment,
    }
