import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';

const mapState = vi.hoisted(() => ({ maps: [], shapes: [], markers: [] }));
vi.mock('leaflet-draw', () => ({}));
vi.mock('leaflet', () => {
  const shape = (kind) => {
    const s = {
      kind, layers: [],
      addTo: vi.fn(function (parent) { parent?.layers?.push(this); return this; }),
      addLayer: vi.fn(function (l) { this.layers.push(l); return this; }),
      removeLayer: vi.fn(function (l) { this.layers = this.layers.filter((x) => x !== l); }),
      hasLayer: vi.fn(function (l) { return this.layers.includes(l); }),
      clearLayers: vi.fn(function () { this.layers = []; }),
      setLatLngs: vi.fn(), setLatLng: vi.fn(), bindPopup: vi.fn(), bindTooltip: vi.fn(), on: vi.fn(),
      getBounds: () => [],
    };
    mapState.shapes.push(s);
    return s;
  };
  const Polygon = function () {};
  return { default: {
    map: vi.fn(() => {
      const map = {
        handlers: {}, remove: vi.fn(), addLayer: vi.fn(), addControl: vi.fn(), removeLayer: vi.fn(),
        hasLayer: () => true, fitBounds: vi.fn(), invalidateSize: vi.fn(), setView: vi.fn(), panTo: vi.fn(),
        getZoom: () => 12, off: vi.fn(),
        getBounds: () => ({ pad: () => ({ contains: () => map.inView }) }),
        on(event, cb) { this.handlers[event] = cb; },
        inView: true,
      };
      mapState.maps.push(map);
      return map;
    }),
    tileLayer: vi.fn(() => shape('tile')),
    layerGroup: vi.fn(() => shape('group')),
    FeatureGroup: function () { return shape('feature'); },
    Control: { Draw: function () {} }, Draw: { Event: { CREATED: 'c', DELETED: 'd', EDITED: 'e' } },
    Polygon, Rectangle: Polygon,
    polyline: vi.fn(() => shape('polyline')),
    polygon: vi.fn((latlngs, opts) => { const s = shape('polygon'); s.latlngs = latlngs; s.opts = opts; return s; }),
    marker: vi.fn((pos) => {
      const s = shape('marker');
      s.pos = pos;
      s.arrow = { style: {} };
      s.getElement = () => ({ querySelector: () => s.arrow });
      mapState.markers.push(s);
      return s;
    }),
    divIcon: vi.fn((opts) => ({ divIcon: opts })),
  } };
});

import MapContainer from '../../dashboard/src/components/MapContainer.jsx';
import LivePanel from '../../dashboard/src/components/Sidebar/LivePanel.jsx';
import dict from '../../dashboard/src/i18n/dict.js';
import {
  applyStreamMessage, liveStore, COVER_INTERVAL_MS, MAX_COVERED, MAX_TRAIL,
} from '../../dashboard/src/services/liveStore.js';

const t = (key) => dict.en[key] ?? key;
const corners = (lat) => [
  { lat: lat + 0.001, lon: 34.0 }, { lat: lat + 0.001, lon: 34.001 }, { lat, lon: 34.001 }, { lat, lon: 34.0 },
];
const message = (over = {}) => ({
  connected: true, address: 'tcp:127.0.0.1:5760', mission_id: 'LIVE_1', rows: 3, error: null,
  state: { lat: 32.0, lon: 34.0, alt_agl_m: 40, groundspeed_m_s: 5, battery_pct: 80, heading_deg: 90 },
  footprint: { corners: corners(32.0) },
  ...over,
});
const fresh = () => { liveStore._reset(); return liveStore.getState(); };

describe('applyStreamMessage', () => {
  test('records the position, the footprint and the connection status', () => {
    const s = applyStreamMessage(fresh(), message(), 10_000);
    expect(s.phase).toBe('live');
    expect(s.trail).toEqual([[32.0, 34.0]]);
    expect(s.covered).toHaveLength(1);
    expect(s.covered[0][0]).toEqual([32.001, 34.0]);
    expect(s.missionId).toBe('LIVE_1');
    expect(s.rows).toBe(3);
  });

  test('a standing drone does not grow the trail', () => {
    let s = applyStreamMessage(fresh(), message(), 10_000);
    s = applyStreamMessage(s, message(), 10_300);
    expect(s.trail).toHaveLength(1);
    s = applyStreamMessage(s, message({ state: { lat: 32.0001, lon: 34.0 } }), 10_600);
    expect(s.trail).toHaveLength(2);
  });

  test('covered polygons are added at most once per interval', () => {
    let s = fresh();
    for (let i = 0; i < 9; i += 1) s = applyStreamMessage(s, message(), 10_000 + i * 250);
    expect(s.covered).toHaveLength(3); // at +0, +1000, +2000 ms
    expect(s.coveredTotal).toBe(3);
    s = applyStreamMessage(s, message(), 10_000 + 8 * 250 + COVER_INTERVAL_MS);
    expect(s.covered).toHaveLength(4);
  });

  test('no footprint on the ground: position is kept, nothing is covered', () => {
    const s = applyStreamMessage(fresh(), message({ footprint: null }), 10_000);
    expect(s.trail).toHaveLength(1);
    expect(s.covered).toHaveLength(0);
    expect(s.footprint).toBeNull();
  });

  test('trail and covered area are capped but the total keeps counting', () => {
    let s = fresh();
    for (let i = 0; i < MAX_COVERED + 5; i += 1) {
      s = applyStreamMessage(s, message({ state: { lat: 32 + i * 1e-5, lon: 34 } }), 10_000 + i * COVER_INTERVAL_MS);
    }
    expect(s.covered).toHaveLength(MAX_COVERED);
    expect(s.coveredTotal).toBe(MAX_COVERED + 5);
    expect(s.trail.length).toBeLessThanOrEqual(MAX_TRAIL);
  });

  test('a lost drone link is reported as connecting with the backend error', () => {
    const s = applyStreamMessage(fresh(), message({ connected: false, error: 'TimeoutError: no heartbeat' }), 0);
    expect(s.phase).toBe('connecting');
    expect(s.backendError).toBe('TimeoutError: no heartbeat');
  });
});

describe('LivePanel', () => {
  let root, container, fetchMock, sockets;
  beforeEach(() => {
    globalThis.IS_REACT_ACT_ENVIRONMENT = true;
    liveStore._reset();
    window.localStorage.clear();
    sockets = [];
    vi.stubGlobal('WebSocket', class { constructor(url) { this.url = url; this.close = vi.fn(); sockets.push(this); } });
    fetchMock = vi.fn(async (path) => {
      if (path === '/live/status') return new Response(JSON.stringify({ connected: false }), { status: 200 });
      return new Response(JSON.stringify({ mission_id: 'LIVE_1', address: 'tcp:127.0.0.1:5760' }), { status: 200 });
    });
    vi.stubGlobal('fetch', fetchMock);
    container = document.createElement('div'); document.body.append(container);
    root = createRoot(container);
  });
  afterEach(() => { act(() => root.unmount()); container.remove(); liveStore._reset(); vi.unstubAllGlobals(); });

  const type = (input, value) => {
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
    setter.call(input, value);
    input.dispatchEvent(new Event('input', { bubbles: true }));
  };

  test('has no default address and refuses an empty one', async () => {
    window.localStorage.setItem('live.address', 'tcp:10.0.0.9:5760');   // nothing is ever pre-filled
    await act(async () => root.render(<LivePanel t={t} />));
    const input = container.querySelector('#live-address');
    expect(input.value).toBe('');
    expect(input.getAttribute('placeholder')).toBeNull();
    await act(async () => container.querySelector('button[type=submit]').click());
    expect(container.querySelector('.live-error').textContent).toBe(t('liveAddrRequired'));
    expect(fetchMock).not.toHaveBeenCalledWith('/live/connect', expect.anything());
  });

  test('connects with the typed address, opens the stream and does not store the address', async () => {
    await act(async () => root.render(<LivePanel t={t} />));
    await act(async () => type(container.querySelector('#live-address'), ' tcp:192.168.1.5:5760 '));
    await act(async () => container.querySelector('button[type=submit]').click());
    const call = fetchMock.mock.calls.find(([path]) => path === '/live/connect');
    expect(JSON.parse(call[1].body).address).toBe('tcp:192.168.1.5:5760');
    expect(sockets).toHaveLength(1);
    expect(sockets[0].url).toMatch(/^wss?:\/\/.+\/live\/stream$/);
    expect(window.localStorage.getItem('live.address')).toBeNull();
    expect(container.querySelector('button[type=submit]').textContent).toBe(t('liveDisconnect'));
  });

  test('shows the backend error when connecting is refused', async () => {
    fetchMock.mockImplementation(async (path) => (path === '/live/status'
      ? new Response(JSON.stringify({ connected: false }))
      : new Response(JSON.stringify({ detail: 'Address must start with one of: tcp:' }), { status: 422 })));
    await act(async () => root.render(<LivePanel t={t} />));
    await act(async () => type(container.querySelector('#live-address'), '/dev/ttyUSB0'));
    await act(async () => container.querySelector('button[type=submit]').click());
    expect(container.querySelector('.live-error').textContent).toContain('Address must start with');
    expect(sockets).toHaveLength(0);
    expect(container.querySelector('button[type=submit]').textContent).toBe(t('liveConnect'));
  });

  test('shows live values and a CSV link, then disconnects', async () => {
    await act(async () => root.render(<LivePanel t={t} />));
    await act(async () => type(container.querySelector('#live-address'), 'tcp:127.0.0.1:5760'));
    await act(async () => container.querySelector('button[type=submit]').click());
    await act(async () => liveStore._receive(message(), 10_000));
    expect(container.querySelector('.live-status').textContent).toContain(t('liveOn'));
    expect(container.querySelector('.live-grid').textContent).toContain('40.0 m');
    expect(container.querySelector('.live-grid').textContent).toContain('80 %');
    expect(container.querySelector('a.live-link').getAttribute('href')).toBe('/live/mission/LIVE_1/csv');

    await act(async () => container.querySelector('button[type=submit]').click());
    expect(fetchMock.mock.calls.some(([path]) => path === '/live/disconnect')).toBe(true);
    expect(sockets[0].close).toHaveBeenCalled();
    expect(container.querySelector('.live-status').textContent).toContain(t('liveIdle'));
  });

  test('picks up a connection the backend already has', async () => {
    fetchMock.mockImplementation(async () => new Response(JSON.stringify(
      { connected: true, address: 'tcp:127.0.0.1:5760', mission_id: 'LIVE_9', rows: 12 })));
    await act(async () => root.render(<LivePanel t={t} />));
    expect(sockets).toHaveLength(1);
    expect(liveStore.getState().missionId).toBe('LIVE_9');
  });

  test('a lost stream shows a retry message and reconnects', async () => {
    vi.useFakeTimers();
    try {
      await act(async () => root.render(<LivePanel t={t} />));
      await act(async () => type(container.querySelector('#live-address'), 'tcp:127.0.0.1:5760'));
      await act(async () => container.querySelector('button[type=submit]').click());
      await act(async () => sockets[0].onclose());
      expect(container.querySelector('.live-status').textContent).toContain(t('liveStreamLost'));
      await act(async () => { vi.advanceTimersByTime(2100); });
      expect(sockets).toHaveLength(2);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('mission controls', () => {
  let root, container, fetchMock, posts;
  const mission = { waypoints: [{ lat: 32.086, lon: 34.782, alt: 40 }, { lat: 32.0865, lon: 34.7825, alt: 40 }] };
  const drone = { id: 'x', cruise_speed_kmh: 36 };
  const flying = (over = {}) => message({ state: { lat: 32.0, lon: 34.0, alt_agl_m: 0, armed: false, mode: 'STABILIZE', ...over } });

  beforeEach(async () => {
    globalThis.IS_REACT_ACT_ENVIRONMENT = true;
    liveStore._reset();
    posts = [];
    vi.stubGlobal('WebSocket', class { constructor() { this.close = vi.fn(); } });
    fetchMock = vi.fn(async (path, options) => {
      if (options?.method === 'POST') posts.push({ path, body: options.body ? JSON.parse(options.body) : null });
      const reply = {
        '/live/status': { connected: false },
        '/live/connect': { mission_id: 'LIVE_1', address: 'tcp:127.0.0.1:5760' },
        '/live/mission/upload': { token: 'tok-1', items: 6, waypoints: 2, altitude_m: 40, speed_m_s: 10, returns_home: true },
        '/live/mission/start': {},
        '/live/return-home': {},
      }[path];
      return new Response(JSON.stringify(reply ?? {}), { status: 200 });
    });
    vi.stubGlobal('fetch', fetchMock);
    container = document.createElement('div'); document.body.append(container);
    root = createRoot(container);
  });
  afterEach(() => { act(() => root.unmount()); container.remove(); liveStore._reset(); vi.unstubAllGlobals(); });

  const render = (props = {}) => act(async () => root.render(<LivePanel t={t} mission={mission} drone={drone} {...props} />));
  const button = (label) => [...container.querySelectorAll('button')].find((b) => b.textContent.startsWith(label));
  const click = (el) => act(async () => el.click());
  async function goLive(over) {
    await render();
    const input = container.querySelector('#live-address');
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, 'tcp:127.0.0.1:5760');
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
    await click(container.querySelector('button[type=submit]'));
    await act(async () => liveStore._receive(flying(over), 10_000));
  }

  test('mission controls appear only while connected to a drone', async () => {
    await render();
    expect(container.querySelector('.live-mission')).toBeNull();
    expect(button(t('liveReturnHome'))).toBeUndefined();
    await goLive();
    expect(container.querySelector('.live-mission')).not.toBeNull();
    expect(button(t('liveReturnHome'))).toBeDefined();
  });

  test('says so when there is no planned mission and will not send one', async () => {
    await goLive();
    await render({ mission: null });
    expect(container.querySelector('.live-mission').textContent).toContain(t('liveNoMission'));
    expect(button(t('liveSend')).disabled).toBe(true);
  });

  test('sending uploads the planned waypoints with the drone speed and does not start anything', async () => {
    await goLive();
    await click(button(t('liveSend')));
    const upload = posts.find((p) => p.path === '/live/mission/upload');
    expect(upload.body.waypoints).toEqual(mission.waypoints);
    expect(upload.body.speed_m_s).toBe(10);                        // 36 km/h
    expect(posts.some((p) => p.path === '/live/mission/start')).toBe(false);
    expect(container.querySelector('.live-notice').textContent).toBe(t('liveSent'));
    expect(button(t('liveStart'))).toBeDefined();
  });

  test('the drone does not start until the user confirms, and cancel starts nothing', async () => {
    await goLive();
    await click(button(t('liveSend')));
    await click(button(t('liveStart')));
    const dialog = container.querySelector('[role=alertdialog]');
    expect(dialog.textContent).toContain('tcp:127.0.0.1:5760');
    expect(dialog.textContent).toContain('2 ' + t('liveWaypoints'));
    expect(dialog.textContent).toContain('40 m');
    expect(posts.some((p) => p.path === '/live/mission/start')).toBe(false);

    await click(button(t('liveCancel')));
    expect(container.querySelector('[role=alertdialog]')).toBeNull();
    expect(posts.some((p) => p.path === '/live/mission/start')).toBe(false);

    await click(button(t('liveStart')));
    await click(button(t('liveConfirmGo')));
    const start = posts.find((p) => p.path === '/live/mission/start');
    expect(start.body).toEqual({ token: 'tok-1', confirm: true });
    expect(container.querySelector('.live-notice').textContent).toBe(t('liveStarted'));
    expect(button(t('liveStart'))).toBeUndefined();                // cannot be started twice
  });

  test('editing the plan after sending withdraws the start button', async () => {
    await goLive();
    await click(button(t('liveSend')));
    await render({ mission: { waypoints: [{ lat: 32.087, lon: 34.782, alt: 40 }, mission.waypoints[1]] } });
    expect(button(t('liveStart'))).toBeUndefined();
    expect(container.textContent).toContain(t('liveStale'));
  });

  test('sending is blocked while the drone is armed', async () => {
    await goLive({ armed: true, mode: 'AUTO' });
    expect(button(t('liveSend')).disabled).toBe(true);
    expect(container.querySelector('.live-grid').textContent).toContain('AUTO · ' + t('liveArmed'));
  });

  test('return home is one click, needs no mission, and works while a start is pending', async () => {
    await goLive();
    await render({ mission: null });
    await click(button(t('liveReturnHome')));
    expect(posts.some((p) => p.path === '/live/return-home')).toBe(true);
    expect(container.querySelector('.live-notice').textContent).toBe(t('liveReturning'));

    await act(async () => liveStore._receive(flying({ armed: true }), 11_000));
    await act(async () => { liveStore._setCommandBusy?.(true); });
    expect(button(t('liveReturnHome')).disabled).toBe(false);
  });

  test('a refusal from the drone is shown to the user', async () => {
    await goLive();
    fetchMock.mockImplementation(async (path, options) => {
      if (path === '/live/mission/upload') return new Response(JSON.stringify({ detail: 'The drone is armed.' }), { status: 409 });
      return new Response('{}', { status: 200 });
    });
    await click(button(t('liveSend')));
    expect(container.querySelector('.live-error').textContent).toBe('The drone is armed.');
    expect(button(t('liveStart'))).toBeUndefined();
  });

  test('shows where the drone is in the mission, and says when it is over', async () => {
    await goLive();
    await click(button(t('liveSend')));
    await click(button(t('liveStart')));
    await click(button(t('liveConfirmGo')));
    expect(container.querySelector('.live-notice').textContent).toBe(t('liveStarted'));   // until the drone reports

    const progress = (p) => act(async () => liveStore._receive({ ...flying({ armed: true, mode: 'AUTO' }), progress: p }, 12_000));
    await progress({ phase: 'takeoff', waypoint: 0, waypoints: 12 });
    expect(container.querySelector('.live-progress-box').textContent).toContain(t('liveTakeoff'));
    expect(container.querySelector('.live-notice')).toBeNull();                          // replaced by the progress

    await progress({ phase: 'survey', waypoint: 5, waypoints: 12 });
    expect(container.querySelector('.live-progress-box').textContent).toContain('5 / 12');
    const bar = container.querySelector('progress');
    expect([bar.value, bar.max]).toEqual([5, 12]);

    await progress({ phase: 'returning', waypoint: 12, waypoints: 12 });
    expect(container.querySelector('.live-progress-box').textContent).toContain(t('liveReturningHome'));

    await progress({ phase: 'interrupted', waypoint: 0, waypoints: 12, mode: 'RTL' });
    expect(container.querySelector('.live-progress-box').textContent).toContain('RTL');
    expect(container.querySelector('.live-warn')).not.toBeNull();

    await progress({ phase: 'complete', waypoint: 12, waypoints: 12 });
    const box = container.querySelector('.live-progress-box');
    expect(box.textContent).toContain(t('liveComplete'));
    expect(box.classList.contains('live-done')).toBe(true);

    await progress({ phase: 'ended', waypoint: 0, waypoints: 12 });
    expect(container.querySelector('.live-progress-box').textContent).toContain(t('liveEnded'));
    expect(container.querySelector('progress')).toBeNull();
  });

  test('no progress box when the backend reports none', async () => {
    await goLive();
    expect(container.querySelector('.live-progress-box')).toBeNull();
  });

  test('picks up the progress of a mission that was already running after a page reload', async () => {
    fetchMock.mockImplementation(async () => new Response(JSON.stringify({
      connected: true, address: 'tcp:127.0.0.1:5760', mission_id: 'LIVE_9', rows: 40,
      progress: { phase: 'survey', waypoint: 3, waypoints: 8 },
    })));
    await render();
    expect(liveStore.getState().progress.waypoint).toBe(3);
  });

  test('disconnecting forgets the uploaded mission', async () => {
    await goLive();
    await click(button(t('liveSend')));
    expect(liveStore.getState().uploaded).not.toBeNull();
    await click(container.querySelector('button[type=submit]'));
    expect(liveStore.getState().uploaded).toBeNull();
  });
});

describe('live layer on the map', () => {
  let root, container;
  const props = { fpData: null, hmData: null, layers: { path: true }, lang: 'en', t: (k) => k, mapStyle: 'dark', activeWaypoint: -1, onWaypointClick: () => {}, onPolygonDrawn: () => {} };
  beforeEach(() => {
    globalThis.IS_REACT_ACT_ENVIRONMENT = true;
    mapState.maps = []; mapState.shapes = []; mapState.markers = [];
    liveStore._reset();
    vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} });
    container = document.createElement('div'); document.body.append(container);
    root = createRoot(container);
    act(() => root.render(<MapContainer {...props} />));
  });
  afterEach(() => { act(() => root.unmount()); container.remove(); liveStore._reset(); vi.unstubAllGlobals(); });

  test('draws the drone, points it along its heading and jumps to the first fix', () => {
    const map = mapState.maps[0];
    act(() => liveStore._receive(message({ state: { lat: 32.5, lon: 34.5, heading_deg: 135 } }), 1000));
    expect(mapState.markers).toHaveLength(1);
    expect(mapState.markers[0].arrow.style.transform).toBe('rotate(135deg)');
    expect(map.setView).toHaveBeenCalledWith([32.5, 34.5], 17, { animate: false });
    act(() => liveStore._receive(message({ state: { lat: 32.5001, lon: 34.5, heading_deg: 140 } }), 1300));
    expect(mapState.markers).toHaveLength(1);                       // moved, not recreated
    expect(mapState.markers[0].setLatLng).toHaveBeenCalledWith([32.5001, 34.5]);
    expect(mapState.markers[0].arrow.style.transform).toBe('rotate(140deg)');
  });

  test('follows the drone only when it leaves the view and follow is on', () => {
    const map = mapState.maps[0];
    act(() => liveStore._receive(message(), 1000));
    map.panTo.mockClear();
    map.inView = true;
    act(() => liveStore._receive(message({ state: { lat: 32.0002, lon: 34.0 } }), 1300));
    expect(map.panTo).not.toHaveBeenCalled();
    map.inView = false;
    act(() => liveStore._receive(message({ state: { lat: 32.01, lon: 34.0 } }), 1600));
    expect(map.panTo).toHaveBeenCalledWith([32.01, 34.0]);
  });

  test('dragging the map switches follow off', () => {
    const map = mapState.maps[0];
    expect(liveStore.getState().follow).toBe(true);
    act(() => map.handlers.dragstart());
    expect(liveStore.getState().follow).toBe(false);
    act(() => liveStore._receive(message(), 1000));
    map.panTo.mockClear();
    map.inView = false;
    act(() => liveStore._receive(message({ state: { lat: 32.5, lon: 34.0 } }), 1300));
    expect(map.panTo).not.toHaveBeenCalled();
  });

  test('covered polygons are added incrementally and cleared with the trail', () => {
    const polygons = () => mapState.shapes.filter((s) => s.kind === 'polygon' && s.opts?.stroke === false);
    act(() => liveStore._receive(message(), 1000));
    act(() => liveStore._receive(message({ state: { lat: 32.0001, lon: 34 } }), 1400));   // inside the interval
    act(() => liveStore._receive(message({ state: { lat: 32.0002, lon: 34 } }), 2100));
    expect(polygons()).toHaveLength(2);
    act(() => liveStore.clearTrack());
    const group = mapState.shapes.find((s) => s.kind === 'group' && s.clearLayers.mock.calls.length > 0
      && s.clearLayers.mock.calls.length >= 1);
    expect(group).toBeTruthy();
    act(() => liveStore._receive(message(), 5000));
    expect(polygons()).toHaveLength(3);   // drawing restarts after the clear
  });

  test('removes its layers and listeners when the map goes away', () => {
    const map = mapState.maps[0];
    act(() => root.unmount());
    expect(map.off).toHaveBeenCalledWith('dragstart', expect.any(Function));
    expect(map.removeLayer).toHaveBeenCalled();
    root = createRoot(container);   // keep afterEach unmount valid
  });
});
