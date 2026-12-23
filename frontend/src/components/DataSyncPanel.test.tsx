import React from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import DataSyncPanel from './DataSyncPanel';

jest.mock('@/store/hooks', () => ({
  useAppDispatch: () => jest.fn(),
  useAppSelector: jest.fn(),
}));

jest.mock('@/store/slices/activitiesSlice', () => ({
  fetchActivities: jest.fn(),
}));

jest.mock('@/utils/api', () => ({
  api: {
    getStressDetailCoverage: jest.fn().mockResolvedValue({
      days_with_stress_summary: 1245,
      days_with_detailed_stress: 365,
      days_missing_detailed_stress: 880,
      detailed_day_coverage_pct: 29.3,
    }),
    backfillStressDetails: jest.fn(),
    getSyncStatus: jest.fn(),
    syncActivitiesForPeriod: jest.fn(),
  },
}));

it('viser manglende detaljerte stressdata på synkroniseringssiden', async () => {
  render(<DataSyncPanel />);
  await waitFor(() => {
    expect(screen.getByText('Detaljerte stressdata')).toBeInTheDocument();
  });
  expect(screen.getByText('Dager med stressdata: 1 245')).toBeInTheDocument();
  expect(screen.getByText('Dager med detaljdata: 365')).toBeInTheDocument();
  expect(screen.getByText('Dager uten detaljdata: 880')).toBeInTheDocument();
  expect(screen.getByText('Dekning på dagsnivå: 29,3 %')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Hent manglende stressdetaljer' })).toBeInTheDocument();
});
