"""Eksplorativ dose-respons for antall VO2-intervalløkter og fart ved samme puls.

Bruker bare ferdigberegnede VO2-blokker. Leser ikke databasen, FIT-filer
eller aktivitetsdetaljer, klassifiserer ikke på nytt og beregner ikke
optimal VO2-frekvens.
"""

from __future__ import annotations

from typing import Any, Optional

from .session_frequency_dose_response import (
    FREQUENCY_LOAD_WEEKS,
    FREQUENCY_MINIMUM_BLOCKS,
    FREQUENCY_MINIMUM_COMPARISON_GROUP_SIZE,
    analyze_session_frequency_dose_response,
    frequency_group,
)

VO2_MINIMUM_BLOCKS = FREQUENCY_MINIMUM_BLOCKS
VO2_MINIMUM_COMPARISON_GROUP_SIZE = FREQUENCY_MINIMUM_COMPARISON_GROUP_SIZE
VO2_LOAD_WEEKS = FREQUENCY_LOAD_WEEKS

GROUP_ZERO = "ZERO"
GROUP_ONE_TO_TWO = "ONE_TO_TWO"
GROUP_THREE_TO_FOUR = "THREE_TO_FOUR"
GROUP_FIVE_OR_MORE = "FIVE_OR_MORE"

ZERO_MIN_SESSIONS = 0
ZERO_MAX_SESSIONS = 0
ONE_TO_TWO_MIN_SESSIONS = 1
ONE_TO_TWO_MAX_SESSIONS = 2
THREE_TO_FOUR_MIN_SESSIONS = 3
THREE_TO_FOUR_MAX_SESSIONS = 4
FIVE_OR_MORE_MIN_SESSIONS = 5

GROUP_BOUNDS = (
    (GROUP_ZERO, ZERO_MIN_SESSIONS, ZERO_MAX_SESSIONS),
    (GROUP_ONE_TO_TWO, ONE_TO_TWO_MIN_SESSIONS, ONE_TO_TWO_MAX_SESSIONS),
    (GROUP_THREE_TO_FOUR, THREE_TO_FOUR_MIN_SESSIONS, THREE_TO_FOUR_MAX_SESSIONS),
    (GROUP_FIVE_OR_MORE, FIVE_OR_MORE_MIN_SESSIONS, None),
)
GROUP_IDS = tuple(group_id for group_id, _minimum, _maximum in GROUP_BOUNDS)

DOSE_METHOD = (
    "Gyldige VO2-blokker grupperes etter antall identifiserte VO2-intervalløkter i den samme 28-dagers belastningsperioden. "
    "Gruppegrensene er faste: 0, 1–2, 3–4 og 5 eller flere økter. "
    "Grensene tilpasses ikke observert prestasjonsendring, og grupper slås ikke sammen etter resultat. "
    "Faktisk antall VO2-økter er den primære eksponeringsvariabelen. Ukentlig frekvens er antall økter delt på fire. "
    "Median antall terskeløkter og median ukentlig TSS vises for å synliggjøre treningssammensetningen. "
    "Median prosentvis fartsendring er det primære resultatet i hver gruppe. "
    "Kvartilene q1 og q3 bruker lineær interpolasjon med rang (n-1)*p, samme metode som segmenthistorikken. "
    "Tilgrensende grupper sammenlignes bare når begge har minst 3 gyldige blokker. "
    "En tom mellomliggende gruppe hoppes ikke over. "
    "Sensitiviteten beregnes for grupper med minst 3 blokker ved å fjerne én blokk om gangen, med uendrede gruppegrenser. "
    "Analysen beregner ikke optimal VO2-frekvens."
)

DOSE_LIMITATIONS = (
    "Analysen er eksplorativ og beskriver historiske forskjeller mellom egne frekvensgrupper. "
    "Flere VO2-økter kan også innebære høyere samlet treningsbelastning eller et annet antall terskeløkter, "
    "så analysen isolerer ikke effekten av VO2-treningen. "
    "Antall VO2-økter sier ikke hvor lenge arbeidsdragene varte eller hvor mye tid som faktisk ble tilbrakt nær maksimalt oksygenopptak. "
    "Ingen identifiserte VO2-økter er ikke alltid dokumentert fravær når deler av treningen mangler klassifisering. "
    "Ukjente aktiviteter kan inneholde intervalltrening. "
    "Leave-one-out-intervallet er en følsomhetsanalyse, ikke et statistisk konfidensintervall. "
    "Sammenlignbare grupper betyr bare at den operative minimumsgrensen er oppfylt, ikke statistisk signifikans, kausalitet eller høy evidens. "
    "Analysen rangerer ikke grupper og gir ingen treningsanbefaling."
)


def vo2_frequency_group(session_count: int) -> Optional[str]:
    """Plasser et helt, ikke-negativt antall VO2-økter i den faste gruppen."""
    return frequency_group(session_count, GROUP_BOUNDS)


def analyze_vo2_dose_response(valid_blocks: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Grupper ferdigberegnede VO2-blokker etter fast øktfrekvens og oppsummer fartsendringen."""
    return analyze_session_frequency_dose_response(
        valid_blocks,
        valid_key="vo2_valid",
        count_key="vo2_session_count",
        group_bounds=GROUP_BOUNDS,
        median_count_field="median_vo2_session_count",
        median_weekly_field="median_vo2_sessions_per_week",
        comparison_count_field="median_vo2_session_count_difference",
        zero_unknown_flag="ZERO_VO2_WITH_UNKNOWN_ACTIVITIES",
        method=DOSE_METHOD,
        limitations=DOSE_LIMITATIONS,
        exposure_unit="vo2_sessions_per_28_days",
        extra_median_fields=(("threshold_session_count", "median_threshold_session_count"),),
        extra_comparison_fields=(
            ("median_threshold_session_count", "median_threshold_session_count_difference"),
        ),
    )
