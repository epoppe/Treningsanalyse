"""Persistente tabeller for personlig rekordarkiv."""

from sqlalchemy import Boolean, Column, Date, DateTime, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint

from .base import Base


class RecordDefinition(Base):
    __tablename__ = "record_definitions"

    record_definition_id = Column(String(80), primary_key=True)
    name = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    category = Column(String(40), nullable=False, index=True)
    sport_type = Column(String(40), nullable=False, default="running")
    metric = Column(String(40), nullable=False)
    optimization_direction = Column(String(16), nullable=False)
    distance_m = Column(Float, nullable=True)
    duration_seconds = Column(Float, nullable=True)
    minimum_prior_distance_m = Column(Float, nullable=True)
    minimum_prior_duration_seconds = Column(Float, nullable=True)
    maximum_average_hr = Column(Float, nullable=True)
    target_speed = Column(Float, nullable=True)
    speed_tolerance = Column(Float, nullable=True)
    route_id = Column(String(40), nullable=True)
    segment_id = Column(String(40), nullable=True)
    direction = Column(String(16), nullable=True)
    start_type = Column(String(30), nullable=True)
    quality_policy = Column(String(30), nullable=True)
    time_basis = Column(String(20), nullable=True)
    adjustment_type = Column(String(40), nullable=True)
    definition_version = Column(String(30), nullable=False)
    payload = Column(JSON, nullable=True)


class RecordCandidate(Base):
    __tablename__ = "record_candidates"
    __table_args__ = (
        UniqueConstraint("record_definition_id", "activity_id", "effort_key", name="uq_record_candidate_effort"),
    )

    candidate_id = Column(String(40), primary_key=True)
    record_definition_id = Column(String(80), ForeignKey("record_definitions.record_definition_id"), nullable=False, index=True)
    activity_id = Column(String(255), ForeignKey("activities.activity_id"), nullable=False, index=True)
    effort_id = Column(String(40), nullable=True)
    effort_key = Column(String(80), nullable=False, default="best")
    activity_date = Column(Date, nullable=False, index=True)
    start_timestamp = Column(DateTime, nullable=True)
    end_timestamp = Column(DateTime, nullable=True)
    start_elapsed_s = Column(Float, nullable=True)
    end_elapsed_s = Column(Float, nullable=True)
    start_distance_m = Column(Float, nullable=True)
    end_distance_m = Column(Float, nullable=True)
    elapsed_seconds = Column(Float, nullable=True)
    moving_seconds = Column(Float, nullable=True)
    distance_m = Column(Float, nullable=True)
    metric_value = Column(Float, nullable=True)
    average_hr = Column(Float, nullable=True)
    maximum_hr = Column(Float, nullable=True)
    average_speed = Column(Float, nullable=True)
    average_power = Column(Float, nullable=True)
    temperature = Column(Float, nullable=True)
    elevation_gain = Column(Float, nullable=True)
    elevation_loss = Column(Float, nullable=True)
    quality_status = Column(String(30), nullable=False, index=True)
    quality_flags = Column(JSON, nullable=True)
    source_type = Column(String(40), nullable=False)
    source_data_hash = Column(String(64), nullable=True)
    algorithm_version = Column(String(30), nullable=False)
    definition_version = Column(String(30), nullable=False)
    model_version = Column(String(40), nullable=True)
    prior_distance_m = Column(Float, nullable=True)
    prior_elapsed_s = Column(Float, nullable=True)
    created_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, nullable=True)


class RecordHistory(Base):
    __tablename__ = "record_history"

    id = Column(Integer, primary_key=True, autoincrement=True)
    record_definition_id = Column(String(80), nullable=False, index=True)
    candidate_id = Column(String(40), nullable=False, index=True)
    activity_id = Column(String(255), nullable=False)
    achieved_date = Column(Date, nullable=False, index=True)
    metric_value = Column(Float, nullable=False)
    previous_value = Column(Float, nullable=True)
    improvement = Column(Float, nullable=True)
    improvement_pct = Column(Float, nullable=True)
    event_type = Column(String(40), nullable=False)
    created_at = Column(DateTime, nullable=True)


class RecordAchievement(Base):
    __tablename__ = "record_achievements"
    __table_args__ = (UniqueConstraint("event_key", name="uq_record_achievement_event"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    event_key = Column(String(120), nullable=False)
    event_type = Column(String(40), nullable=False, index=True)
    record_definition_id = Column(String(80), nullable=False, index=True)
    candidate_id = Column(String(40), nullable=False)
    activity_id = Column(String(255), nullable=False, index=True)
    achieved_date = Column(Date, nullable=False, index=True)
    priority = Column(Integer, nullable=False, default=10)
    title = Column(String(240), nullable=False)
    detail = Column(Text, nullable=True)
    historical = Column(Boolean, nullable=False, default=False)
    dashboard_visible = Column(Boolean, nullable=False, default=False)
    badges = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=True)
    detected_at = Column(DateTime, nullable=True)


class RecordOverride(Base):
    __tablename__ = "record_overrides"

    id = Column(Integer, primary_key=True, autoincrement=True)
    candidate_id = Column(String(40), nullable=False, index=True)
    action = Column(String(40), nullable=False)
    category = Column(String(40), nullable=True)
    start_type = Column(String(30), nullable=True)
    comment = Column(Text, nullable=True)
    active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=True)


class RecordProcessingState(Base):
    __tablename__ = "record_processing_state"

    activity_id = Column(String(255), primary_key=True)
    status = Column(String(30), nullable=False, index=True)
    source_data_hash = Column(String(64), nullable=True)
    algorithm_version = Column(String(30), nullable=True)
    candidate_count = Column(Integer, nullable=False, default=0)
    error = Column(Text, nullable=True)
    updated_at = Column(DateTime, nullable=True)


class RecordMilestone(Base):
    __tablename__ = "record_milestones"

    milestone_id = Column(String(80), primary_key=True)
    distance_m = Column(Float, nullable=False)
    threshold_seconds = Column(Float, nullable=False)
    comparison = Column(String(20), nullable=False, default="UNDER")
    user_defined = Column(Boolean, nullable=False, default=False)
    first_candidate_id = Column(String(40), nullable=True)
    first_activity_id = Column(String(255), nullable=True)
    first_date = Column(Date, nullable=True)
    uncertain = Column(Boolean, nullable=False, default=False)


class RecordAthleteProfile(Base):
    __tablename__ = "record_athlete_profile"

    id = Column(Integer, primary_key=True)
    birth_date = Column(Date, nullable=True)
    birth_date_source = Column(String(40), nullable=True)
    favorite_distances = Column(JSON, nullable=True)
    notify_categories = Column(JSON, nullable=True)
    updated_at = Column(DateTime, nullable=True)


class RecordIndexJob(Base):
    __tablename__ = "record_index_jobs"

    job_id = Column(String(40), primary_key=True)
    status = Column(String(32), nullable=False)
    processed = Column(Integer, nullable=False, default=0)
    remaining = Column(Integer, nullable=False, default=0)
    skipped = Column(Integer, nullable=False, default=0)
    candidates = Column(Integer, nullable=False, default=0)
    accepted = Column(Integer, nullable=False, default=0)
    review = Column(Integer, nullable=False, default=0)
    failed = Column(Integer, nullable=False, default=0)
    failed_activity_ids = Column(JSON, nullable=True)
    error_categories = Column(JSON, nullable=True)
    checkpoint_activity_id = Column(String(255), nullable=True)
    algorithm_version = Column(String(30), nullable=True)
    started_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)
    message = Column(Text, nullable=True)
