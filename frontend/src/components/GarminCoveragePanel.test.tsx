import React from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import GarminCoveragePanel from './GarminCoveragePanel';

jest.mock('@/utils/api', () => ({
  api: {
    getGarminCoverage: jest.fn().mockResolvedValue({
      daily: [
        {
          key: 'stress_detail',
          label: 'Stress gjennom døgnet',
          first_date: '2021-07-07',
          last_date: '2026-12-22',
          days_with_data: 10,
          days_partial: 1,
          days_without_data: 4,
          day_coverage_pct: 66.7,
          missing_count: 5,
          source_status: 'PARTIAL_DATA',
        },
      ],
      activity: [
        {
          key: 'aerobic_te',
          label: 'Aerob Training Effect',
          present_count: 1207,
          missing_count: 1080,
          coverage_pct: 52.8,
          source_status: 'DATA_AVAILABLE',
          zero_count: 0,
        },
        {
          key: 'explicit_epoc',
          label: 'Eksplisitt EPOC',
          present_count: 0,
          missing_count: 2287,
          coverage_pct: 0,
          source_status: 'NOT_VERIFIED',
          zero_count: 0,
        },
        {
          key: 'legacy_epoc',
          label: 'Legacy EPOC med ukjent kilde',
          present_count: 746,
          missing_count: 1541,
          coverage_pct: 32.6,
          source_status: 'DATA_AVAILABLE',
          zero_count: 0,
        },
      ],
      training_effect: {
        epoc_status: {
          reason: 'Ingen aktiviteter har eksplisitt EPOC lagret.',
          garmin_training_load_available_without_epoc: 836,
          legacy_epoc_unknown_origin: 746,
        },
      },
    }),
    estimateGarminHistoryBackfill: jest.fn(),
    recoverGarminLocalSources: jest.fn(),
    startGarminHistoryBackfill: jest.fn(),
    stopGarminHistoryBackfill: jest.fn(),
  },
}));

it('viser Garmin-dekning og skiller EPOC fra Training Load', async () => {
  render(<GarminCoveragePanel onStartJob={jest.fn()} />);
  await waitFor(() => {
    expect(screen.getByText('Garmin-data og historisk dekning')).toBeInTheDocument();
  });
  expect(screen.getByText('Stress gjennom døgnet')).toBeInTheDocument();
  expect(screen.getByText('Aerob Training Effect')).toBeInTheDocument();
  expect(screen.getByText('Eksplisitt EPOC')).toBeInTheDocument();
  expect(screen.getByText('Legacy EPOC med ukjent kilde')).toBeInTheDocument();
  expect(screen.getByText('Kun lokale datakilder')).toBeInTheDocument();
  expect(screen.getByText(/Garmin Training Load uten EPOC: 836/)).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Start nedlasting' })).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Stopp nedlasting' })).toBeInTheDocument();
});
