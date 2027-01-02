'use client';

import Link from 'next/link';
import ActivityExplorer from '@/components/activities/ActivityExplorer';

export default function AktiviteterPage() {
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-3 text-sm">
        <Link href="/segmenter" className="font-medium text-slate-900 underline">Ruter og segmenter</Link>
        <Link href="/analyse/form?visning=rekorder" className="text-slate-600 underline">Rekorder</Link>
      </div>
      <ActivityExplorer />
    </div>
  );
}
