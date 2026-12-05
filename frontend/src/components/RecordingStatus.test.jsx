import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { RecordingStatus } from "./RecordingStatus.jsx";

function jsonResponse(payload, { ok = true, status = 200 } = {}) {
  return {
    ok,
    status,
    json: vi.fn().mockResolvedValue(payload),
  };
}

afterEach(() => {
  vi.restoreAllMocks();
});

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
    render(<RecordingStatus />);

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
        },
      })));
    render(<RecordingStatus />);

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
    render(<RecordingStatus />);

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
    render(<RecordingStatus />);

    fireEvent.click(await screen.findByRole("button", { name: "Stop recording" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Cannot stop recording while recording state is IDLE.",
    );
    expect(screen.getByTestId("recording-state")).toHaveTextContent("RECORDING");
    expect(screen.getByRole("button", { name: "Stop recording" })).toBeEnabled();
  });
});