"""Forklar den eksisterende beslutningen uten å beregne en ny anbefaling."""

# Samme faktor kan trekke i begge retninger. Bruk den registrerte effekten,
# ikke en antakelse om retningen basert på faktornavnet alene.
_SUPPORT = {
    ("readiness", "supports_training"): "Dagsformen taler for trening.",
    ("tsb", "supports_quality"): "Balansen mellom form og belastning gir rom for en kvalitetsøkt.",
    ("hard_session_spacing", "allows_quality"): "Det er gått nok tid siden siste registrerte harde økt.",
    ("easy_volume_7d", "supports_easy_volume"): "Du har fått mindre rolig trening enn planlagt den siste uken.",
    ("easy_volume_priority", "supports_easy_volume"): "Rolig mengdetrening er prioritert nå.",
    ("easy_volume_priority", "supports_quality"): "En kvalitetsøkt er prioritert nå.",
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


def explain_advice(brief: dict, quality: dict) -> dict:
    rec = brief.get("recommendation") or {}
    status = rec.get("decision_status")
    evidence = brief.get("evidence") or {}
    support, caution, limitations = [], [], []
    for item in brief.get("decision_trace") or []:
        pair = (item.get("factor"), item.get("effect"))
        if pair in _CAUTION:
            caution.append(_CAUTION[pair])
        if pair in _SUPPORT:
            support.append(_SUPPORT[pair])

    # Dette er faktorene rådgiveren faktisk brukte, ikke en ny vekting.
    for factor in evidence.get("quality_factors") or []:
        state, _, key = factor.partition("_")
        if key in _QUALITY and state in _STATE:
            limitations.append(f"{_QUALITY[key]} {_STATE[state]}.")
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

    if status in {"abstain", "insufficient_data"} or not rec.get("workout_type"):
        assessment = "Ingen entydig anbefaling"
        adjustment = "Vurder dagsformen før du velger. Ved uvanlig tretthet eller smerter kan du stå over."
    elif rec["workout_type"] == "rest":
        assessment = "Hvile er anbefalt"
        adjustment = "Vurder dagsformen på nytt før neste økt."
    else:
        assessment = "Forsiktig forslag" if status == "weak_preference" else "Anbefalt økt"
        adjustment = "Hvis oppvarmingen føles uvanlig tung, senk intensiteten eller avbryt økten."
    return {
        "assessment": assessment,
        "confidence_reduced": bool(evidence.get("confidence_reduced")),
        "supporting": list(dict.fromkeys(support)),
        "cautions": list(dict.fromkeys(caution)),
        "limitations": list(dict.fromkeys(limitations)),
        "adjustment": adjustment,
    }
