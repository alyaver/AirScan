import { useEffect, useMemo, useState } from "react";

import { createLiveSocket } from "../api/websocket.js";

const INITIAL_SCAN = {
  lastObservedAt: null,
  networks: [],
};

function formatTimestamp(value) {
  if (!value) {
    return "Never";
  }

  const timestamp = new Date(value);
  return Number.isNaN(timestamp.getTime()) ? "Unknown" : timestamp.toLocaleString();
}

function networkName(ssid) {
  return ssid === "" ? "Hidden network" : ssid;
}

function sortNetworks(networks, sortBy) {
  return [...networks].sort((first, second) => {
    if (sortBy === "ssid") {
      return networkName(first.ssid).localeCompare(networkName(second.ssid));
    }

    return second.rssi_dbm - first.rssi_dbm || first.bssid.localeCompare(second.bssid);
  });
}

function signalLabel(rssi) {
  if (rssi >= -50) {
    return "Excellent";
  }
  if (rssi >= -65) {
    return "Good";
  }
  if (rssi >= -75) {
    return "Fair";
  }
  return "Weak";
}

export function NetworkTable() {
  const [scan, setScan] = useState(INITIAL_SCAN);
  const [sortBy, setSortBy] = useState("rssi");

  useEffect(() => {
    let active = true;
    const socket = createLiveSocket({
      onOpen: () => {},
      onClose: () => {},
      onError: () => {},
      onMessage: (messageEvent) => {
        if (!active) {
          return;
        }

        try {
          const event = JSON.parse(messageEvent.data);
          const latestScan = event.latest_scan;
          if (!latestScan || latestScan.scan_id === null) {
            return;
          }

          setScan({
            lastObservedAt: latestScan.completed_at,
            networks: latestScan.networks ?? [],
          });
        } catch {
          // ConnectionStatus reports transport errors; ignore malformed table updates.
        }
      },
    });

    return () => {
      active = false;
      socket.close();
    };
  }, []);

  const networks = useMemo(() => sortNetworks(scan.networks, sortBy), [scan.networks, sortBy]);
  const summary = useMemo(() => {
    const hidden = scan.networks.filter((network) => network.ssid === "").length;
    const open = scan.networks.filter((network) => network.encryption === "Open").length;
    const strongest = scan.networks.reduce(
      (best, network) => (best === null || network.rssi_dbm > best ? network.rssi_dbm : best),
      null,
    );

    return {
      hidden,
      open,
      secured: scan.networks.length - open,
      strongest,
    };
  }, [scan.networks]);

  return (
    <section className="panel network-panel" aria-labelledby="networks-heading">
      <div className="panel-heading">
        <div>
          <p className="panel-kicker">Live scan inventory</p>
          <h2 id="networks-heading">Nearby networks</h2>
        </div>
        <span className="count-badge">{networks.length} detected</span>
      </div>
      <dl className="scan-summary" aria-label="Current scan summary">
        <div>
          <dt>Networks</dt>
          <dd>{networks.length}</dd>
        </div>
        <div>
          <dt>Strongest signal (dBm)</dt>
          <dd>{summary.strongest === null ? "—" : summary.strongest}</dd>
        </div>
        <div>
          <dt>Open</dt>
          <dd>{summary.open}</dd>
        </div>
        <div>
          <dt>Secured</dt>
          <dd>{summary.secured}</dd>
        </div>
        <div>
          <dt>Hidden</dt>
          <dd>{summary.hidden}</dd>
        </div>
      </dl>
      <div className="network-toolbar">
        <p className="muted">Last observed: {formatTimestamp(scan.lastObservedAt)}</p>
        <div className="sort-controls" aria-label="Sort networks">
          <span>Sort by</span>
          <button className="button button-quiet" type="button" onClick={() => setSortBy("rssi")} disabled={sortBy === "rssi"}>
          RSSI
          </button>
          <button className="button button-quiet" type="button" onClick={() => setSortBy("ssid")} disabled={sortBy === "ssid"}>
          SSID
          </button>
        </div>
      </div>
      {networks.length === 0 ? (
        <p className="empty-state">No networks were found in the latest completed scan.</p>
      ) : (
        <div className="table-wrap">
          <table>
          <thead>
            <tr>
              <th scope="col">SSID</th>
              <th scope="col">BSSID</th>
              <th scope="col">RSSI</th>
              <th scope="col">Channel</th>
              <th scope="col">Encryption</th>
              <th scope="col">Last observed</th>
            </tr>
          </thead>
          <tbody>
            {networks.map((network) => (
              <tr key={network.bssid}>
                <td title={networkName(network.ssid)}>{networkName(network.ssid)}</td>
                <td>{network.bssid}</td>
                <td>
                  <span className={`signal signal-${signalLabel(network.rssi_dbm).toLowerCase()}`}>
                    {network.rssi_dbm} dBm
                  </span>
                </td>
                <td>{network.channel}</td>
                <td>{network.encryption}</td>
                <td>{formatTimestamp(scan.lastObservedAt)}</td>
              </tr>
            ))}
          </tbody>
          </table>
        </div>
      )}
    </section>
  );
}