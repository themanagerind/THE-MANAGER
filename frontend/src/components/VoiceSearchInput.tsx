import { useSpeechToText } from "@/hooks/useSpeechToText";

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
  const { supported, listening, start, stop } = useSpeechToText(onChange);
  const inputId = id || label.toLowerCase().replace(/\s+/g, "-");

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
            onClick={listening ? stop : start}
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
