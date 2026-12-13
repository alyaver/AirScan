import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { PastSessions } from "./PastSessions.jsx";

function jsonResponse(payload, { ok = true, status = 200 } = {}) {
  return { ok, status, json: vi.fn().mockResolvedValue(payload) };
}

const SESSION_ID = "7f2a9c2183ce4fa79ebd7dbdc5f8e9a1";

afterEach(() => {
  vi.restoreAllMocks();
});

describe("PastSessions", () => {
  it("lists finalized and temporary sessions, then loads scans for a selected finalized session", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({
        sessions: [
          {
            session_id: SESSION_ID,
            filename: `2026-12-11_03-45-35_${SESSION_ID}.json`,
            label: "Baseline",
            started_at: "2026-12-11T03:45:35Z",
            ended_at: "2026-12-11T03:46:05Z",
            duration_seconds: 30,
            scan_count: 1,
            unique_bssid_count: 1,
            status: "completed",
            is_temporary: false,
          },
          {
            session_id: "8ab1c2d3e4f546789abcdeff00112233",
            filename: "2026-12-11_04-00-00_8ab1c2d3e4f546789abcdeff00112233.json.tmp",
            label: "Unknown",
            started_at: "2026-12-11T04:00:00Z",
            ended_at: null,
            duration_seconds: null,
            scan_count: 0,
            unique_bssid_count: 0,
            status: "active",
            is_temporary: true,
          },
        ],
        issues: [],
      }))
      .mockResolvedValueOnce(jsonResponse({
        metadata: {
          session_id: SESSION_ID,
          label: "Baseline",
          notes: "East entrance",
          started_at: "2026-12-11T03:45:35Z",
          ended_at: "2026-12-11T03:46:05Z",
          duration_seconds: 30,
          scan_count: 1,
          unique_bssid_count: 1,
          interruptions: [],
          status: "completed",
        },
        observations: [{
          scan_id: 8,
          recorded_at: "2026-12-11T03:45:40Z",
          networks: [{ ssid: "Example", bssid: "AA:BB:CC:DD:EE:FF", rssi_dbm: -52, channel: 6, encryption: "Encrypted" }],
        }],
      }));
    vi.stubGlobal("fetch", fetchMock);
    render(<PastSessions />);

    expect(await screen.findByRole("heading", { name: "Baseline" })).toBeInTheDocument();
    expect(screen.getByText("Recovery needed")).toBeInTheDocument();
    expect(screen.getByText(/Resolve this item in Session recovery/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "View session" }));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(`/api/sessions/${SESSION_ID}`, { headers: { Accept: "application/json" } });
    });
    expect(await screen.findByText("East entrance")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Scan 8 networks" })).toBeInTheDocument();
    expect(screen.getByText("AA:BB:CC:DD:EE:FF")).toBeInTheDocument();
  });

  it("shows index validation issues without hiding them", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(jsonResponse({
      sessions: [],
      issues: [{ filename: "invalid.json", detail: "Invalid JSON." }],
    })));
    render(<PastSessions />);

    expect(await screen.findByRole("alert")).toHaveTextContent("Could not validate invalid.json: Invalid JSON.");
  });
});