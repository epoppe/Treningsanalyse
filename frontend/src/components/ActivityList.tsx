'use client';

import { memo } from 'react';
import { Activity } from '../types';
import ActivityCard from './ActivityCard';
import VirtualizedActivityList from './VirtualizedActivityList';
import { useActivityHrv } from '@/hooks/useActivityHrv';

const VIRTUALIZE_THRESHOLD = 40;

interface ActivityListProps {
  activities: Activity[];
}

const ActivityList: React.FC<ActivityListProps> = ({ activities }) => {
  const { hrvData, isLoadingHrv } = useActivityHrv(activities);

  if (activities.length === 0) {
    return (
      <div
        className="rounded-2xl border border-dashed border-border/70 bg-muted/40 p-10 text-center text-sm text-muted-foreground"
        style={{
          border: '1px dashed rgba(148, 163, 184, 0.6)',
          borderRadius: '16px',
          padding: '2.5rem',
          textAlign: 'center',
          color: '#64748b',
        }}
      >
        <h3 className="text-base font-semibold text-foreground" style={{ color: '#0f172a', fontSize: '1rem', fontWeight: 600 }}>
          Ingen aktiviteter å vise
        </h3>
        <p className="mt-2 max-w-md mx-auto" style={{ marginTop: '0.75rem', maxWidth: '32rem', marginLeft: 'auto', marginRight: 'auto' }}>
          Juster filtrene ovenfor for å se aktiviteter eller synkroniser nye økter.
        </p>
      </div>
    );
  }

  if (activities.length >= VIRTUALIZE_THRESHOLD) {
    return <VirtualizedActivityList activities={activities} />;
  }

  // Beregn forrige gyldige VO2 Max-verdi for hver aktivitet
  const getPreviousValidVO2Max = (currentIndex: number): number | undefined => {
    // Gå bakover gjennom aktivitetene for å finne forrige gyldige VO2 Max-verdi
    for (let i = currentIndex - 1; i >= 0; i--) {
      const prevActivity = activities[i];
      const typeKey = prevActivity.activityType?.typeKey?.toLowerCase() || '';
      const isRunningActivity = typeKey === 'running' || typeKey === 'treadmill_running';
      
      if (isRunningActivity) {
        const effectiveVo2Max = prevActivity.vO2MaxPreciseValue ?? prevActivity.vO2MaxValue;
        if (effectiveVo2Max != null && effectiveVo2Max > 0) {
          return effectiveVo2Max;
        }
      }
    }
    return undefined;
  };

  return (
    <div className="space-y-3" style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
      {activities.map((activity, index) => {
        const hrvValue = hrvData[activity.activityId];
        const previousValidVO2Max = getPreviousValidVO2Max(index);
        
        // Debug logging for VO2 Max
        if (activity.activityType?.typeKey === 'running' && index < 5) {
          console.log(`[VO2Max Debug] Activity ${activity.activityId} (${activity.startTimeLocal}):`, {
            vO2MaxValue: activity.vO2MaxValue,
            previousValidVO2Max: previousValidVO2Max,
            activityType: activity.activityType?.typeKey
          });
        }

        return (
          <ActivityCard 
            key={activity.activityId}
            activity={activity}
            hrvValue={hrvValue}
            isLoadingHrv={isLoadingHrv}
            previousValidVO2Max={previousValidVO2Max}
          />
        );
      })}
    </div>
  );
};

// Wrap component with React.memo for performance optimization
export default memo(ActivityList); 