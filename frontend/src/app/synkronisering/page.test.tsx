import { fireEvent, render, screen } from '@testing-library/react';
import { api } from '@/utils/api';
import { refreshActivitiesAfterSync } from '@/utils/syncRefresh';
import SynkroniseringPage from './page';

jest.mock('@/utils/api', () => ({
  api: {
    getGarminSyncStatus: async () => ({ ready: false }),
    syncNewActivities: async () => ({ job_id: 'abc' }),
    retryPendingMetrics: jest.fn().mockResolvedValue({ job_id: 'retry' }),
    getSyncStatus: jest.fn(),
  },
}));
jest.mock('@/components/CacheCalculationPanel', () => () => null);
jest.mock('@/store/hooks', () => ({ useAppDispatch: jest.fn() }));
jest.mock('@/utils/syncRefresh', () => ({ refreshActivitiesAfterSync: jest.fn() }));

it('viser avbrutt import og laster lagrede aktiviteter uten å melde fullført', async () => {
  jest.mocked(api.getSyncStatus).mockResolvedValueOnce({
    job_id: 'abc', status: 'failed', error: 'Forbindelsen til Garmin ble brutt.',
    result: { sync_status: 'PARTIAL_SUCCESS', error_category: 'NETWORK_ERROR', synced_activity_ids: ['42'] },
  });
  render(<SynkroniseringPage />);
  fireEvent.click(screen.getByRole('button', { name: /Synk nye/ }));
  expect(await screen.findByRole('alert')).toHaveTextContent('Forbindelsen til Garmin');
  expect(screen.getByText(/Delvis lagret/)).toBeInTheDocument();
  expect(screen.queryByText(/Status: Fullført/)).not.toBeInTheDocument();
  expect(refreshActivitiesAfterSync).toHaveBeenCalledTimes(1);
});

it('kan starte beregninger uten Garmin og viser ufullstendig resultat', async () => {
  jest.mocked(api.getSyncStatus).mockResolvedValueOnce({
    job_id: 'retry', status: 'completed', result: { sync_status: 'PARTIAL_SUCCESS' },
  });
  render(<SynkroniseringPage />);
  fireEvent.click(screen.getByText(/Avansert —/));
  fireEvent.click(screen.getByRole('button', { name: /Prøv manglende beregninger/ }));
  expect(await screen.findByText(/Fullført med mangler/)).toBeInTheDocument();
  expect(api.retryPendingMetrics).toHaveBeenCalledTimes(1);
});
