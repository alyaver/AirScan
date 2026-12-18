import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { SessionComparison } from "./SessionComparison.jsx";

const FIRST_ID = "7f2a9c2183ce4fa79ebd7dbdc5f8e9a1";
const SECOND_ID = "d4ea7b4187ed411eacbbf9e72c2a4d51";

function response(payload) {
  return { ok: true, status: 200, json: vi.fn().mockResolvedValue(payload) };
}

function session(sessionId, label, isTemporary = false) {
  return {
    session_id: sessionId,
    filename: `${sessionId}.json`,
    label,
    started_at: "2026-12-11T03:45:35Z",
    ended_at: "2026-12-11T03:46:05Z",
    duration_seconds: 30,
    scan_count: 2,
    unique_bssid_count: 3,
    status: "completed",
    is_temporary: isTemporary,
  };
}

afterEach(() => vi.restoreAllMocks());

describe("SessionComparison", () => {
  it("compares selected finalized sessions and displays BSSID evidence", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(response({ sessions: [session(FIRST_ID, "Baseline"), session(SECOND_ID, "Follow-up"), session("temporary", "Unknown", true)], issues: [] }))
      .mockResolvedValueOnce(response({
        session_ids: [FIRST_ID, SECOND_ID],
        bssids: [{
          bssid: "AA:BB:CC:DD:EE:FF",
          scan_count: 3,
          session_count: 2,
          first_observed_at: "2026-12-11T03:45:35Z",
          last_observed_at: "2026-12-11T03:46:05Z",
          labels: ["Baseline", "Follow-up"],
          channels: [1, 6],
          rssi_min_dbm: -60,
          rssi_max_dbm: -40,
          rssi_mean_dbm: -50,
          session_frequencies: [{ session_id: FIRST_ID, label: "Baseline", scan_count: 2 }, { session_id: SECOND_ID, label: "Follow-up", scan_count: 1 }],
        }],
      }));
    vi.stubGlobal("fetch", fetchMock);
    render(<SessionComparison />);

    expect(await screen.findByLabelText(/Baseline/)).toBeInTheDocument();
    expect(screen.queryByText("Unknown")).not.toBeInTheDocument();
    fireEvent.click(screen.getByLabelText(/Baseline/));
    fireEvent.click(screen.getByLabelText(/Follow-up/));
    fireEvent.click(screen.getByRole("button", { name: "Compare BSSIDs" }));

    await waitFor(() => expect(fetchMock).toHaveBeenLastCalledWith(
      `/api/analysis/bssids?session_id=${FIRST_ID}&session_id=${SECOND_ID}`,
      { headers: { Accept: "application/json" } },
    ));
    expect(await screen.findByText("AA:BB:CC:DD:EE:FF")).toBeInTheDocument();
    expect(screen.getByText("2 / 2 sessions")).toBeInTheDocument();
    expect(screen.getByText("Baseline: 2 scans")).toBeInTheDocument();
  });

  it("explains when too few finalized sessions are available", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(response({ sessions: [session(FIRST_ID, "Baseline")], issues: [] })));
    render(<SessionComparison />);

    expect(await screen.findByText("At least two finalized sessions are needed for comparison.")).toBeInTheDocument();
  });

  it("shows SSID groupings without presenting them as device identity", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(response({ sessions: [session(FIRST_ID, "Baseline"), session(SECOND_ID, "Follow-up")], issues: [] }))
      .mockResolvedValueOnce(response({
        session_ids: [FIRST_ID, SECOND_ID],
        evidence_note: "SSID matches are weaker evidence than BSSID matches and do not identify a unique device.",
        ssids: [{
          ssid: "Office Wi-Fi",
          is_hidden: false,
          scan_count: 3,
          session_count: 2,
          distinct_bssid_count: 2,
          bssids: ["AA:BB:CC:DD:EE:FF", "11:22:33:44:55:66"],
          has_multiple_bssids: true,
          session_frequencies: [{ session_id: FIRST_ID, label: "Baseline", scan_count: 2 }, { session_id: SECOND_ID, label: "Follow-up", scan_count: 1 }],
        }],
      }));
    vi.stubGlobal("fetch", fetchMock);
    render(<SessionComparison />);

    fireEvent.click(await screen.findByLabelText(/Baseline/));
    fireEvent.click(screen.getByLabelText(/Follow-up/));
    fireEvent.click(screen.getByRole("button", { name: "Compare SSIDs" }));

    await waitFor(() => expect(fetchMock).toHaveBeenLastCalledWith(
      `/api/analysis/ssids?session_id=${FIRST_ID}&session_id=${SECOND_ID}`,
      { headers: { Accept: "application/json" } },
    ));
    expect(await screen.findByText("Office Wi-Fi")).toBeInTheDocument();
    expect(screen.getByText(/do not identify a unique device/)).toBeInTheDocument();
    expect(screen.getByText("2")).toBeInTheDocument();
    expect(screen.getByText("11:22:33:44:55:66")).toBeInTheDocument();
  });

  it("shows reproducible RSSI summaries with the environmental evidence warning", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(response({ sessions: [session(FIRST_ID, "Baseline"), session(SECOND_ID, "Follow-up")], issues: [] }))
      .mockResolvedValueOnce(response({
        session_ids: [FIRST_ID, SECOND_ID],
        evidence_note: "RSSI is affected by the environment, antenna orientation, obstruction, and multipath; it does not directly establish distance or ownership.",
        bssids: [{
          bssid: "AA:BB:CC:DD:EE:FF",
          observation_count: 3,
          session_count: 2,
          rssi_min_dbm: -70,
          rssi_max_dbm: -40,
          rssi_mean_dbm: -53.333333,
          rssi_median_dbm: -50,
          rssi_spread_dbm: 30,
          session_summaries: [{ session_id: FIRST_ID, label: "Baseline", observation_count: 2, rssi_median_dbm: -60 }],
          observations: [],
        }],
      }));
    vi.stubGlobal("fetch", fetchMock);
    render(<SessionComparison />);

    fireEvent.click(await screen.findByLabelText(/Baseline/));
    fireEvent.click(screen.getByLabelText(/Follow-up/));
    fireEvent.click(screen.getByRole("button", { name: "Analyze RSSI" }));

    await waitFor(() => expect(fetchMock).toHaveBeenLastCalledWith(
      `/api/analysis/rssi?session_id=${FIRST_ID}&session_id=${SECOND_ID}`,
      { headers: { Accept: "application/json" } },
    ));
    expect(await screen.findByText(/does not directly establish distance or ownership/)).toBeInTheDocument();
    expect(screen.getByText("median -50.0 dBm")).toBeInTheDocument();
    expect(screen.getByText("30 dBm")).toBeInTheDocument();
    expect(screen.getByText("Baseline: 2 readings, median -60.0 dBm")).toBeInTheDocument();
  });
});