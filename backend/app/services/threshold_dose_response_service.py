"""Eksplorativ dose-respons for antall terskeløkter og fart ved samme puls.

Bruker bare ferdigberegnede terskelblokker. Leser ikke databasen, FIT-filer
eller aktivitetsdetaljer, klassifiserer ikke på nytt og beregner ikke
optimal terskelfrekvens.
"""

from __future__ import annotations

from typing import Any, Optional

from .session_frequency_dose_response import (
    FREQUENCY_LIMITED_MAX_COUNT,
    FREQUENCY_LOAD_WEEKS,
    FREQUENCY_MINIMUM_BLOCKS,
    FREQUENCY_MINIMUM_COMPARISON_GROUP_SIZE,
    FREQUENCY_SINGLE_OBSERVATION_COUNT,
    FREQUENCY_VERY_LIMITED_COUNT,
    analyze_session_frequency_dose_response,
    frequency_group,
)

THRESHOLD_MINIMUM_BLOCKS = FREQUENCY_MINIMUM_BLOCKS
THRESHOLD_MINIMUM_COMPARISON_GROUP_SIZE = FREQUENCY_MINIMUM_COMPARISON_GROUP_SIZE
THRESHOLD_LOAD_WEEKS = FREQUENCY_LOAD_WEEKS
THRESHOLD_SINGLE_OBSERVATION_COUNT = FREQUENCY_SINGLE_OBSERVATION_COUNT
THRESHOLD_VERY_LIMITED_COUNT = FREQUENCY_VERY_LIMITED_COUNT
THRESHOLD_LIMITED_MAX_COUNT = FREQUENCY_LIMITED_MAX_COUNT

GROUP_ZERO = "ZERO"
GROUP_ONE_TO_TWO = "ONE_TO_TWO"
GROUP_THREE_TO_FOUR = "THREE_TO_FOUR"
GROUP_FIVE_TO_SIX = "FIVE_TO_SIX"
GROUP_SEVEN_TO_EIGHT = "SEVEN_TO_EIGHT"
GROUP_NINE_OR_MORE = "NINE_OR_MORE"

ZERO_MIN_SESSIONS = 0
ZERO_MAX_SESSIONS = 0
ONE_TO_TWO_MIN_SESSIONS = 1
ONE_TO_TWO_MAX_SESSIONS = 2
THREE_TO_FOUR_MIN_SESSIONS = 3
THREE_TO_FOUR_MAX_SESSIONS = 4
FIVE_TO_SIX_MIN_SESSIONS = 5
FIVE_TO_SIX_MAX_SESSIONS = 6
SEVEN_TO_EIGHT_MIN_SESSIONS = 7
SEVEN_TO_EIGHT_MAX_SESSIONS = 8
NINE_OR_MORE_MIN_SESSIONS = 9

GROUP_BOUNDS = (
    (GROUP_ZERO, ZERO_MIN_SESSIONS, ZERO_MAX_SESSIONS),
    (GROUP_ONE_TO_TWO, ONE_TO_TWO_MIN_SESSIONS, ONE_TO_TWO_MAX_SESSIONS),
    (GROUP_THREE_TO_FOUR, THREE_TO_FOUR_MIN_SESSIONS, THREE_TO_FOUR_MAX_SESSIONS),
    (GROUP_FIVE_TO_SIX, FIVE_TO_SIX_MIN_SESSIONS, FIVE_TO_SIX_MAX_SESSIONS),
    (GROUP_SEVEN_TO_EIGHT, SEVEN_TO_EIGHT_MIN_SESSIONS, SEVEN_TO_EIGHT_MAX_SESSIONS),
    (GROUP_NINE_OR_MORE, NINE_OR_MORE_MIN_SESSIONS, None),
)
GROUP_IDS = tuple(group_id for group_id, _minimum, _maximum in GROUP_BOUNDS)

DOSE_METHOD = (
    "Gyldige terskelblokker grupperes etter antall identifiserte terskeløkter i den samme 28-dagers belastningsperioden. "
    "Gruppegrensene er faste: 0, 1–2, 3–4, 5–6, 7–8 og 9 eller flere økter. "
    "Grensene tilpasses ikke observert prestasjonsendring, og grupper slås ikke sammen etter resultat. "
    "Faktisk antall økter er den primære eksponeringsvariabelen. Ukentlig frekvens er antall økter delt på fire. "
    "Median prosentvis fartsendring er det primære resultatet i hver gruppe. "
    "Kvartilene q1 og q3 bruker lineær interpolasjon med rang (n-1)*p, samme metode som segmenthistorikken. "
    "Tilgrensende grupper sammenlignes bare når begge har minst 3 gyldige blokker. "
    "En tom mellomliggende gruppe hoppes ikke over. "
    "Sensitiviteten beregnes for grupper med minst 3 blokker ved å fjerne én blokk om gangen, med uendrede gruppegrenser. "
    "Analysen beregner ikke optimal terskelfrekvens."
)

DOSE_LIMITATIONS = (
    "Analysen er eksplorativ og beskriver historiske forskjeller mellom egne frekvensgrupper. "
    "Flere terskeløkter kan også innebære høyere samlet treningsbelastning, så analysen isolerer ikke effekten av terskeltreningen. "
    "Antall terskeløkter sier ikke hvor lenge hver økt varte eller hvor mye tid som faktisk ble tilbrakt ved terskelintensitet. "
    "Ingen identifiserte terskeløkter er ikke alltid dokumentert fravær når deler av treningen mangler klassifisering. "
    "Leave-one-out-intervallet er en følsomhetsanalyse, ikke et statistisk konfidensintervall. "
    "Sammenlignbare grupper betyr bare at den operative minimumsgrensen er oppfylt, ikke statistisk signifikans, kausalitet eller høy evidens. "
    "Analysen rangerer ikke grupper og gir ingen treningsanbefaling."
)


def threshold_frequency_group(session_count: int) -> Optional[str]:
    """Plasser et helt, ikke-negativt antall terskeløkter i den faste gruppen."""
    return frequency_group(session_count, GROUP_BOUNDS)


def analyze_threshold_dose_response(valid_blocks: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Grupper ferdigberegnede terskelblokker etter fast øktfrekvens og oppsummer fartsendringen."""
    return analyze_session_frequency_dose_response(
        valid_blocks,
        valid_key="threshold_valid",
        count_key="threshold_session_count",
        group_bounds=GROUP_BOUNDS,
        median_count_field="median_threshold_session_count",
        median_weekly_field="median_threshold_sessions_per_week",
        comparison_count_field="median_session_count_difference",
        zero_unknown_flag="ZERO_THRESHOLD_WITH_UNKNOWN_ACTIVITIES",
        method=DOSE_METHOD,
        limitations=DOSE_LIMITATIONS,
        exposure_unit="threshold_sessions_per_28_days",
    )
