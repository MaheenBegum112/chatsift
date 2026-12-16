// src/App.jsx
// Root application component managing Auth, Landing, Upload, and Ask views in pure React state.

import { useState } from 'react';
import { setAuthToken, USE_MOCK, fetchSampleChatFile } from './api.js';
import LandingView from './components/LandingView.jsx';
import UploadView from './components/UploadView.jsx';
import AskView from './components/AskView.jsx';
import StudyView from './components/StudyView.jsx';
import AuthModal from './components/AuthModal.jsx';
import Logo from './components/Logo.jsx';

export default function App() {
  const [user, setUser] = useState(null);
  const [currentView, setCurrentView] = useState('landing'); // 'landing' | 'upload' | 'ask'
  const [session, setSession] = useState(null);
  const [preloadedSample, setPreloadedSample] = useState(null);
  const [isSampleLoading, setIsSampleLoading] = useState(false);
  const [sampleError, setSampleError] = useState('');
  const [authModal, setAuthModal] = useState({ isOpen: false, mode: 'login' });

  const openAuth = (mode = 'login') => {
    setAuthModal({ isOpen: true, mode });
  };

  const closeAuth = () => {
    setAuthModal({ isOpen: false, mode: 'login' });
  };

  const handleAuthSuccess = (userData) => {
    setAuthToken(userData.access_token);
    setUser({ id: userData.id, name: userData.name, email: userData.email });
    closeAuth();
    if (session) {
      setCurrentView('ask');
    } else {
      setCurrentView('upload');
    }
  };

  const handleSignOut = () => {
    setAuthToken(null);
    setUser(null);
    setSession(null);
    setPreloadedSample(null);
    setCurrentView('landing');
  };

  const handleNavUpload = () => {
    if (!user) {
      openAuth('login');
    } else {
      setCurrentView('upload');
    }
  };

  const handleNavAbout = () => {
    if (currentView !== 'landing') {
      setCurrentView('landing');
      setTimeout(() => {
        document.getElementById('three-steps')?.scrollIntoView({ behavior: 'smooth' });
      }, 50);
    } else {
      document.getElementById('three-steps')?.scrollIntoView({ behavior: 'smooth' });
    }
  };

  // Load bundled fake sample chat directly from LandingView so visitors can test immediately
  const handleTrySampleFromLanding = async () => {
    setIsSampleLoading(true);
    setSampleError('');
    try {
      const sampleFile = await fetchSampleChatFile();
      setPreloadedSample({ file: sampleFile, loadedAt: Date.now() });
      if (!user) {
        if (USE_MOCK) {
          setUser({ name: 'Sample Visitor', email: 'visitor@example.edu' });
          setCurrentView('upload');
        } else {
          openAuth('register');
        }
      } else {
        setCurrentView('upload');
      }
    } catch (err) {
      setSampleError(err.message || 'Could not load the sample chat.');
    } finally {
      setIsSampleLoading(false);
    }
  };

  const handleUploadSuccess = ({ sessionId, messages, chunks, media = null, pdfFiles = [], isSample = false }) => {
    setSession({ sessionId, messages, chunks, media, pdfFiles, isSample });
    setCurrentView('ask');
  };

  const handleUploadDifferent = () => {
    setPreloadedSample(null);
    setCurrentView('upload');
  };

  const handleResetAll = () => {
    setSession(null);
    setPreloadedSample(null);
    setCurrentView('upload');
  };

  return (
    <div className="min-h-screen bg-white text-slate-800 flex flex-col font-sans selection:bg-blue-100 selection:text-blue-900">
      {/* Top Navbar */}
      <nav className="flex justify-between items-center px-6 md:px-16 py-4 bg-white border-b border-gray-100 sticky top-0 z-30 shadow-2xs">
        <button
          type="button"
          onClick={() => setCurrentView('landing')}
          className="cursor-pointer focus:outline-none focus:ring-2 focus:ring-blue-400 rounded-xl"
          aria-label="Go to Chatsift home"
        >
          <Logo size="md" />
        </button>

        {/* Center Nav Links */}
        <div className="hidden sm:flex items-center gap-8 text-sm font-semibold">
          <button
            type="button"
            onClick={() => setCurrentView('landing')}
            className={`transition cursor-pointer ${
              currentView === 'landing'
                ? 'text-blue-600 border-b-2 border-blue-600 pb-0.5'
                : 'text-slate-600 hover:text-blue-600'
            }`}
          >
            Home
          </button>

          <button
            type="button"
            onClick={handleNavUpload}
            className={`transition cursor-pointer ${
              currentView === 'upload'
                ? 'text-blue-600 border-b-2 border-blue-600 pb-0.5'
                : 'text-slate-600 hover:text-blue-600'
            }`}
          >
            Upload
          </button>

          <button
            type="button"
            onClick={() => {
              if (session) setCurrentView('ask');
            }}
            disabled={!session}
            className={`transition ${
              session
                ? currentView === 'ask'
                  ? 'text-blue-600 border-b-2 border-blue-600 pb-0.5 cursor-pointer'
                  : 'text-slate-600 hover:text-blue-600 cursor-pointer'
                : 'text-slate-300 cursor-not-allowed'
            }`}
          >
            Q&amp;A Sift
          </button>

          <button
            type="button"
            onClick={() => {
              if (session) setCurrentView('study');
            }}
            disabled={!session}
            className={`transition ${
              session
                ? currentView === 'study'
                  ? 'text-blue-600 border-b-2 border-blue-600 pb-0.5 cursor-pointer'
                  : 'text-slate-600 hover:text-blue-600 cursor-pointer'
                : 'text-slate-300 cursor-not-allowed'
            }`}
          >
            Study
          </button>

          <button
            type="button"
            onClick={handleNavAbout}
            className="text-slate-600 hover:text-blue-600 transition cursor-pointer"
          >
            About
          </button>
        </div>

        {/* Right Actions */}
        <div className="flex items-center gap-3">
          {USE_MOCK && (
            <span className="hidden lg:inline-flex bg-amber-50 text-amber-700 border border-amber-200 text-[11px] font-semibold px-2.5 py-1 rounded-full">
              Mock API
            </span>
          )}
          {user ? (
            <div className="flex items-center gap-2.5">
             
              <button
                type="button"
                onClick={handleSignOut}
                className="text-xs text-slate-500 hover:text-red-600 font-semibold px-3 py-1.5 rounded-lg border border-gray-200 bg-white hover:bg-red-50 transition cursor-pointer"
              >
                Sign Out
              </button>
            </div>
          ) : (
            <>
              <button
                type="button"
                onClick={() => openAuth('login')}
                className="flex items-center gap-1.5 text-xs sm:text-sm font-semibold text-slate-700 hover:text-blue-600 transition cursor-pointer px-3 py-2"
              >
                <span>→]</span> Login
              </button>
              <button
                type="button"
                onClick={() => openAuth('register')}
                className="bg-blue-600 hover:bg-blue-700 text-white text-xs sm:text-sm px-4 sm:px-5 py-2.5 rounded-lg font-semibold transition shadow-sm flex items-center gap-1.5 cursor-pointer"
              >
                <span>+</span> Register
              </button>
            </>
          )}
        </div>
      </nav>

      {/* Main View Router */}
      <main className="flex-1 bg-white">
        {currentView === 'landing' ? (
          <LandingView
            onGetStarted={() => {
              if (user) {
                setCurrentView(session ? 'ask' : 'upload');
              } else {
                openAuth('register');
              }
            }}
            onHowItWorks={handleNavAbout}
            onTrySampleChat={handleTrySampleFromLanding}
            isSampleLoading={isSampleLoading}
            sampleError={sampleError}
          />
        ) : currentView === 'upload' ? (
          <UploadView
            user={user}
            preloadedSample={preloadedSample}
            onUploadSuccess={handleUploadSuccess}
          />
        ) : currentView === 'study' ? (
          <StudyView session={session} />
        ) : (
          <AskView
            session={session}
            onUploadDifferent={handleUploadDifferent}
            onResetAll={handleResetAll}
          />
        )}
      </main>

      {/* Floating Action Button */}
      <button
        type="button"
        onClick={() => {
          if (!user) {
            openAuth('login');
          } else if (session) {
            setCurrentView('ask');
          } else {
            setCurrentView('upload');
          }
        }}
        className="fixed bottom-6 right-6 z-40 w-13 h-13 rounded-full bg-blue-600 text-white shadow-xl hover:bg-blue-700 transition flex items-center justify-center cursor-pointer hover:scale-105 active:scale-95"
        title={user ? (session ? 'Open Q&A Sift' : 'Upload Chat') : 'Sign In to Start'}
        aria-label="Quick Action"
      >
        <svg className="w-6 h-6" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
          <path strokeLinecap="round" strokeLinejoin="round" d="M8 12h.01M12 12h.01M16 12h.01M21 12c0 4.418-4.03 8-9 8a9.863 9.863 0 01-4.255-.949L3 20l1.395-3.72C3.512 15.042 3 13.574 3 12c0-4.418 4.03-8 9-8s9 3.582 9 8z" />
        </svg>
      </button>

      {/* Authentication Modal */}
      <AuthModal
        isOpen={authModal.isOpen}
        initialMode={authModal.mode}
        onClose={closeAuth}
        onAuthSuccess={handleAuthSuccess}
      />

      {/* Footer */}
      <footer className="bg-white border-t border-gray-100 py-10 px-6 md:px-16 text-center text-xs sm:text-sm text-slate-400 space-y-2 mt-auto">
        <div className="flex items-center justify-center">
          <Logo size="sm" />
        </div>
        <p className="text-slate-500">
          © 2026 Chatsift. Sift your class chat into answers.
        </p>
        <p className="text-[11px] text-slate-400 max-w-md mx-auto">
          Independent student study tool. Designed with clean modern SaaS styling. Not affiliated with WhatsApp.
        </p>
      </footer>
    </div>
  );
}
