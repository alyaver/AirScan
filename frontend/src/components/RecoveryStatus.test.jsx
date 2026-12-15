import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { RecoveryStatus } from "./RecoveryStatus.jsx";

function jsonResponse(payload, { ok = true, status = 200 } = {}) {
  return { ok, status, json: vi.fn().mockResolvedValue(payload) };
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("RecoveryStatus", () => {
  it("lists a recovery candidate and explicitly keeps it for inspection", async () => {
    const session = {
      session_id: "7f2a9c2183ce4fa79ebd7dbdc5f8e9a1",
      label: "Baseline",
      scan_count: 2,
      unique_bssid_count: 3,
      interruption_count: 1,
      recovery_status: "pending",
      detail: null,
    };
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({ sessions: [session], issues: [] }))
      .mockResolvedValueOnce(jsonResponse({ ...session, detail: "Kept for manual inspection." }))
      .mockResolvedValueOnce(jsonResponse({ sessions: [{ ...session, detail: "Kept for manual inspection." }], issues: [] }));
    vi.stubGlobal("fetch", fetchMock);
    render(<RecoveryStatus />);

    expect(await screen.findByRole("heading", { name: "Baseline" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Keep for inspection" }));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/recovery/sessions/7f2a9c2183ce4fa79ebd7dbdc5f8e9a1",
        expect.objectContaining({ method: "POST", body: JSON.stringify({ action: "keep" }) }),
      );
    });
    expect(await screen.findByText("Kept for manual inspection.")).toBeInTheDocument();
  });

  it("shows retained invalid-artifact issues without hiding them", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(jsonResponse({
      sessions: [],
      issues: [{ filename: "invalid.json.tmp", detail: "Invalid JSON." }],
    })));
    render(<RecoveryStatus />);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Could not validate invalid.json.tmp: Invalid JSON.",
    );
  });
});