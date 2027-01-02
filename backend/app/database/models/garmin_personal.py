"""Kontekstdata fra Garmin Personal API, adskilt fra produksjonsgrunnlaget."""

from sqlalchemy import Column, Date, DateTime, Float, Integer, JSON, String, UniqueConstraint
from sqlalchemy.sql import func

from .base import Base


class GarminPersonalHrZone(Base):
    """Øyeblikksbilde av konfigurerte pulssoner. Skrives ikke tilbake på gamle økter."""

    __tablename__ = "garmin_personal_hr_zones"
    __table_args__ = (
        UniqueConstraint("sport", "snapshot_key", name="uq_garmin_personal_hr_zone_snapshot"),
    )

    id = Column(Integer, primary_key=True, index=True)
    sport = Column(String(32), nullable=False, index=True)
    snapshot_key = Column(String(64), nullable=False)
    training_method = Column(String(32), nullable=True)
    zone1_floor = Column(Integer, nullable=True)
    zone2_floor = Column(Integer, nullable=True)
    zone3_floor = Column(Integer, nullable=True)
    zone4_floor = Column(Integer, nullable=True)
    zone5_floor = Column(Integer, nullable=True)
    max_heart_rate_used = Column(Integer, nullable=True)
    resting_heart_rate_used = Column(Integer, nullable=True)
    lactate_threshold_heart_rate_used = Column(Integer, nullable=True)
    resting_hr_auto_update_used = Column(Integer, nullable=True)
    unit = Column(String(16), nullable=True)
    unit_status = Column(String(32), nullable=False, default="undocumented")
    source = Column(String(64), nullable=False)
    source_endpoint = Column(String(255), nullable=False)
    fetched_at = Column(DateTime, nullable=False, default=func.now())
    payload = Column(JSON, nullable=True)


class GarminPersonalWeight(Base):
    """Vektmålinger fra Personal API. Brukes ikke av prestasjonsberegninger."""

    __tablename__ = "garmin_personal_weight"
    __table_args__ = (
        UniqueConstraint("source", "record_key", name="uq_garmin_personal_weight_record"),
    )

    id = Column(Integer, primary_key=True, index=True)
    record_key = Column(String(128), nullable=False)
    calendar_date = Column(Date, nullable=False, index=True)
    measured_at_utc = Column(DateTime, nullable=True)
    weight_kg = Column(Float, nullable=True)
    bmi = Column(Float, nullable=True)
    body_fat = Column(Float, nullable=True)
    body_water = Column(Float, nullable=True)
    bone_mass_raw = Column(Integer, nullable=True)
    muscle_mass_raw = Column(Integer, nullable=True)
    visceral_fat = Column(Integer, nullable=True)
    metabolic_age = Column(Float, nullable=True)
    composition_unit_status = Column(String(32), nullable=False, default="undocumented")
    source = Column(String(64), nullable=False)
    source_endpoint = Column(String(255), nullable=False)
    fetched_at = Column(DateTime, nullable=False, default=func.now())


class GarminPersonalWorkout(Base):
    """Planlagt treningsøkt knyttet til en aktivitet. Ikke rekonstruert fra FIT."""

    __tablename__ = "garmin_personal_workouts"
    __table_args__ = (
        UniqueConstraint("activity_id", "workout_index", name="uq_garmin_personal_workout_activity_index"),
    )

    id = Column(Integer, primary_key=True, index=True)
    activity_id = Column(String(255), nullable=False, index=True)
    workout_index = Column(Integer, nullable=False)
    workout_name = Column(String(255), nullable=True)
    sport = Column(String(64), nullable=True)
    manufacturer = Column(String(64), nullable=True)
    time_created = Column(String(64), nullable=True)
    workout_phrase = Column(String(255), nullable=True)
    steps = Column(JSON, nullable=True)
    link_status = Column(String(32), nullable=False, default="linked")
    source = Column(String(64), nullable=False)
    source_endpoint = Column(String(255), nullable=False)
    fetched_at = Column(DateTime, nullable=False, default=func.now())


class GarminPersonalActivityWorkoutCheck(Base):
    """Registrerer at workout-endepunktet er lest, også når listen er tom."""

    __tablename__ = "garmin_personal_workout_checks"

    activity_id = Column(String(255), primary_key=True)
    workout_count = Column(Integer, nullable=False, default=0)
    source = Column(String(64), nullable=False)
    source_endpoint = Column(String(255), nullable=False)
    fetched_at = Column(DateTime, nullable=False, default=func.now())


class GarminPersonalSleepExtra(Base):
    """Søvnbehov og lurer. Nattlig søvntid og lurer holdes adskilt."""

    __tablename__ = "garmin_personal_sleep_extras"

    calendar_date = Column(Date, primary_key=True)
    sleep_time_seconds = Column(Integer, nullable=True)
    nap_time_seconds = Column(Integer, nullable=True)
    sleep_need_baseline = Column(Integer, nullable=True)
    sleep_need_actual = Column(Integer, nullable=True)
    sleep_need_unit_status = Column(String(32), nullable=False, default="undocumented")
    sleep_window_confirmation = Column(String(64), nullable=True)
    sleep_from_device = Column(Integer, nullable=True)
    naps = Column(JSON, nullable=True)
    source = Column(String(64), nullable=False)
    source_endpoint = Column(String(255), nullable=False)
    fetched_at = Column(DateTime, nullable=False, default=func.now())
