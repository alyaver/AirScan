import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { SessionComparison } from "./SessionComparison.jsx";
import { SessionInspectionContext } from "../sessionInspection.js";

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

  it("compares label-specific frequencies and flags low-sample evidence", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(response({ sessions: [session(FIRST_ID, "Baseline"), session(SECOND_ID, "Police Observed")], issues: [] }))
      .mockResolvedValueOnce(response({
        session_ids: [FIRST_ID, SECOND_ID],
        low_sample_session_count: 2,
        evidence_note: "These are observation frequencies within the selected recordings, not evidence that a network is owned by any group. Label samples with fewer than two sessions are flagged as low sample.",
        bssids: [{
          bssid: "AA:BB:CC:DD:EE:FF",
          police_observed_minus_baseline_scan_rate: 0.5,
          police_observed_minus_baseline_session_rate: 0,
          label_frequencies: [
            { label: "Baseline", selected_session_count: 1, selected_scan_count: 2, containing_session_count: 1, containing_session_ids: [FIRST_ID], scan_presence_count: 1, scan_presence_rate: 0.5, session_presence_rate: 1, is_low_sample: true },
            { label: "Police Observed", selected_session_count: 1, selected_scan_count: 2, containing_session_count: 1, containing_session_ids: [SECOND_ID], scan_presence_count: 2, scan_presence_rate: 1, session_presence_rate: 1, is_low_sample: true },
          ],
        }],
      }));
    vi.stubGlobal("fetch", fetchMock);
    render(<SessionComparison />);

    fireEvent.click(await screen.findByLabelText(/Baseline/));
    fireEvent.click(screen.getByLabelText(/Police Observed/));
    fireEvent.click(screen.getByRole("button", { name: "Compare frequencies" }));

    await waitFor(() => expect(fetchMock).toHaveBeenLastCalledWith(
      `/api/analysis/frequency?session_id=${FIRST_ID}&session_id=${SECOND_ID}`,
      { headers: { Accept: "application/json" } },
    ));
    expect(await screen.findByText(/not evidence that a network is owned/)).toBeInTheDocument();
    expect(screen.getAllByText("Low sample")).toHaveLength(2);
    expect(screen.getByText("+50.0 pts")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: `Inspect Baseline session ${FIRST_ID}` })).toBeInTheDocument();
  });

  it("offers source-session inspection controls for contributing evidence", async () => {
    const onInspectSession = vi.fn();
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(response({ sessions: [session(FIRST_ID, "Baseline"), session(SECOND_ID, "Follow-up")], issues: [] }))
      .mockResolvedValueOnce(response({
        session_ids: [FIRST_ID, SECOND_ID],
        bssids: [{
          bssid: "AA:BB:CC:DD:EE:FF",
          scan_count: 2,
          session_count: 2,
          first_observed_at: "2026-12-11T03:45:35Z",
          last_observed_at: "2026-12-11T03:46:05Z",
          labels: ["Baseline", "Follow-up"],
          channels: [6],
          rssi_min_dbm: -60,
          rssi_max_dbm: -40,
          rssi_mean_dbm: -50,
          session_frequencies: [{ session_id: FIRST_ID, label: "Baseline", scan_count: 1 }, { session_id: SECOND_ID, label: "Follow-up", scan_count: 1 }],
        }],
      }));
    vi.stubGlobal("fetch", fetchMock);
    render(<SessionInspectionContext.Provider value={{ requestedSessionId: null, requestSessionInspection: onInspectSession }}><SessionComparison /></SessionInspectionContext.Provider>);

    fireEvent.click(await screen.findByLabelText(/Baseline/));
    fireEvent.click(screen.getByLabelText(/Follow-up/));
    fireEvent.click(screen.getByRole("button", { name: "Compare BSSIDs" }));

    fireEvent.click(await screen.findByRole("button", { name: `Inspect Baseline session ${FIRST_ID}` }));
    expect(onInspectSession).toHaveBeenCalledWith(FIRST_ID);
  });
});