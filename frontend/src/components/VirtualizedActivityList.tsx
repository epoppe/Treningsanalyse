'use client';

import { useRef } from 'react';
import { useVirtualizer } from '@tanstack/react-virtual';
import styled from 'styled-components';
import { Activity } from '../types';
import ActivityCard from './ActivityCard';
import { useActivityHrv } from '@/hooks/useActivityHrv';

const ActivityContainer = styled.div`
  padding: 0.5rem;
`;

const VirtualScrollContainer = styled.div`
  height: 100vh;
  overflow: auto;
`;

const VirtualList = styled.div<{ height: number }>`
  height: ${props => props.height}px;
  width: 100%;
  position: relative;
`;

const VirtualRow = styled.div<{ start: number }>`
  position: absolute;
  top: 0;
  left: 0;
  width: 100%;
  transform: translateY(${props => props.start}px);
`;

const EmptyState = styled.div`
  text-align: center;
  padding: 2rem;
  color: #666;
  
  h3 {
    margin-bottom: 0.5rem;
  }
  
  p {
    margin: 0;
  }
`;

const LoadingIndicator = styled.div`
  text-align: center;
  padding: 1rem;
  color: #666;
`;

interface VirtualizedActivityListProps {
  activities: Activity[];
}

const VirtualizedActivityList: React.FC<VirtualizedActivityListProps> = ({ activities }) => {
  const parentRef = useRef<HTMLDivElement>(null);
  const { hrvData, isLoadingHrv } = useActivityHrv(activities);

  // Setup virtualizer
  const rowVirtualizer = useVirtualizer({
    count: activities.length,
    getScrollElement: () => parentRef.current,
    estimateSize: () => 250, // Estimated height of each activity card
    overscan: 5, // Render 5 extra items above and below viewport for smooth scrolling
  });

  if (activities.length === 0) {
    return (
      <ActivityContainer>
        <EmptyState>
          <h3>Ingen aktiviteter å vise</h3>
          <p>Velg aktivitetstyper fra filteret ovenfor for å se aktiviteter.</p>
        </EmptyState>
      </ActivityContainer>
    );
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

  const items = rowVirtualizer.getVirtualItems();

  return (
    <ActivityContainer>
      <VirtualScrollContainer ref={parentRef}>
        <VirtualList height={rowVirtualizer.getTotalSize()}>
          {items.map((virtualRow) => {
            const activity = activities[virtualRow.index];
            const hrvValue = hrvData[activity.activityId];
            const previousValidVO2Max = getPreviousValidVO2Max(virtualRow.index);
            
            return (
              <VirtualRow
                key={virtualRow.key}
                start={virtualRow.start}
                ref={rowVirtualizer.measureElement}
                data-index={virtualRow.index}
              >
                <ActivityCard
                  activity={activity}
                  hrvValue={hrvValue}
                  isLoadingHrv={isLoadingHrv}
                  previousValidVO2Max={previousValidVO2Max}
                />
              </VirtualRow>
            );
          })}
        </VirtualList>
      </VirtualScrollContainer>
      
      {isLoadingHrv && (
        <LoadingIndicator>
          Laster HRV-data...
        </LoadingIndicator>
      )}
    </ActivityContainer>
  );
};

export default VirtualizedActivityList;
