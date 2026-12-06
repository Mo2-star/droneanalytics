/**
 * Live drone state, kept outside React.
 *
 * The backend streams about four messages a second. Keeping them in React
 * state would rebuild the whole dashboard each time, so components subscribe
 * to this store instead: the live panel with useSyncExternalStore, and the map
 * imperatively, so the map moves without any React render.
 */
import {
  connectLive, disconnectLive, fetchLiveStatus, returnHomeLive, startLiveMission, uploadLiveMission,
} from './api';

export const MAX_TRAIL = 5000;          // path points kept
export const MAX_COVERED = 1500;        // footprint polygons kept
export const COVER_INTERVAL_MS = 1000;  // one covered-area polygon per second
const RECONNECT_MS = 2000;

function initialState() {
  return {
    phase: 'idle',          // idle | connecting | live
    problem: null,          // null | 'stream' (browser lost the WebSocket)
    address: '',
    missionId: null,
    rows: 0,
    backendError: '',       // last error the drone link reported
    requestError: '',       // last error from a connect/disconnect request
    data: null,             // latest drone state from the backend
    footprint: null,        // latest camera footprint, null while on the ground
    trail: [],              // [[lat, lon], ...]
    covered: [],            // [[[lat, lon] x4], ...], newest last
    coveredTotal: 0,        // polygons ever added since the last reset
    lastCoveredAt: 0,
    epoch: 0,               // bumped when trail/covered are reset
    follow: true,
    busy: false,
    uploaded: null,         // mission last sent to the drone: {token, waypoints, altitude_m, speed_m_s, signature}
    commandBusy: false,     // a mission upload or start is in progress
    notice: null,           // 'uploaded' | 'started' | 'returning', shown after a command succeeded
    commandError: '',       // why the last command was refused
    progress: null,         // {phase, waypoint, waypoints} for the mission started from here
  };
}

export const MAX_DRONE_SPEED_M_S = 30;

/** A string that changes whenever the planned route changes. */
export function missionSignature(mission) {
  return (mission?.waypoints ?? []).map((wp) => `${wp.lat.toFixed(6)},${wp.lon.toFixed(6)},${wp.alt}`).join(';');
}

/** The drone's cruise speed in m/s from a catalog entry, or null to use the autopilot's own. */
export function cruiseSpeedMs(drone) {
  const kmh = Number(drone?.cruise_speed_kmh);
  if (!Number.isFinite(kmh) || kmh <= 0) return null;
  return Math.min(MAX_DRONE_SPEED_M_S, Math.round((kmh / 3.6) * 10) / 10);
}

/** Fold one WebSocket message into the state. Pure, so it can be tested. */
export function applyStreamMessage(prev, message, now = Date.now()) {
  const data = message.state ?? null;
  let { trail, covered, coveredTotal, lastCoveredAt } = prev;

  if (data && Number.isFinite(data.lat) && Number.isFinite(data.lon)) {
    const last = trail[trail.length - 1];
    if (!last || last[0] !== data.lat || last[1] !== data.lon) {
      trail = [...trail.slice(-(MAX_TRAIL - 1)), [data.lat, data.lon]];
    }
  }

  const corners = message.footprint?.view_corners ?? message.footprint?.corners;
  if (Array.isArray(corners) && corners.length === 4 && now - lastCoveredAt >= COVER_INTERVAL_MS) {
    covered = [...covered.slice(-(MAX_COVERED - 1)), corners.map((c) => [c.lat, c.lon])];
    coveredTotal += 1;
    lastCoveredAt = now;
  }

  return {
    ...prev,
    phase: message.connected ? 'live' : 'connecting',
    problem: null,
    address: message.address ?? prev.address,
    missionId: message.mission_id ?? prev.missionId,
    rows: message.rows ?? 0,
    backendError: message.error ?? '',
    data,
    footprint: message.footprint ?? null,
    progress: message.progress ?? null,
    trail,
    covered,
    coveredTotal,
    lastCoveredAt,
  };
}

let state = initialState();
const listeners = new Set();
let socket = null;
let wanted = false;
let reconnectTimer = null;

function setState(update) {
  state = typeof update === 'function' ? update(state) : { ...state, ...update };
  listeners.forEach((listener) => listener());
}

function resetTrack() {
  return { trail: [], covered: [], coveredTotal: 0, lastCoveredAt: 0, epoch: state.epoch + 1 };
}

function openSocket() {
  const scheme = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  const ws = new WebSocket(`${scheme}//${window.location.host}/live/stream`);
  socket = ws;
  ws.onmessage = (event) => {
    try {
      const message = JSON.parse(event.data);
      setState((prev) => applyStreamMessage(prev, message));
    } catch {
      // Ignore a malformed message; the next one replaces it.
    }
  };
  ws.onclose = () => {
    if (socket !== ws) return; // closed on purpose
    socket = null;
    if (!wanted) return;
    setState({ problem: 'stream', phase: 'connecting' });
    reconnectTimer = window.setTimeout(() => {
      reconnectTimer = null;
      if (wanted && !socket) openSocket();
    }, RECONNECT_MS);
  };
}

function startStream() {
  wanted = true;
  if (!socket && reconnectTimer === null) openSocket();
}

function stopStream() {
  wanted = false;
  if (reconnectTimer !== null) {
    window.clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
  const ws = socket;
  socket = null;
  ws?.close();
}

export const liveStore = {
  getState: () => state,

  subscribe(listener) {
    listeners.add(listener);
    return () => listeners.delete(listener);
  },

  async connect(address) {
    setState({ busy: true, requestError: '' });
    try {
      const result = await connectLive(address.trim());
      setState({
        ...resetTrack(), busy: false, phase: 'connecting', problem: null, backendError: '',
        address: result.address, missionId: result.mission_id, rows: 0, data: null, footprint: null,
        follow: true, uploaded: null, notice: null, commandError: '', progress: null,
      });
      stopStream();
      startStream();
    } catch (error) {
      setState({ busy: false, requestError: error.message });
    }
  },

  async disconnect() {
    setState({ busy: true, requestError: '' });
    stopStream();
    try {
      await disconnectLive();
    } catch (error) {
      setState({ requestError: error.message });
    }
    // The trail stays on the map so the flown path can still be inspected.
    setState({ busy: false, phase: 'idle', problem: null, backendError: '', footprint: null, uploaded: null, notice: null, commandError: '', progress: null });
  },

  /** On page load: pick up a connection the backend already has. */
  async syncStatus() {
    try {
      const status = await fetchLiveStatus();
      if (status?.connected && !wanted) {
        setState({
          phase: 'live', address: status.address ?? '', missionId: status.mission_id, rows: status.rows,
          progress: status.progress ?? null,
        });
        startStream();
      }
    } catch {
      // The backend may not be ready yet, or live telemetry may be unavailable.
    }
  },

  /** Put the planned survey on the drone. Does not arm or move it. */
  async uploadMission(mission, drone) {
    const waypoints = mission?.waypoints ?? [];
    if (!waypoints.length) return;
    setState({ commandBusy: true, commandError: '', notice: null });
    try {
      const speed = cruiseSpeedMs(drone);
      const result = await uploadLiveMission(waypoints, speed);
      setState({
        commandBusy: false, notice: 'uploaded',
        uploaded: {
          token: result.token, waypoints: result.waypoints, altitude_m: result.altitude_m,
          speed_m_s: result.speed_m_s, signature: missionSignature(mission),
        },
      });
    } catch (error) {
      setState({ commandBusy: false, commandError: error.message, uploaded: null });
    }
  },

  /** Arm, take off and fly the uploaded survey. The panel asks the user to confirm first. */
  async startMission() {
    const uploaded = state.uploaded;
    if (!uploaded) return;
    setState({ commandBusy: true, commandError: '', notice: null });
    try {
      await startLiveMission(uploaded.token);
      setState({ commandBusy: false, notice: 'started', uploaded: null });
    } catch (error) {
      setState({ commandBusy: false, commandError: error.message });
    }
  },

  /** Stop and return to launch. Never blocked by other commands. */
  async returnHome() {
    setState({ commandError: '', notice: null });
    try {
      await returnHomeLive();
      setState({ notice: 'returning' });
    } catch (error) {
      setState({ commandError: error.message });
    }
  },

  clearTrack() {
    setState({ ...resetTrack() });
  },

  setFollow(follow) {
    if (state.follow !== follow) setState({ follow });
  },

  /** Test helper: act as if the WebSocket delivered this message. */
  _receive(message, now) {
    setState((prev) => applyStreamMessage(prev, message, now));
  },

  /** Test helper. */
  _setCommandBusy(commandBusy) {
    setState({ commandBusy });
  },

  /** Test helper. */
  _reset() {
    stopStream();
    state = initialState();
    listeners.forEach((listener) => listener());
  },
};
