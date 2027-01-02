import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, within } from '@testing-library/react';
import TrainingStressPage from '@/views/TrainingStressView';

jest.mock('next/navigation', () => ({
  usePathname: () => '/analyse/belastning',
  useRouter: () => ({ replace: jest.fn(), push: jest.fn() }),
  useSearchParams: () => new URLSearchParams('visning=training-stress'),
}));

jest.mock('@/components/charts/TrainingStressCharts', () => ({
  TrainingLoadChart: () => <div>Belastningsgraf</div>,
  TrainingFormChart: () => <div>Balansegraf</div>,
}));

jest.mock('@/components/quality/AnalysisBasisPanel', () => ({
  AnalysisBasisPanel: () => null,
}));

const fetchMock = jest.fn();
const originalFetch = global.fetch;
const activity = {
  date: '2026-03-31',
  distance: null,
  duration: null,
  epoc: 123,
  garmin_training_load: 245,
};
const data = {
  daily_data: [],
  summary: {
    current_ctl: null,
    current_atl: null,
    current_form: null,
    total_tss_period: 41,
    avg_daily_load: 10.25,
    avg_active_day_load: 20.5,
    max_daily_tss: 41,
    days_with_activity: 3,
    total_calendar_days: 6,
    known_days: 4,
    rest_days: 2,
    missing_days: 2,
    unknown_days: 1,
    incomplete_days: 1,
    data_coverage_pct: 66.67,
  },
  activities: [
    { ...activity, activity_id: '1', activity_name: 'Tur', tss: 0, quality_status: 'original', calculation_method: 'original_tss' },
    { ...activity, activity_id: '2', activity_name: 'Løp', tss: 11, quality_status: 'estimated', calculation_method: 'heart_rate_ratio' },
    { ...activity, activity_id: '3', activity_name: 'Sykkel', duration: 3600, distance: 15500, tss: 30, quality_status: 'estimated', calculation_method: 'intensity_factor' },
    { ...activity, activity_id: '4', activity_name: 'Styrke', tss: null, quality_status: 'missing', calculation_method: 'unavailable' },
  ],
};

function showPage() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TrainingStressPage />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  jest.useFakeTimers({ now: new Date(2026, 2, 31, 0, 15) });
  global.fetch = fetchMock.mockReset().mockResolvedValue({ ok: true, json: async () => ({ data }) });
});

afterEach(() => {
  global.fetch = originalFetch;
  jest.useRealTimers();
});

it('skiller mellom kalenderdager, aktivitetsdager, hvile og manglende data', async () => {
  showPage();
  const panel = await screen.findByRole('region', { name: 'Belastning og datadekning' });
  expect(within(panel).getAllByRole('definition').map((node) => [
    node.previousElementSibling?.textContent, node.textContent,
  ])).toMatchInlineSnapshot(`
    [
      [
        "Langsiktig (CTL) iLes mer",
        "—",
      ],
      [
        "Kortsiktig (ATL) iLes mer",
        "—",
      ],
      [
        "Balanse (CTL − ATL) i",
        "—",
      ],
      [
        "Sum for kjente dager",
        "41",
      ],
      [
        "Snitt per kjent kalenderdag",
        "10,25",
      ],
      [
        "Snitt per aktiv dag",
        "20,5",
      ],
      [
        "Høyeste dagsbelastning",
        "41",
      ],
    ]
  `);
  expect(panel).toHaveTextContent('Datadekning: 4 av 6 dager (66,67 %)');
  expect(panel).toHaveTextContent('Bekreftede hviledager: 2');
  expect(panel).toHaveTextContent('Dager med manglende data: 2. Uten mottatte data: 1. Med økter som mangler TSS: 1.');
  expect(screen.getByText('Belastningsgraf')).toBeInTheDocument();
});

it('viser kvalitetsforklaring når belastningsgrunnlaget er redusert', async () => {
  fetchMock.mockResolvedValueOnce({
    ok: true,
    json: async () => ({
      data: {
        ...data,
        summary: {
          ...data.summary,
          current_ctl: 42,
          current_atl: 38,
          current_form: 4,
          atl_quality: 'LOW',
          ctl_quality: 'MODERATE',
          form_quality: 'LOW',
          missing_days_last_7_days: 4,
          quality_reasons: ['Kortsiktig belastning er usikker fordi 4 av de siste 7 dagene mangler belastningsdata.'],
          primary_quality_reason: 'Treningsformen har svakt datagrunnlag fordi 4 av de siste 7 dagene mangler belastningsdata. Dette gjør den kortsiktige belastningen usikker.',
          limiting_metric: 'ATL',
        },
      },
    }),
  });
  showPage();
  const panel = await screen.findByRole('region', { name: 'Belastning og datadekning' });
  expect(within(panel).getAllByText('Svakt datagrunnlag')).toHaveLength(2);
  expect(within(panel).getByText('Noe usikkert datagrunnlag')).toBeInTheDocument();
  expect(panel).toHaveTextContent('Treningsformen har svakt datagrunnlag fordi 4 av de siste 7 dagene mangler belastningsdata.');
});

it('bruker backendens kvalitetsforklaring når CTL begrenser formen', async () => {
  fetchMock.mockResolvedValueOnce({
    ok: true,
    json: async () => ({
      data: {
        ...data,
        summary: {
          ...data.summary,
          current_ctl: 42.3,
          current_atl: 51.2,
          current_form: -8.9,
          atl_quality: 'MODERATE',
          ctl_quality: 'LOW',
          form_quality: 'LOW',
          missing_days_last_7_days: 2,
          quality_reasons: ['Kortsiktig belastning er usikker fordi 2 av de siste 7 dagene mangler belastningsdata.'],
          primary_quality_reason: 'Treningsformen har svakt datagrunnlag fordi 15 av de siste 42 dagene mangler belastningsdata. Dette gjør den langsiktige belastningen usikker.',
          limiting_metric: 'CTL',
        },
      },
    }),
  });
  showPage();
  const panel = await screen.findByRole('region', { name: 'Belastning og datadekning' });
  expect(panel).toHaveTextContent('15 av de siste 42 dagene mangler belastningsdata');
  expect(panel).not.toHaveTextContent('Treningsformen er usikker fordi 2 av de siste 7 dagene');
});

it('viser positive, negative og uendrede sjudagersendringer med nøytral tekst', async () => {
  fetchMock.mockResolvedValueOnce({
    ok: true,
    json: async () => ({
      data: {
        ...data,
        daily_data: [{ date: '2026-03-31', tss: 40, ctl: 42.3, atl: 51.2, form: -8.9 }],
        summary: {
          ...data.summary,
          current_ctl: 42.3,
          current_atl: 51.2,
          current_form: -8.9,
          atl_quality: 'GOOD',
          ctl_quality: 'GOOD',
          form_quality: 'GOOD',
          ctl_change_7d: 1.8,
          atl_change_7d: 8.4,
          form_change_7d: -6.6,
          trend_comparison_available: true,
          trend_comparison_reason: null,
          trend_summary: 'Den kortsiktige belastningen har økt raskere enn den langsiktige belastningen siste uke. Belastningsbalansen har derfor falt med 6,6 poeng.',
        },
      },
    }),
  });
  showPage();
  const panel = await screen.findByRole('region', { name: 'Belastning og datadekning' });
  expect(panel).toHaveTextContent('↑ 1,8 siste 7 dager');
  expect(panel).toHaveTextContent('↑ 8,4 siste 7 dager');
  expect(panel).toHaveTextContent('↓ 6,6 siste 7 dager');
  expect(panel).toHaveTextContent('Belastningsbalansen har derfor falt med 6,6 poeng.');
  expect(panel.querySelector('.change')).toHaveStyle({ color: '#475569' });
});

it('viser uendret og manglende sjudagersendring uten å late som null endring', async () => {
  fetchMock.mockResolvedValueOnce({
    ok: true,
    json: async () => ({
      data: {
        ...data,
        summary: {
          ...data.summary,
          current_ctl: 40,
          current_atl: 40,
          current_form: 0,
          ctl_change_7d: 0,
          atl_change_7d: 0,
          form_change_7d: 0,
          trend_comparison_available: true,
        },
      },
    }),
  });
  showPage();
  expect(await screen.findAllByText('→ 0 siste 7 dager')).toHaveLength(3);
});

it('viser ikke manglende sammenligning som null endring', async () => {
  fetchMock.mockResolvedValueOnce({
    ok: true,
    json: async () => ({
      data: {
        ...data,
        summary: {
          ...data.summary,
          current_ctl: 40,
          current_atl: 38,
          current_form: 2,
          ctl_change_7d: null,
          atl_change_7d: null,
          form_change_7d: null,
          trend_comparison_available: false,
          trend_comparison_reason: 'Endringen siste 7 dager kan ikke beregnes fordi sammenligningsdatoen sju dager tidligere mangler belastningsverdier.',
        },
      },
    }),
  });
  showPage();
  const panel = await screen.findByRole('region', { name: 'Belastning og datadekning' });
  expect(within(panel).getAllByText('Endring siste 7 dager kan ikke beregnes')).toHaveLength(3);
  expect(panel).not.toHaveTextContent('→ 0 siste 7 dager');
  expect(panel).toHaveTextContent('sammenligningsdatoen sju dager tidligere mangler belastningsverdier');
});

it('viser kilde og metode for hver økt uten å fylle inn TSS fra andre skalaer', async () => {
  showPage();
  const rows = await screen.findAllByRole('listitem');
  expect(within(rows[0]).getByText('31. mars 2026')).toBeInTheDocument();
  expect(within(rows[0]).getByText('—')).toBeInTheDocument();
  expect(rows[0]).toHaveTextContent('Mangler grunnlag for TSS');
  expect(rows[1]).toHaveTextContent('15,5 km · 1 t');
  expect(rows[1]).toHaveTextContent('Estimert fra varighet og intensitetsfaktor');
  expect(rows[2]).toHaveTextContent('Estimert fra varighet, snittpuls og terskelpuls');
  expect(within(rows[3]).getByText('0 TSS')).toBeInTheDocument();
  expect(rows[3]).toHaveTextContent('Importert fra økten');
  expect(screen.queryByText(/123|245|Svært lav|Svært høy|NaN/)).not.toBeInTheDocument();
});

it('viser ingen kunstige nuller eller grafer når hele perioden mangler', async () => {
  fetchMock.mockResolvedValueOnce({
    ok: true,
    json: async () => ({
      data: {
        daily_data: [],
        activities: [],
        summary: {
          ...data.summary,
          total_tss_period: null, avg_daily_load: null, avg_active_day_load: null, max_daily_tss: null,
          days_with_activity: 0, known_days: 0, rest_days: 0, missing_days: 6, unknown_days: 6,
          incomplete_days: 0, data_coverage_pct: 0,
        },
      },
    }),
  });
  showPage();
  expect(await screen.findByText(/ikke nok data til å vise grafer/)).toBeInTheDocument();
  expect(screen.getAllByText('—')).toHaveLength(7);
  expect(screen.getByText(/Bekreftede hviledager: 0/)).toBeInTheDocument();
  expect(screen.queryByText('Belastningsgraf')).not.toBeInTheDocument();
});

it('bruker lokal dato ved månedsslutt og viser hele historikken fra 2008', async () => {
  showPage();
  expect(screen.getByLabelText('Fra')).toHaveValue('2025-09-30');
  expect(screen.getByLabelText('Til')).toHaveValue('2026-03-31');
  fireEvent.click(screen.getByRole('button', { name: 'Hittil i år' }));
  expect(screen.getByLabelText('Fra')).toHaveValue('2026-01-01');
  fireEvent.click(screen.getByRole('button', { name: 'All historikk' }));
  expect(fetchMock).toHaveBeenLastCalledWith(
    '/api/training-stress/metrics?start_date=2008-01-01&end_date=2026-03-31',
    expect.objectContaining({ signal: expect.any(AbortSignal) }),
  );
  fireEvent.change(screen.getByLabelText('Til'), { target: { value: '' } });
  expect(screen.getByRole('button', { name: 'Oppdater' })).toBeDisabled();
  expect(fetchMock).toHaveBeenCalledTimes(3);
  fireEvent.change(screen.getByLabelText('Til'), { target: { value: '2008-01-01' } });
  expect(await screen.findByText('Belastning 1. jan. 2008')).toBeInTheDocument();
});

it('beholder periodevalget ved feil og lar brukeren prøve på nytt', async () => {
  fetchMock.mockResolvedValueOnce({ ok: false, json: async () => ({ detail: 'Velg en kortere periode' }) });
  showPage();
  expect(await screen.findByRole('alert')).toHaveTextContent('Velg en kortere periode');
  fireEvent.click(screen.getByRole('button', { name: 'Oppdater' }));
  expect(await screen.findByText('Belastningsgraf')).toBeInTheDocument();
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();
});
