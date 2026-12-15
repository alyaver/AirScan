import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { RecordingStatus } from "./RecordingStatus.jsx";

class FakeWebSocket {
  static instances = [];

  constructor() {
    this.listeners = new Map();
    this.close = vi.fn();
    FakeWebSocket.instances.push(this);
  }

  addEventListener(type, handler) {
    this.listeners.set(type, handler);
  }

  emit(type, event = {}) {
    this.listeners.get(type)?.(event);
  }
}

function jsonResponse(payload, { ok = true, status = 200 } = {}) {
  return {
    ok,
    status,
    json: vi.fn().mockResolvedValue(payload),
  };
}

afterEach(() => {
  FakeWebSocket.instances = [];
  vi.useRealTimers();
  vi.restoreAllMocks();
});

function renderRecordingStatus() {
  vi.stubGlobal("WebSocket", FakeWebSocket);
  return render(<RecordingStatus />);
}

describe("RecordingStatus", () => {
  it("requires one approved label and keeps notes optional before starting", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({ state: "IDLE", metadata: null }))
      .mockResolvedValueOnce(jsonResponse({
        state: "RECORDING",
        metadata: {
          session_id: "7f2a9c2183ce4fa79ebd7dbdc5f8e9a1",
          label: "Baseline",
          notes: "",
        },
      }));
    vi.stubGlobal("fetch", fetchMock);
    renderRecordingStatus();

    expect(screen.getByTestId("recording-state")).toHaveTextContent("Inactive");
    expect(
      screen.getByText("Live monitoring is active independently; scan observations are not being saved."),
    ).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Police Observed" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Baseline" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Unknown" })).toBeInTheDocument();

    fireEvent.submit(screen.getByRole("button", { name: "Start recording" }).closest("form"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Select a session label before starting recording.",
    );
    expect(fetchMock).toHaveBeenCalledOnce();

    fireEvent.change(screen.getByLabelText("Session label"), { target: { value: "Baseline" } });
    fireEvent.submit(screen.getByRole("button", { name: "Start recording" }).closest("form"));
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith("/api/recording/start", {
        method: "POST",
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ label: "Baseline", notes: "" }),
      });
    });
  });

  it("stores non-empty notes from the start response and locks session metadata inputs", async () => {
    vi.stubGlobal("fetch", vi.fn()
      .mockResolvedValueOnce(jsonResponse({ state: "IDLE", metadata: null }))
      .mockResolvedValueOnce(jsonResponse({
        state: "RECORDING",
        metadata: {
          session_id: "7f2a9c2183ce4fa79ebd7dbdc5f8e9a1",
          label: "Police Observed",
          notes: "Observed near the east entrance.",
          scan_count: 3,
          unique_bssid_count: 2,
        },
        elapsed_seconds: 61,
      })));
    renderRecordingStatus();

    fireEvent.change(screen.getByLabelText("Session label"), {
      target: { value: "Police Observed" },
    });
    fireEvent.change(screen.getByLabelText("Notes (optional)"), {
      target: { value: "Observed near the east entrance." },
    });
    fireEvent.submit(screen.getByRole("button", { name: "Start recording" }).closest("form"));

    expect(await screen.findByTestId("recording-state")).toHaveTextContent("RECORDING");
    expect(screen.getByLabelText("Notes (optional)")).toHaveValue(
      "Observed near the east entrance.",
    );
    expect(screen.getAllByText("Observed near the east entrance.")).toHaveLength(2);
    expect(screen.getByLabelText("Session label")).toBeDisabled();
    expect(screen.getByLabelText("Notes (optional)")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Start recording" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Stop recording" })).toBeEnabled();
    expect(screen.getByTestId("recording-duration")).toHaveTextContent("0:01:01");
    expect(screen.getByTestId("recording-scan-count")).toHaveTextContent("3");
    expect(screen.getByTestId("recording-unique-bssid-count")).toHaveTextContent("2");
  });

  it("finalizes an active recording once and restores start controls after stopping", async () => {
    let resolveStop;
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({
        state: "RECORDING",
        metadata: {
          session_id: "7f2a9c2183ce4fa79ebd7dbdc5f8e9a1",
          label: "Unknown",
          notes: "Awaiting classification.",
        },
      }))
      .mockImplementationOnce(() => new Promise((resolve) => {
        resolveStop = resolve;
      }));
    vi.stubGlobal("fetch", fetchMock);
    renderRecordingStatus();

    expect(await screen.findByRole("button", { name: "Stop recording" })).toBeEnabled();
    fireEvent.click(screen.getByRole("button", { name: "Stop recording" }));

    expect(screen.getByTestId("recording-state")).toHaveTextContent("FINALIZING");
    expect(screen.getByText("Finalizing recording session…")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Finalizing recording…" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Finalizing recording…" }));
    expect(fetchMock).toHaveBeenCalledTimes(2);

    resolveStop(jsonResponse({ state: "IDLE", metadata: null }));

    expect(await screen.findByTestId("recording-state")).toHaveTextContent("Inactive");
    expect(screen.getByRole("button", { name: "Start recording" })).toBeEnabled();
    expect(screen.queryByRole("button", { name: "Stop recording" })).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith("/api/recording/stop", {
      method: "POST",
      headers: { Accept: "application/json" },
    });
  });

  it("restores the active state and shows a controlled error when stop is rejected", async () => {
    vi.stubGlobal("fetch", vi.fn()
      .mockResolvedValueOnce(jsonResponse({
        state: "RECORDING",
        metadata: {
          session_id: "7f2a9c2183ce4fa79ebd7dbdc5f8e9a1",
          label: "Baseline",
          notes: "",
        },
      }))
      .mockResolvedValueOnce(jsonResponse(
        { detail: "Cannot stop recording while recording state is IDLE." },
        { ok: false, status: 409 },
      )));
    renderRecordingStatus();

    fireEvent.click(await screen.findByRole("button", { name: "Stop recording" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Cannot stop recording while recording state is IDLE.",
    );
    expect(screen.getByTestId("recording-state")).toHaveTextContent("RECORDING");
    expect(screen.getByRole("button", { name: "Stop recording" })).toBeEnabled();
  });

  it("refreshes backend-authoritative duration and counters while recording", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", vi.fn()
      .mockResolvedValueOnce(jsonResponse({
        state: "RECORDING",
        elapsed_seconds: 1,
        metadata: {
          session_id: "7f2a9c2183ce4fa79ebd7dbdc5f8e9a1",
          label: "Baseline",
          notes: "",
          scan_count: 0,
          unique_bssid_count: 0,
        },
      }))
      .mockResolvedValueOnce(jsonResponse({
        state: "RECORDING",
        elapsed_seconds: 2,
        metadata: {
          session_id: "7f2a9c2183ce4fa79ebd7dbdc5f8e9a1",
          label: "Baseline",
          notes: "",
          scan_count: 1,
          unique_bssid_count: 2,
        },
      })));
    renderRecordingStatus();

    await act(async () => {
      await Promise.resolve();
    });
    expect(screen.getByTestId("recording-duration")).toHaveTextContent("0:00:01");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });

    expect(screen.getByTestId("recording-duration")).toHaveTextContent("0:00:02");
    expect(screen.getByTestId("recording-scan-count")).toHaveTextContent("1");
    expect(screen.getByTestId("recording-unique-bssid-count")).toHaveTextContent("2");
  });

  it("shows an interrupted session and permits it to be finalized", async () => {
    vi.stubGlobal("fetch", vi.fn()
      .mockResolvedValueOnce(jsonResponse({
        state: "INTERRUPTED",
        detail: "Serial device disconnected.",
        metadata: {
          session_id: "7f2a9c2183ce4fa79ebd7dbdc5f8e9a1",
          label: "Baseline",
          notes: "",
          scan_count: 1,
          unique_bssid_count: 1,
        },
      }))
      .mockResolvedValueOnce(jsonResponse({ state: "IDLE", metadata: null })));
    renderRecordingStatus();

    expect(await screen.findByText(/Recording was interrupted/)).toBeInTheDocument();
    expect(screen.getByTestId("recording-state")).toHaveTextContent("INTERRUPTED");
    fireEvent.click(screen.getByRole("button", { name: "Stop recording" }));

    expect(await screen.findByTestId("recording-state")).toHaveTextContent("Inactive");
  });

  it("uses recording-status WebSocket events for immediate counter updates", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(jsonResponse({ state: "IDLE", metadata: null })));
    renderRecordingStatus();
    const socket = FakeWebSocket.instances[0];

    await screen.findByText("Live monitoring is active independently; scan observations are not being saved.");

    await act(async () => {
      socket.emit("message", {
        data: JSON.stringify({
          event_type: "recording_status",
          recording: {
            state: "RECORDING",
            elapsed_seconds: 12,
            metadata: {
              session_id: "7f2a9c2183ce4fa79ebd7dbdc5f8e9a1",
              label: "Baseline",
              notes: "",
              scan_count: 4,
              unique_bssid_count: 3,
            },
          },
        }),
      });
    });

    expect(screen.getByTestId("recording-state")).toHaveTextContent("RECORDING");
    expect(screen.getByTestId("recording-duration")).toHaveTextContent("0:00:12");
    expect(screen.getByTestId("recording-scan-count")).toHaveTextContent("4");
  });
});