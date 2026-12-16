import { useState } from 'react';
import { downloadOriginalPdf } from '../api.js';

export default function OriginalPdfAttachment({ sessionId, filename }) {
  const [isDownloading, setIsDownloading] = useState(false);
  const [error, setError] = useState('');

  const handleDownload = async () => {
    setIsDownloading(true);
    setError('');
    try {
      await downloadOriginalPdf(sessionId, filename);
    } catch (err) {
      setError(err.message || 'Could not download this PDF.');
    } finally {
      setIsDownloading(false);
    }
  };

  return (
    <div className="w-full max-w-md rounded-xl border border-indigo-200 bg-indigo-50/70 p-3">
      <div className="flex items-center gap-3">
        <div
          className="flex h-12 w-12 shrink-0 items-center justify-center rounded-lg bg-red-100 text-xs font-extrabold tracking-wide text-red-700"
          aria-hidden="true"
        >
          PDF
        </div>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-semibold text-slate-900" title={filename}>
            {filename}
          </p>
          <p className="mt-0.5 text-xs text-slate-500">PDF document · Original file</p>
        </div>
        <button
          type="button"
          onClick={handleDownload}
          disabled={isDownloading}
          aria-label={`Download ${filename}`}
          className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full text-indigo-700 transition hover:bg-indigo-100 disabled:cursor-wait disabled:opacity-60"
        >
          {isDownloading ? (
            <svg className="h-5 w-5 animate-spin" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
              <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v8H4z" />
            </svg>
          ) : (
            <svg className="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <path strokeLinecap="round" strokeLinejoin="round" d="M12 3v12m0 0 4-4m-4 4-4-4M5 17v3h14v-3" />
            </svg>
          )}
        </button>
      </div>
      {error && <p className="mt-2 text-xs text-red-700" role="alert">{error}</p>}
    </div>
  );
}
