import React from 'react';
import { render } from '@testing-library/react';
import {
  TrainingFormChart,
  TrainingLoadChart,
  type TrainingStressDailyPoint,
} from './TrainingStressCharts';

// jsdom må få eksplisitte mål. La Recharts selv tegne alle kurver og punkter.
jest.mock('recharts', () => ({
  ...jest.requireActual('recharts'),
  ResponsiveContainer: ({ children }: { children: React.ReactElement }) =>
    React.cloneElement(children, { width: 680, height: 320 }),
}));

it('viser ekte nullverdier, men bryter alle fire kurver ved ukjente og ufullstendige dager', () => {
  const active = { coverage_status: 'activity', tss: 50, ctl: 10, atl: 15, form: -5 } as const;
  const missing = { tss: null, ctl: null, atl: null, form: null };
  const data: TrainingStressDailyPoint[] = [
    { date: '2026-01-01', ...active },
    { date: '2026-01-02', coverage_status: 'rest', tss: 0, ctl: 10, atl: 10, form: 0 },
    { date: '2026-01-03', coverage_status: 'unknown', ...missing },
    { date: '2026-01-04', ...active },
    { date: '2026-01-05', coverage_status: 'incomplete', ...missing },
    { date: '2026-01-06', ...active },
    { date: '2026-01-07', ...active },
  ];
  const { container } = render(
    <>
      <TrainingLoadChart data={data} />
      <TrainingFormChart data={data} />
    </>,
  );
  const lines = container.querySelectorAll('.recharts-line');
  expect(lines).toHaveLength(4);
  const tssLine = [...lines].find((line) => line.querySelector('path.recharts-line-curve')?.getAttribute('stroke') === 'none'
    || line.querySelector('circle.recharts-line-dot')?.getAttribute('fill') === '#16a34a');
  expect(tssLine).toBeTruthy();
  expect(tssLine?.querySelectorAll('circle.recharts-line-dot')).toHaveLength(5);
  expect(tssLine?.querySelector('circle.recharts-line-dot')?.getAttribute('fill')).toBe('#16a34a');
  [...lines].filter((line) => line !== tssLine).forEach((line) => {
    const path = line.querySelector('path.recharts-line-curve')?.getAttribute('d');
    expect(path?.match(/M/g)).toHaveLength(3);
    expect(line.querySelectorAll('circle.recharts-line-dot')).toHaveLength(5);
  });
});
