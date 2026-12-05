import { describe, expect, it } from "vitest";
import { act, render, screen } from "@testing-library/react";
import { OfflineQueueBanner } from "@/components/OfflineQueueBanner";
import { QUEUED_EVENT_NAME, type FlushResult } from "@/api/offlineQueue";

const FLUSHED_EVENT_NAME = "hs:offline-queue-flushed";

function dispatchFlushed(result: FlushResult) {
  window.dispatchEvent(new CustomEvent<FlushResult>(FLUSHED_EVENT_NAME, { detail: result }));
}

describe("OfflineQueueBanner", () => {
  it("renders nothing before any event fires", () => {
    render(<OfflineQueueBanner />);
    expect(screen.queryByText(/sync/i)).not.toBeInTheDocument();
  });

  it("shows a pending message the moment a write is queued (user-requested — previously silent)", () => {
    render(<OfflineQueueBanner />);
    act(() => {
      window.dispatchEvent(new CustomEvent(QUEUED_EVENT_NAME));
    });
    expect(screen.getByText(/saved offline/i)).toBeInTheDocument();
    expect(screen.getByText(/pending/i)).toBeInTheDocument();
  });

  it("replaces the pending message with the synced result once the queue actually flushes", () => {
    render(<OfflineQueueBanner />);
    act(() => {
      window.dispatchEvent(new CustomEvent(QUEUED_EVENT_NAME));
    });
    expect(screen.getByText(/saved offline/i)).toBeInTheDocument();

    act(() => {
      dispatchFlushed({ succeeded: 1, failed: 0, remaining: 0 });
    });
    expect(screen.queryByText(/saved offline/i)).not.toBeInTheDocument();
    expect(screen.getByText(/synced successfully/i)).toBeInTheDocument();
  });

  it("shows a failed-items message when flushQueue reports a failure", () => {
    render(<OfflineQueueBanner />);
    act(() => {
      dispatchFlushed({ succeeded: 0, failed: 1, remaining: 0 });
    });
    expect(screen.getByText(/could not be applied/i)).toBeInTheDocument();
  });

  it("ignores a flushed event with nothing to report", () => {
    render(<OfflineQueueBanner />);
    act(() => {
      dispatchFlushed({ succeeded: 0, failed: 0, remaining: 0 });
    });
    expect(screen.queryByText(/sync/i)).not.toBeInTheDocument();
  });

  it("dismiss button clears the banner", () => {
    render(<OfflineQueueBanner />);
    act(() => {
      window.dispatchEvent(new CustomEvent(QUEUED_EVENT_NAME));
    });
    act(() => {
      screen.getByText("Dismiss").click();
    });
    expect(screen.queryByText(/saved offline/i)).not.toBeInTheDocument();
  });
});
