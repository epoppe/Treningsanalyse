import unittest
from copy import deepcopy

from app.services.dashboard_advice import explain_advice


class DashboardAdviceTests(unittest.TestCase):
    def setUp(self):
        self.quality = {"activity": {"unverified_dates": []}, "derived": {"status": "fresh"}}
        self.brief = {
            "recommendation": {"workout_type": "threshold", "decision_status": "recommend"},
            "decision_trace": [
                {"factor": "readiness", "effect": "supports_training"},
                {"factor": "tsb", "effect": "supports_quality"},
                {"factor": "acwr_diagnostic", "effect": "diagnostic_only_not_primary_guardrail"},
                {"factor": "hrv_delta_pct", "effect": "allows_quality"},
            ],
        }

    def test_actual_effect_overrides_misleading_factor_code(self):
        self.brief["decision_explanation"] = {"guardrails": ["READINESS_REST", "FATIGUE_EXTREME"]}
        original = deepcopy(self.brief)
        advice = explain_advice(self.brief, self.quality)
        self.assertEqual(len(advice["supporting"]), 2)
        self.assertEqual(advice["cautions"], [])
        self.assertEqual(advice["limitations"], [])
        self.assertIsNone(advice["since_yesterday"])
        self.assertEqual(original, self.brief)

    def test_changed_type_without_evidence_does_not_invent_a_cause(self):
        previous = {"recommended_workout_type": "rest", "decision_status": "recommend"}
        comparison = explain_advice(self.brief, self.quality, previous)["since_yesterday"]
        self.assertTrue(comparison["changed"])
        self.assertEqual(comparison["changes"], [])

    def test_empty_database_does_not_turn_defaults_into_fatigue_or_readiness(self):
        self.quality["activity"]["with_load"] = 0
        self.brief["recommendation"]["decision_status"] = "abstain"
        self.brief["decision_trace"] = [
            {"factor": "readiness", "effect": "limits_intensity", "value": 50},
            {"factor": "tsb", "effect": "supports_quality", "value": 0},
            {"factor": "easy_volume_priority", "effect": "supports_quality"},
        ]
        previous = {
            "recommended_workout_type": "rest", "decision_status": "abstain",
            "decision_trace": {"items": [{"factor": "readiness", "effect": "supports_training"}]},
        }
        advice = explain_advice(self.brief, self.quality, previous)
        self.assertEqual(advice["supporting"], [])
        self.assertEqual(advice["cautions"], [])
        self.assertIn("Belastningsdata mangler", advice["limitations"][0])
        self.assertFalse(advice["since_yesterday"]["changed"])
        self.assertEqual(advice["since_yesterday"]["changes"], [])

    def test_material_change_can_occur_without_changing_workout(self):
        previous = {
            "recommended_workout_type": "threshold", "decision_status": "recommend",
            "input_context": {"context_summary": {"readiness": 65}},
        }
        self.brief["decision_explanation"] = {"inputs": [{"metric": "readiness", "value": 80}]}
        comparison = explain_advice(self.brief, self.quality, previous)["since_yesterday"]
        self.assertFalse(comparison["changed"])
        self.assertEqual(comparison["changes"], ["Dagsformen er høyere enn i går."])

    def test_abstain_distinguishes_missing_data_from_physiology(self):
        self.brief["recommendation"]["decision_status"] = "abstain"
        self.brief["decision_trace"] = []
        self.brief["decision_explanation"] = {"inputs": [
            {"metric": "hrv_delta_pct", "value": None}, {"metric": "readiness", "value": 0},
        ]}
        self.quality["latest_sync"] = {"status": "failed", "sync_status": "PARTIAL_SUCCESS"}
        self.quality["activity"]["unverified_dates"] = ["2026-08-20"]
        self.quality["derived"]["status"] = "incomplete"
        advice = explain_advice(self.brief, self.quality)
        self.assertEqual(advice["assessment"], "Hvile er tryggest i dag")
        self.assertEqual(advice["cautions"], [])
        self.assertEqual(len(advice["limitations"]), 4)
        self.assertIn("aktivitetsimport", advice["limitations"][0])
        self.assertIn("HRV kan ikke sammenlignes", advice["limitations"][1])
        self.assertFalse(advice["confidence_reduced"])

    def test_weak_preference_keeps_cautions_and_avoids_double_penalty(self):
        self.brief["recommendation"]["decision_status"] = "weak_preference"
        self.brief["decision_trace"].append({"factor": "hrv_delta_pct", "effect": "blocks_hard_session"})
        self.brief["evidence"] = {"quality_factors": ["derived_metrics_incomplete"], "confidence_reduced": True}
        self.quality["derived"]["status"] = "incomplete"
        self.quality["latest_sync"] = {"status": "completed", "sync_status": "PARTIAL_SUCCESS"}
        advice = explain_advice(self.brief, self.quality)
        self.assertEqual(advice["assessment"], "Forsiktig forslag")
        self.assertEqual(advice["cautions"], ["HRV ligger lavere enn vanlig for deg."])
        self.assertEqual(len(advice["limitations"]), 1)
        self.assertTrue(advice["confidence_reduced"])

    def test_rest_does_not_suggest_warming_up(self):
        self.brief["recommendation"]["workout_type"] = "rest"
        self.brief["decision_trace"] = [{"factor": "readiness", "effect": "requires_rest"}]
        self.quality["latest_sync"] = {"status": "processing"}
        advice = explain_advice(self.brief, self.quality)
        self.assertIn("hvile", advice["cautions"][0])
        self.assertIn("ikke ferdig", advice["limitations"][0])
        self.assertNotIn("oppvarming", advice["adjustment"])

    def test_rest_keeps_hrv_caution_in_the_explanation(self):
        self.brief["recommendation"] = {"workout_type": "rest", "decision_status": "recommend"}
        self.brief["decision_trace"] = [
            {"factor": "readiness", "effect": "requires_rest", "value": 10.6},
            {"factor": "hrv_delta_pct", "effect": "blocks_hard_session", "value": -14.7},
        ]
        advice = explain_advice(self.brief, self.quality)
        self.assertIn("Appens vurdering av dagsform er under hvilegrensen.", advice["cautions"])
        self.assertIn("HRV ligger lavere enn vanlig for deg.", advice["cautions"])

    def test_day_check_is_explained_with_concrete_answers(self):
        self.brief["recommendation"] = {
            "workout_type": "rest",
            "decision_status": "recommend",
            "day_check": {
                "recorded_at": "2027-01-01T14:08:02+00:00",
                "surplus": 2,
                "legs": "heavy",
                "pain": None,
                "illness": None,
                "available_minutes": 30,
            },
        }
        self.brief["decision_trace"] = [{"factor": "day_check", "effect": "self_report"}]
        advice = explain_advice(self.brief, self.quality)
        joined = " ".join(advice["cautions"] + advice["supporting"])
        self.assertIn("Opplevd overskudd er 2 av 5.", joined)
        self.assertIn("Beina er registrert som tunge eller støle.", joined)
        self.assertIn("Tilgjengelig tid er 30 minutter.", joined)
        self.assertNotIn("ukjent", joined.lower())

    def test_advice_waits_for_fresh_morning_health(self):
        self.quality["health_basis"] = {
            "needs_sync": True,
            "missing": ["sleep", "body_battery"],
            "labels": ["søvn", "Body Battery"],
            "sleep_score": None,
            "body_battery": None,
        }
        self.brief["recommendation"]["decision_status"] = "abstain"
        self.brief["decision_explanation"] = {"inputs": [{"metric": "readiness", "value": None}]}
        advice = explain_advice(self.brief, self.quality)
        self.assertEqual(advice["limitations"][0], "Dagsrådet venter på fersk søvn, Body Battery.")
        self.assertIn("Vent på fersk søvn", advice["adjustment"])
