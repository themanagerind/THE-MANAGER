/** Starts a repeating beep — generated with the Web Audio API (no sound
 * asset file needed) — every 3 seconds, matching what was agreed for
 * the walk-in "bell" while the Resident's app is open and focused (see
 * VisitorAlarmOverlay/usePushMessages). Returns a stop function. */
export function startAlarmSound(): () => void {
  const AudioContextClass =
    window.AudioContext ??
    (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!AudioContextClass) return () => {};
  const ctx = new AudioContextClass();

  function beep() {
    const oscillator = ctx.createOscillator();
    const gain = ctx.createGain();
    oscillator.type = "sine";
    oscillator.frequency.value = 880;
    gain.gain.setValueAtTime(0.25, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.4);
    oscillator.connect(gain).connect(ctx.destination);
    oscillator.start();
    oscillator.stop(ctx.currentTime + 0.4);
  }

  beep();
  const intervalId = window.setInterval(beep, 3000);
  return () => {
    window.clearInterval(intervalId);
    void ctx.close();
  };
}
