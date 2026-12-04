// src/components/StudyView.jsx
// Study mode: generate cited revision notes and flippable flashcards for a topic.

import { useState } from 'react';
import { generateFlashcards, generateNotes } from '../api.js';
import SourceList from './SourceList.jsx';

export default function StudyView({ session }) {
  const [topic, setTopic] = useState('');
  const [mode, setMode] = useState('notes'); // 'notes' | 'flashcards'
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState('');
  const [notesResult, setNotesResult] = useState(null);
  const [cardsResult, setCardsResult] = useState(null);
  const [flipped, setFlipped] = useState({});

  const handleGenerate = async (e) => {
    e.preventDefault();
    const clean = topic.trim();
    if (!clean || isLoading) return;

    setIsLoading(true);
    setError('');
    try {
      if (mode === 'notes') {
        const res = await generateNotes(session.sessionId, clean);
        setNotesResult(res);
      } else {
        const res = await generateFlashcards(session.sessionId, clean);
        setCardsResult(res);
        setFlipped({});
      }
    } catch (err) {
      setError(err.message || 'Could not generate study material.');
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="max-w-4xl mx-auto px-4 sm:px-6 py-8 sm:py-12 space-y-6">
      <header className="space-y-1">
        <h1 className="text-2xl sm:text-3xl font-extrabold text-slate-900 tracking-tight">
          📚 Study Mode
        </h1>
        <p className="text-sm text-slate-500">
          Generate cited revision notes or flashcards for any topic discussed in your class chat.
        </p>
      </header>

      <form onSubmit={handleGenerate} className="bg-white rounded-2xl border border-gray-200 p-5 shadow-xs space-y-4">
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => setMode('notes')}
            className={`px-4 py-2 rounded-lg text-xs sm:text-sm font-semibold transition cursor-pointer ${
              mode === 'notes' ? 'bg-blue-600 text-white' : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
            }`}
          >
            Revision Notes
          </button>
          <button
            type="button"
            onClick={() => setMode('flashcards')}
            className={`px-4 py-2 rounded-lg text-xs sm:text-sm font-semibold transition cursor-pointer ${
              mode === 'flashcards' ? 'bg-blue-600 text-white' : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
            }`}
          >
            Flashcards
          </button>
        </div>

        <div className="flex flex-col sm:flex-row gap-3">
          <input
            type="text"
            value={topic}
            onChange={(e) => setTopic(e.target.value)}
            placeholder="Enter a topic (e.g. DBMS Unit 3, OS lab, CN mid-sem)"
            aria-label="Study topic"
            className="flex-1 bg-slate-50 border border-gray-300 rounded-xl px-4 py-3 text-sm text-slate-900 focus:bg-white focus:outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
          />
          <button
            type="submit"
            disabled={isLoading || !topic.trim()}
            className="px-6 py-3 rounded-xl bg-blue-600 hover:bg-blue-700 text-white font-semibold text-sm disabled:bg-blue-300 cursor-pointer"
          >
            {isLoading ? 'Generating...' : mode === 'notes' ? 'Generate Notes' : 'Generate Flashcards'}
          </button>
        </div>
      </form>

      {error && (
        <div role="alert" className="rounded-xl bg-red-50 border border-red-200 p-4 text-sm text-red-700">
          {error}
        </div>
      )}

      {mode === 'notes' && notesResult && (
        <section className="space-y-4" aria-live="polite">
          {!notesResult.found ? (
            <div className="rounded-2xl bg-slate-50 border border-gray-200 p-6 text-sm text-slate-700">
              {notesResult.message || "I couldn't find enough on this topic in the chat."}
            </div>
          ) : (
            (notesResult.notes || []).map((n, idx) => (
              <div key={idx} className="bg-white rounded-2xl border border-gray-200 p-5 shadow-xs">
                <p className="text-sm sm:text-base font-medium text-slate-900">{n.point}</p>
                <SourceList sources={n.sources} />
              </div>
            ))
          )}
        </section>
      )}

      {mode === 'flashcards' && cardsResult && (
        <section className="space-y-4" aria-live="polite">
          {!cardsResult.found ? (
            <div className="rounded-2xl bg-slate-50 border border-gray-200 p-6 text-sm text-slate-700">
              {cardsResult.message || "I couldn't find enough on this topic in the chat."}
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {(cardsResult.cards || []).map((card, idx) => {
                const isFlipped = Boolean(flipped[idx]);
                return (
                  <div key={idx} className="bg-white rounded-2xl border border-gray-200 p-5 shadow-xs flex flex-col justify-between">
                    <button
                      type="button"
                      onClick={() => setFlipped((prev) => ({ ...prev, [idx]: !prev[idx] }))}
                      className="text-left w-full cursor-pointer focus:outline-none focus:ring-2 focus:ring-blue-400 rounded-lg p-1"
                    >
                      <span className="text-[11px] font-bold uppercase tracking-wider text-blue-600">
                        {isFlipped ? 'Answer (click to flip)' : 'Question (click to flip)'}
                      </span>
                      <p className="mt-2 text-sm sm:text-base font-semibold text-slate-900">
                        {isFlipped ? card.back : card.front}
                      </p>
                    </button>
                    <SourceList sources={card.sources} />
                  </div>
                );
              })}
            </div>
          )}
        </section>
      )}
    </div>
  );
}
