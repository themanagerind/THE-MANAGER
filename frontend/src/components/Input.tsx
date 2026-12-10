import type { InputHTMLAttributes } from "react";
import { useSpeechToText } from "@/hooks/useSpeechToText";

interface Props extends InputHTMLAttributes<HTMLInputElement> {
  label: string;
  error?: string;
  /** Replaces the label's default color/weight (text-navy-muted) when set
   * — lets one call site (e.g. a highlighted field) stand out without
   * changing every other Input's label in the app. Not just appended:
   * Tailwind utility classes share specificity, so appending a second
   * color class alongside the default wouldn't reliably win. */
  labelClassName?: string;
}

// Field types where speaking a value doesn't make sense (dictation would
// either misfire constantly — numbers, dates, times — or is a flat-out
// anti-pattern for a credential field). Every other type (plain text, or
// no type at all, which is the vast majority of this app's text inputs)
// gets the mic button whenever the browser supports it.
const _VOICE_INELIGIBLE_TYPES = new Set([
  "number", "date", "time", "datetime-local", "month", "week",
  "tel", "email", "password", "url", "color", "range", "file",
  "checkbox", "radio", "hidden",
]);

export function Input({ label, error, id, className = "", labelClassName = "", type, disabled, readOnly, ...rest }: Props) {
  const inputId = id || label.toLowerCase().replace(/\s+/g, "-");
  const errorId = `${inputId}-error`;
  const { supported, listening, start, stop } = useSpeechToText((transcript) => {
    rest.onChange?.({ target: { value: transcript } } as React.ChangeEvent<HTMLInputElement>);
  });
  const showMic = supported && !disabled && !readOnly && !_VOICE_INELIGIBLE_TYPES.has(type ?? "text");

  return (
    <div className="space-y-1">
      <label htmlFor={inputId} className={`block text-sm ${labelClassName || "text-navy-muted"}`}>
        {label}
      </label>
      <div className="relative">
        <input
          id={inputId}
          type={type}
          disabled={disabled}
          readOnly={readOnly}
          aria-invalid={!!error}
          aria-describedby={error ? errorId : undefined}
          className={`w-full px-3 py-2 border rounded text-sm text-ink bg-white ${
            error ? "border-danger" : "border-line"
          } focus:border-navy ${showMic ? "pr-10" : ""} ${className}`}
          {...rest}
        />
        {showMic && (
          <button
            type="button"
            aria-label={listening ? "Stop voice input" : "Type by speaking"}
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
      {error && (
        <p id={errorId} className="text-xs text-danger">
          {error}
        </p>
      )}
    </div>
  );
}
