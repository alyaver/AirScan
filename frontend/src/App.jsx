import { useState } from "react";

import { ConnectionStatus } from "./components/ConnectionStatus.jsx";
import { NetworkTable } from "./components/NetworkTable.jsx";
import { RecordingStatus } from "./components/RecordingStatus.jsx";
import { RecoveryStatus } from "./components/RecoveryStatus.jsx";
import { PastSessions } from "./components/PastSessions.jsx";
import { SessionComparison } from "./components/SessionComparison.jsx";
import { SessionInspectionContext } from "./sessionInspection.js";

export default function App() {
  const [sessionToInspectId, setSessionToInspectId] = useState(null);

  return (
    <main className="app-shell">
      <header className="app-header">
        <div>
          <p className="eyebrow">Local Wi-Fi scanning dashboard</p>
          <div className="app-title-row">
            <h1>AirScan</h1>
            <span className="header-chip">Live monitor</span>
          </div>
          <p className="app-intro">
            View nearby Wi-Fi networks received from the connected ESP32 device.
          </p>
        </div>
        <div className="header-meta">
          <span>Source: ESP32 USB serial</span>
          <span>Display: current scan</span>
        </div>
      </header>

      <section className="panel connection-panel" aria-labelledby="connection-heading">
        <h2 id="connection-heading">ESP32 serial device status</h2>
        <ConnectionStatus />
      </section>

      <div className="dashboard-grid">
        <RecordingStatus />
        <RecoveryStatus />
      </div>
      <SessionInspectionContext.Provider value={{ requestedSessionId: sessionToInspectId, requestSessionInspection: setSessionToInspectId }}>
        <PastSessions />
        <SessionComparison />
      </SessionInspectionContext.Provider>
      <NetworkTable />
    </main>
  );
}