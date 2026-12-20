const HEALTH_ENDPOINT = "/api/health";
const RECORDING_ENDPOINT = "/api/recording";
const RECORDING_START_ENDPOINT = "/api/recording/start";
const RECORDING_STOP_ENDPOINT = "/api/recording/stop";
const RECOVERY_SESSIONS_ENDPOINT = "/api/recovery/sessions";
const SESSIONS_ENDPOINT = "/api/sessions";
const BSSID_ANALYSIS_ENDPOINT = "/api/analysis/bssids";
const SSID_ANALYSIS_ENDPOINT = "/api/analysis/ssids";
const RSSI_ANALYSIS_ENDPOINT = "/api/analysis/rssi";
const FREQUENCY_ANALYSIS_ENDPOINT = "/api/analysis/frequency";

export async function getBackendHealth(fetchImpl = fetch) {
  const response = await fetchImpl(HEALTH_ENDPOINT, {
    headers: {
      Accept: "application/json",
    },
  });

  if (!response.ok) {
    throw new Error(`Backend health request failed with status ${response.status}.`);
  }

  const payload = await response.json();

  if (payload.status !== "ok" || payload.service !== "airscan-backend") {
    throw new Error("Backend health response did not match the AirScan API contract.");
  }

  return payload;
}

async function readRecordingResponse(response) {
  const payload = await response.json();

  if (!response.ok) {
    throw new Error(payload.detail ?? `Recording request failed with status ${response.status}.`);
  }

  return payload;
}

export async function getRecordingStatus(fetchImpl = fetch) {
  const response = await fetchImpl(RECORDING_ENDPOINT, {
    headers: {
      Accept: "application/json",
    },
  });

  return readRecordingResponse(response);
}

export async function startRecording({ label, notes }, fetchImpl = fetch) {
  const response = await fetchImpl(RECORDING_START_ENDPOINT, {
    method: "POST",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ label, notes }),
  });

  return readRecordingResponse(response);
}

export async function stopRecording(fetchImpl = fetch) {
  const response = await fetchImpl(RECORDING_STOP_ENDPOINT, {
    method: "POST",
    headers: {
      Accept: "application/json",
    },
  });

  return readRecordingResponse(response);
}

export async function getRecoverableSessions(fetchImpl = fetch) {
  const response = await fetchImpl(RECOVERY_SESSIONS_ENDPOINT, {
    headers: { Accept: "application/json" },
  });
  return readRecordingResponse(response);
}

export async function resolveRecoverableSession({ sessionId, action }, fetchImpl = fetch) {
  const response = await fetchImpl(`${RECOVERY_SESSIONS_ENDPOINT}/${sessionId}`, {
    method: "POST",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ action }),
  });
  return readRecordingResponse(response);
}

export async function getSessions(fetchImpl = fetch) {
  const response = await fetchImpl(SESSIONS_ENDPOINT, {
    headers: { Accept: "application/json" },
  });
  return readRecordingResponse(response);
}

export async function getSession(sessionId, fetchImpl = fetch) {
  const response = await fetchImpl(`${SESSIONS_ENDPOINT}/${sessionId}`, {
    headers: { Accept: "application/json" },
  });
  return readRecordingResponse(response);
}

export async function getRepeatedBssids(sessionIds, fetchImpl = fetch) {
  const query = new URLSearchParams();
  sessionIds.forEach((sessionId) => query.append("session_id", sessionId));
  const response = await fetchImpl(`${BSSID_ANALYSIS_ENDPOINT}?${query.toString()}`, {
    headers: { Accept: "application/json" },
  });
  return readRecordingResponse(response);
}

export async function getRepeatedSsids(sessionIds, fetchImpl = fetch) {
  const query = new URLSearchParams();
  sessionIds.forEach((sessionId) => query.append("session_id", sessionId));
  const response = await fetchImpl(`${SSID_ANALYSIS_ENDPOINT}?${query.toString()}`, {
    headers: { Accept: "application/json" },
  });
  return readRecordingResponse(response);
}

export async function getRssiAnalysis(sessionIds, fetchImpl = fetch) {
  const query = new URLSearchParams();
  sessionIds.forEach((sessionId) => query.append("session_id", sessionId));
  const response = await fetchImpl(`${RSSI_ANALYSIS_ENDPOINT}?${query.toString()}`, {
    headers: { Accept: "application/json" },
  });
  return readRecordingResponse(response);
}

export async function getFrequencyAnalysis(sessionIds, fetchImpl = fetch) {
  const query = new URLSearchParams();
  sessionIds.forEach((sessionId) => query.append("session_id", sessionId));
  const response = await fetchImpl(`${FREQUENCY_ANALYSIS_ENDPOINT}?${query.toString()}`, {
    headers: { Accept: "application/json" },
  });
  return readRecordingResponse(response);
}