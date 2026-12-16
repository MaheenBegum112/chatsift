// src/components/AnswerCard.jsx
// Displays a question, answer with citations, confidence badge, "Why this answer?" debug panel, and feedback.

import { useState } from 'react';
import { submitFeedback, downloadAnswerPdf } from '../api.js';
import SourceList from './SourceList.jsx';
import OriginalPdfAttachment from './OriginalPdfAttachment.jsx';

export default function AnswerCard({ item, sessionId, onRetry }) {
  const { question, answer, found, sources, documents = [], error, debug, lowConfidence } = item;
  const [showWhy, setShowWhy] = useState(false);
  const [feedbackRating, setFeedbackRating] = useState(null); // 'up' | 'down' | null
  const [comment, setComment] = useState('');
  const [feedbackSaved, setFeedbackSaved] = useState(false);
  const [pdfError, setPdfError] = useState('');

  const handleDownloadPdf = async () => {
    setPdfError('');
    try {
      await downloadAnswerPdf(sessionId, question, answer, sources);
    } catch (err) {
      setPdfError(err.message || 'Could not generate PDF.');
    }
  };

  const handleFeedback = async (rating) => {
    setFeedbackRating(rating);
    setFeedbackSaved(false);
    try {
      await submitFeedback(sessionId, rating, comment);
      setFeedbackSaved(true);
    } catch {
      // Non-blocking: feedback failure should not disrupt reading the answer
    }
  };

  return (
    <article
      className="bg-white rounded-2xl shadow-sm border border-gray-100 p-6 transition hover:shadow-md"
      aria-labelledby={`question-${item.id}`}
    >
      {/* Question Header */}
      <div className="flex items-start justify-between gap-3 mb-4">
        <div className="flex items-start gap-3">
          <span
            className="shrink-0 w-7 h-7 rounded-full bg-blue-100 text-blue-700 font-extrabold text-xs flex items-center justify-center mt-0.5"
            aria-hidden="true"
          >
            Q
          </span>
          <h2 id={`question-${item.id}`} className="text-base sm:text-lg font-bold text-gray-900 leading-snug">
            {question}
          </h2>
        </div>

        {lowConfidence && (
          <span className="shrink-0 bg-amber-100 text-amber-900 border border-amber-200 text-[11px] font-bold px-2.5 py-0.5 rounded-full">
            Low confidence
          </span>
        )}
      </div>

      {/* Answer Body / Status */}
      {error ? (
        <div className="rounded-xl bg-red-50 border border-red-200 p-4 text-xs sm:text-sm text-red-700 flex items-center justify-between gap-3" role="alert">
          <div className="flex items-center gap-2">
            <svg className="w-5 h-5 text-red-600 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" aria-hidden="true">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
            </svg>
            <span className="font-medium">{error}</span>
          </div>
          {onRetry && (
            <button
              type="button"
              onClick={() => onRetry(question)}
              className="px-3 py-1.5 text-xs font-semibold rounded-lg bg-red-600 text-white hover:bg-red-700 transition shadow-sm shrink-0 cursor-pointer focus:outline-none focus:ring-2 focus:ring-red-400"
            >
              Try again
            </button>
          )}
        </div>
      ) : found ? (
        <div className="space-y-4">
          <div className="flex items-start gap-3">
            <span
              className="shrink-0 w-7 h-7 rounded-full bg-emerald-100 text-emerald-700 font-extrabold text-xs flex items-center justify-center mt-0.5"
              aria-hidden="true"
            >
              A
            </span>
            <div className="text-sm sm:text-base text-gray-800 leading-relaxed font-normal">
              {answer}
            </div>
          </div>

          <SourceList sources={sources} sessionId={sessionId} />
          {documents.length > 0 && (
            <section className="space-y-2" aria-label="Original documents from the uploaded export">
              {documents.map(({ filename }) => (
                <OriginalPdfAttachment key={filename} sessionId={sessionId} filename={filename} />
              ))}
            </section>
          )}
          {sessionId && documents.length === 0 && (
            <div className="flex justify-end">
              <button
                type="button"
                onClick={handleDownloadPdf}
                className="text-xs font-semibold px-3 py-1.5 rounded-lg bg-blue-50 text-blue-700 border border-blue-200 hover:bg-blue-100 transition cursor-pointer"
              >
                Download answer as PDF
              </button>
            </div>
          )}
          {pdfError && <p className="text-xs text-red-700">{pdfError}</p>}
        </div>
      ) : (
        <div className="rounded-xl bg-gray-50 border border-gray-200/90 p-4 space-y-2">
          <div className="flex items-center gap-2 text-xs font-bold text-amber-800">
            <span className="bg-amber-100 text-amber-900 px-2.5 py-0.5 rounded-full font-semibold flex items-center gap-1.5">
              <span aria-hidden="true">⏳</span> Not found in the chat
            </span>
          </div>
          <p className="text-xs sm:text-sm text-gray-700 pl-1">{answer}</p>
          <p className="text-xs text-gray-500 italic pl-1">
            Try rephrasing, or check that the topic was discussed in this group.
          </p>
        </div>
      )}

      {/* Trust Footer: "Why this answer?" developer toggle + Thumbs Up/Down feedback */}
      {!error && (
        <div className="mt-4 pt-3 border-t border-gray-100 flex flex-wrap items-center justify-between gap-3 text-xs">
          <div className="flex items-center gap-2">
            <span className="text-gray-500 font-medium">Helpful?</span>
            <button
              type="button"
              onClick={() => handleFeedback('up')}
              aria-label="Thumbs up"
              aria-pressed={feedbackRating === 'up'}
              className={`px-2.5 py-1 rounded-lg border transition cursor-pointer focus:outline-none focus:ring-2 focus:ring-blue-400 ${
                feedbackRating === 'up'
                  ? 'bg-emerald-50 border-emerald-300 text-emerald-800 font-semibold'
                  : 'bg-white border-gray-200 text-gray-600 hover:bg-gray-50'
              }`}
            >
              👍
            </button>
            <button
              type="button"
              onClick={() => handleFeedback('down')}
              aria-label="Thumbs down"
              aria-pressed={feedbackRating === 'down'}
              className={`px-2.5 py-1 rounded-lg border transition cursor-pointer focus:outline-none focus:ring-2 focus:ring-blue-400 ${
                feedbackRating === 'down'
                  ? 'bg-red-50 border-red-300 text-red-800 font-semibold'
                  : 'bg-white border-gray-200 text-gray-600 hover:bg-gray-50'
              }`}
            >
              👎
            </button>
            {feedbackSaved && (
              <span className="text-[11px] text-emerald-700 font-medium">Thanks for the feedback!</span>
            )}
          </div>

          {debug && (
            <button
              type="button"
              onClick={() => setShowWhy(!showWhy)}
              aria-expanded={showWhy}
              className="text-xs text-slate-600 hover:text-blue-700 font-semibold px-2.5 py-1 rounded-lg bg-slate-50 hover:bg-blue-50 border border-slate-200 transition cursor-pointer focus:outline-none focus:ring-2 focus:ring-blue-300"
            >
              {showWhy ? 'Hide developer debug' : 'Why this answer? (Developer)'}
            </button>
          )}
        </div>
      )}

      {/* Optional short comment box when thumbs down is clicked */}
      {feedbackRating === 'down' && (
        <div className="mt-2.5 flex items-center gap-2">
          <input
            type="text"
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            placeholder="Optional: what was wrong? (no chat text needed)"
            aria-label="Optional feedback comment"
            className="flex-1 text-xs bg-slate-50 border border-gray-200 rounded-lg px-3 py-1.5 text-slate-800 focus:outline-none focus:ring-2 focus:ring-blue-300"
          />
          <button
            type="button"
            onClick={() => handleFeedback('down')}
            className="text-xs font-semibold px-3 py-1.5 rounded-lg bg-slate-800 text-white hover:bg-slate-900 cursor-pointer"
          >
            Send
          </button>
        </div>
      )}

      {/* Expandable "Why this answer?" panel (anonymized text only) */}
      {showWhy && debug && (
        <div className="mt-3 rounded-xl bg-slate-50 border border-slate-200 p-4 text-xs space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-bold text-slate-800">Retrieval Debug (Anonymized Text)</span>
            <code className="text-[11px] bg-white px-2 py-0.5 rounded border border-slate-200 text-slate-600">
              k={debug.config?.k} | gap={debug.config?.gap_minutes}m | mode={debug.config?.retrieval_mode}
            </code>
          </div>
          <div className="space-y-2">
            {(debug.chunks || []).map((c, idx) => (
              <div key={idx} className="bg-white rounded-lg p-3 border border-slate-200 space-y-1">
                <div className="flex items-center justify-between text-[11px] text-slate-500 font-medium">
                  <span>{c.start} – {c.end}</span>
                  <span>distance: {c.distance}</span>
                </div>
                <pre className="text-[11px] font-mono text-slate-700 whitespace-pre-wrap">{c.anonymized_text}</pre>
              </div>
            ))}
          </div>
        </div>
      )}
    </article>
  );
}
