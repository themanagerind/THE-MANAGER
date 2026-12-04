import { useRef, useState } from "react";

/** The Web Speech API's SpeechRecognition isn't yet part of the
 * standard DOM lib TypeScript ships, and Chrome still only exposes the
 * prefixed webkitSpeechRecognition — this is the minimal shape this
 * component actually uses, not the full spec. */
interface SpeechRecognitionLike {
  lang: string;
  interimResults: boolean;
  maxAlternatives: number;
  onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
}

function getSpeechRecognitionCtor(): (new () => SpeechRecognitionLike) | null {
  const w = window as unknown as {
    SpeechRecognition?: new () => SpeechRecognitionLike;
    webkitSpeechRecognition?: new () => SpeechRecognitionLike;
  };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

/** User-requested: a mic button next to a search box lets you speak the
 * search term instead of typing it. Mirrors components/Input.tsx's
 * markup/styling directly rather than wrapping it, since the mic button
 * needs to sit inside the input's own relative-positioned box. Renders
 * as a plain text input (no mic button) on a browser without Web Speech
 * support — Safari/Firefox at the time of writing. */
export function VoiceSearchInput({
  label, value, onChange, placeholder, id, autoFocus,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  id?: string;
  autoFocus?: boolean;
}) {
  const [listening, setListening] = useState(false);
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const inputId = id || label.toLowerCase().replace(/\s+/g, "-");
  const supported = !!getSpeechRecognitionCtor();

  function startListening() {
    const SpeechRecognitionCtor = getSpeechRecognitionCtor();
    if (!SpeechRecognitionCtor) return;
    const recognition = new SpeechRecognitionCtor();
    recognition.lang = "en-IN";
    recognition.interimResults = false;
    recognition.maxAlternatives = 1;
    recognition.onresult = (event) => {
      const transcript = event.results?.[0]?.[0]?.transcript;
      if (transcript) onChange(transcript);
    };
    recognition.onerror = () => setListening(false);
    recognition.onend = () => setListening(false);
    recognitionRef.current = recognition;
    setListening(true);
    recognition.start();
  }

  function stopListening() {
    recognitionRef.current?.stop();
    setListening(false);
  }

  return (
    <div className="space-y-1">
      <label htmlFor={inputId} className="block text-sm text-navy-muted">
        {label}
      </label>
      <div className="relative">
        <input
          id={inputId}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder={placeholder}
          autoFocus={autoFocus}
          className={`w-full border border-line rounded px-3 py-2 text-sm text-ink bg-white focus:border-navy ${supported ? "pr-10" : ""}`}
        />
        {supported && (
          <button
            type="button"
            aria-label={listening ? "Stop voice search" : "Search by speaking"}
            onClick={listening ? stopListening : startListening}
            className={`absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 ${
              listening ? "text-danger" : "text-navy-muted hover:text-navy"
            }`}
          >
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4" aria-hidden="true">
              <path d="M12 15a3 3 0 003-3V6a3 3 0 10-6 0v6a3 3 0 003 3z" />
              <path d="M19 11a7 7 0 01-14 0M12 18v3" />
            </svg>
          </button>
        )}
      </div>
    </div>
  );
}
