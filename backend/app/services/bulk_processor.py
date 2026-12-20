"""
Bulk Processing Service for Treningsanalyse
Handles batch operations for power, TSS, and other calculations
"""
from datetime import datetime
import logging
from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session, defer
from sqlalchemy import and_

from ..database.models.activity import Activity, ActivityType
from ..storage import DataStorage
from .activity_time import activity_local_date
from .power_service import PowerService
from .training_stress_service import TrainingStressService, persist_activity_load
from ..cache.cache_manager import get_cache_manager
from ..config import settings

logger = logging.getLogger(__name__)

class BulkProcessor:
    """Handles bulk processing of activities for better performance"""
    
    def __init__(self, db: Session, storage: Optional[DataStorage] = None):
        self.db = db
        self.storage = storage or DataStorage(settings.DATA_DIR)
        self.power_service = PowerService(self.storage)
        self.cache = get_cache_manager()
    
    async def bulk_calculate_power(
        self, 
        activity_ids: Optional[List[str]] = None,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        only_missing: bool = True,
        limit: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Beregn power for flere aktiviteter i bulk
        
        Args:
            activity_ids: Spesifikke aktivitets-IDer (valgfritt)
            start_date: Start dato for periode (valgfritt)
            end_date: Slutt dato for periode (valgfritt)
            only_missing: Kun beregn for aktiviteter som mangler power
            limit: Maksimalt antall aktiviteter å prosessere
            
        Returns:
            Dict med statistikk over prosessering
        """
        logger.info("🔧 Starter bulk power-beregning...")
        
        # Bygg query
        query = self.db.query(Activity).options(defer(Activity.detailed_metrics)).join(ActivityType).filter(
            ActivityType.type_key == 'running'  # Kun løping
        )
        
        # Filtrer på IDs hvis spesifisert
        if activity_ids is not None:
            query = query.filter(Activity.activity_id.in_(activity_ids))
        
        # Filtrer på dato hvis spesifisert
        if start_date:
            query = query.filter(Activity.start_time >= start_date)
        if end_date:
            query = query.filter(Activity.start_time <= end_date)
        
        # Kun aktiviteter som mangler power
        if only_missing:
            query = query.filter(Activity.average_power.is_(None))
        
        # Limit
        if limit:
            query = query.limit(limit)
        
        activities = query.all()
        total_count = len(activities)
        
        if total_count == 0:
            logger.info("✅ Ingen aktiviteter trenger power-beregning")
            return {
                'total': 0,
                'processed': 0,
                'cached': 0,
                'calculated': 0,
                'failed': 0
            }
        
        logger.info(f"📊 Fant {total_count} aktiviteter som trenger power-beregning")
        
        # Process i batches for bedre ytelse
        batch_size = 50
        processed = 0
        preserved = 0
        calculated = 0
        failed = 0
        
        for i in range(0, total_count, batch_size):
            batch = activities[i:i + batch_size]
            logger.info(f"⚙️ Prosesserer batch {i//batch_size + 1}/{(total_count + batch_size - 1)//batch_size}")
            
            changed_ids = []
            for activity in batch:
                processed += 1
                if activity.average_power is not None:
                    # Ingen sikker kildeklassifisering av historiske wattverdier.
                    preserved += 1
                    continue
                activity_id = activity.activity_id
                try:
                    # Bare PowerService kjenner FIT-, profil- og algoritmeavhengighetene.
                    result = self.power_service.calculate_activity_power(
                        int(activity_id), self.db, commit=False
                    )
                    if result is not None:
                        changed_ids.append(activity_id)
                    else:
                        failed += 1
                except Exception as e:
                    logger.warning(f"❌ Feil ved power-beregning for {activity_id}: {e}")
                    failed += 1
            
            # Commit batch
            try:
                self.db.commit()
                logger.info(f"✅ Batch committed: {processed}/{total_count}")
            except Exception as e:
                logger.error(f"❌ Feil ved commit av batch: {e}")
                self.db.rollback()
                failed += len(changed_ids)
                continue
            calculated += len(changed_ids)
            for activity_id in changed_ids:
                self.cache.invalidate_activity(activity_id, cache_types=["power"])
        
        result = {
            'total': total_count,
            'processed': processed,
            'cached': 0,
            'preserved': preserved,
            'calculated': calculated,
            'failed': failed
        }
        
        logger.info(f"✅ Bulk power-beregning fullført: {result}")
        return result
    
    async def bulk_calculate_tss(
        self,
        activity_ids: Optional[List[str]] = None,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        only_missing: bool = True,
        limit: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Beregn TSS for flere aktiviteter i bulk
        
        Args:
            activity_ids: Spesifikke aktivitets-IDer (valgfritt)
            start_date: Start dato for periode (valgfritt)
            end_date: Slutt dato for periode (valgfritt)
            only_missing: Kun beregn for aktiviteter som mangler TSS
            limit: Maksimalt antall aktiviteter å prosessere
            
        Returns:
            Dict med statistikk over prosessering
        """
        logger.info("🔧 Starter bulk TSS-beregning...")
        
        # Bygg query
        query = self.db.query(Activity).options(defer(Activity.detailed_metrics))
        
        # Filtrer på IDs hvis spesifisert
        if activity_ids is not None:
            query = query.filter(Activity.activity_id.in_(activity_ids))
        
        # Filtrer på dato hvis spesifisert
        if start_date:
            query = query.filter(Activity.start_time >= start_date)
        if end_date:
            query = query.filter(Activity.start_time <= end_date)
        
        # Kun aktiviteter som mangler TSS
        if only_missing:
            query = query.filter(Activity.training_stress_score.is_(None))
        
        # Limit
        if limit:
            query = query.limit(limit)
        
        activities = query.all()
        total_count = len(activities)
        
        if total_count == 0:
            logger.info("✅ Ingen aktiviteter trenger TSS-beregning")
            return {
                'total': 0,
                'processed': 0,
                'cached': 0,
                'calculated': 0,
                'failed': 0
            }
        
        logger.info(f"📊 Fant {total_count} aktiviteter som trenger TSS-beregning")
        
        # Samme kildevalg, historikk og proveniens som synk. Oppdater dagskjeden
        # én gang og i samme transaksjon, ikke én full gjennomgang per batch.
        changed_ids = []
        through = None
        unavailable = 0
        try:
            for activity in activities:
                if not persist_activity_load(self.db, activity):
                    continue
                changed_ids.append(activity.activity_id)
                if activity.training_stress_score is None:
                    unavailable += 1
                if activity.start_time is not None:
                    day = activity_local_date(activity)
                    through = max(through, day) if through else day
            if through:
                TrainingStressService(self.db).refresh_daily_load(through)
            if changed_ids:
                self.db.commit()
        except Exception:
            self.db.rollback()
            logger.exception("Kunne ikke lagre TSS og dagsbelastning")
            return {"total": total_count, "processed": 0, "cached": 0, "calculated": 0, "failed": total_count}

        for activity_id in changed_ids:
            self.cache.invalidate_activity(activity_id, cache_types=["tss"])

        result = {
            'total': total_count,
            'processed': total_count,
            'cached': total_count - len(changed_ids),
            'calculated': len(changed_ids) - unavailable,
            'unavailable': unavailable,
            'failed': 0,
        }
        
        logger.info(f"✅ Bulk TSS-beregning fullført: {result}")
        return result
    
    async def bulk_update_from_cache(self) -> Dict[str, Any]:
        """
        Oppdater database med cached verdier
        Nyttig for å persistere cache-data til database
        
        Returns:
            Dict med statistikk
        """
        logger.info("🔄 Oppdaterer database fra cache...")
        
        # Dette ville kreve å hente alle keys fra Redis
        # For nå, returnerer vi bare en placeholder
        # I produksjon, implementer med Redis SCAN
        
        return {
            'status': 'not_implemented',
            'message': 'Implementer med Redis SCAN for produksjon'
        }
    
    def get_activities_needing_calculation(
        self,
        calculation_type: str,
        limit: int = 100
    ) -> List[Activity]:
        """
        Finn aktiviteter som mangler beregninger
        
        Args:
            calculation_type: 'power', 'tss', 'negative_split', etc.
            limit: Maksimalt antall å returnere
            
        Returns:
            Liste med aktiviteter
        """
        query = self.db.query(Activity)
        
        if calculation_type == 'power':
            query = query.join(ActivityType).filter(
                and_(
                    ActivityType.type_key == 'running',
                    Activity.average_power.is_(None)
                )
            )
        elif calculation_type == 'tss':
            query = query.filter(Activity.training_stress_score.is_(None))
        elif calculation_type == 'negative_split':
            query = query.filter(Activity.negative_split_percent.is_(None))
        elif calculation_type == 'decoupling':
            query = query.filter(Activity.decoupling_percent.is_(None))
        
        return query.limit(limit).all()
















