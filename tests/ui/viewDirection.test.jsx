import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

// Leaflet stub that records every shape the map draws.
const state = vi.hoisted(() => ({ maps: [], groups: [], shapes: [] }));
vi.mock('leaflet-draw', () => ({}));
vi.mock('leaflet', () => {
  const shape = (kind, args) => {
    const s = {
      kind, args, layers: [],
      addTo: vi.fn(function () { return this; }),
      clearLayers: vi.fn(function () { this.layers = []; }),
      addLayer: vi.fn(function (l) { this.layers.push(l); }),
      bindPopup: vi.fn(), bindTooltip: vi.fn(), on: vi.fn(), getBounds: () => [],
      setLatLngs: vi.fn(), hasLayer: () => false, removeLayer: vi.fn(),
    };
    state.shapes.push(s);
    return s;
  };
  const make = (kind) => vi.fn((...args) => shape(kind, args));
  return { default: {
    map: vi.fn(() => {
      const map = { remove: vi.fn(), addLayer: vi.fn(), addControl: vi.fn(), removeLayer: vi.fn(), hasLayer: () => true, fitBounds: vi.fn(), flyTo: vi.fn(), invalidateSize: vi.fn(), on: vi.fn(), off: vi.fn(), getZoom: () => 11, setView: vi.fn(), panTo: vi.fn() };
      state.maps.push(map);
      return map;
    }),
    tileLayer: make('tile'),
    layerGroup: vi.fn(() => { const g = shape('group', []); state.groups.push(g); return g; }),
    FeatureGroup: function () { return shape('feature', []); },
    Control: { Draw: function () {} }, Draw: { Event: {} },
    polygon: make('polygon'), polyline: make('polyline'), circleMarker: make('circleMarker'),
    marker: make('marker'), divIcon: vi.fn((opts) => ({ divIcon: opts })), rectangle: make('rectangle'),
  } };
});
import MapContainer from '../../dashboard/src/components/MapContainer.jsx';

// Layer groups in creation order inside MapContainer.
const G = { footprints: 1, viewDirection: 4, viewCone: 5, imageMission: 6, imageArrows: 7, imageCone: 8 };
const LAYERS = { path: true, footprints: true, heatmap: true, markers: true, viewDirection: true };

const nadirCorners = [
  { lat: 32.001, lon: 34.0 }, { lat: 32.001, lon: 34.001 }, { lat: 32.0, lon: 34.001 }, { lat: 32.0, lon: 34.0 },
];
const tiltedCorners = [
  { lat: 32.004, lon: 34.0 }, { lat: 32.004, lon: 34.001 }, { lat: 32.002, lon: 34.001 }, { lat: 32.002, lon: 34.0 },
];
const fpMeasured = {
  nadir: { lat: 32.0005, lon: 34.0005 }, corners: nadirCorners, width_m: 100, height_m: 80, altitude_m: 100,
  camera_yaw: 90, camera_pitch: 45, look_at: { lat: 32.003, lon: 34.0005 },
  view_corners: tiltedCorners, view_truncated: true, angles_source: 'gimbal',
};
const fpDerived = {
  nadir: { lat: 32.01, lon: 34.01 }, corners: nadirCorners, width_m: 100, height_m: 80, altitude_m: 100,
  camera_yaw: 0, camera_pitch: 0, look_at: { lat: 32.01, lon: 34.01 },
  view_corners: nadirCorners, view_truncated: false, angles_source: 'derived',
};
const fpOldBackend = { nadir: { lat: 32.02, lon: 34.02 }, corners: nadirCorners, width_m: 100, height_m: 80, altitude_m: 100 };

let root, container;
const t = (key) => (key === 'compass' ? 'N,NE,E,SE,S,SW,W,NW' : key);
const props = (extra = {}) => ({
  fpData: { footprints: [fpMeasured, fpDerived] }, hmData: null, layers: LAYERS, lang: 'en', t,
  mapStyle: 'dark', activeWaypoint: -1, onWaypointClick: () => {}, onPolygonDrawn: () => {}, ...extra,
});
const group = (name) => state.groups[G[name]];

beforeEach(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  state.maps = []; state.groups = []; state.shapes = [];
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} });
  container = document.createElement('div'); document.body.append(container);
  root = createRoot(container);
});
afterEach(() => { act(() => root.unmount()); container.remove(); vi.unstubAllGlobals(); });

test('one arrow per waypoint, rotated to camera_yaw, styled by data source', () => {
  act(() => root.render(<MapContainer {...props()} />));
  const arrows = group('viewDirection').layers;
  expect(arrows).toHaveLength(2);
  const [measured, derived] = arrows.map((a) => a.args[1].icon.divIcon.html);
  expect(measured).toContain('rotate(90deg)');
  expect(measured).toContain('#f59e0b');
  expect(measured).not.toContain('stroke-dasharray');
  expect(derived).toContain('rotate(0deg)');
  expect(derived).toContain('stroke-dasharray');
  arrows.forEach((a) => expect(a.args[1].interactive).toBe(false)); // waypoint clicks pass through
});

test('footprint layer draws the real view, not the straight-down rectangle', () => {
  act(() => root.render(<MapContainer {...props()} />));
  const polys = group('footprints').layers;
  expect(polys[0].args[0]).toEqual(tiltedCorners.map((c) => [c.lat, c.lon]));
  expect(polys[1].args[0]).toEqual(nadirCorners.map((c) => [c.lat, c.lon]));
});

test('view cone appears only for the active waypoint', () => {
  act(() => root.render(<MapContainer {...props()} />));
  expect(group('viewCone').layers).toHaveLength(0);

  act(() => root.render(<MapContainer {...props({ activeWaypoint: 0 })} />));
  const kinds = group('viewCone').layers.map((s) => s.kind);
  // view footprint, flashlight triangle, clipped far edge, line to look_at, look_at dot
  expect(kinds).toEqual(['polygon', 'polygon', 'polyline', 'polyline', 'circleMarker']);
  const truncatedEdge = group('viewCone').layers[2];
  expect(truncatedEdge.args[1].dashArray).toBe('2 8');

  act(() => root.render(<MapContainer {...props({ activeWaypoint: 1 })} />));
  // straight-down camera: no flashlight triangle, not truncated
  expect(group('viewCone').layers.map((s) => s.kind)).toEqual(['polygon', 'polyline', 'circleMarker']);
});

test('popup shows camera direction, tilt, source and clipping', () => {
  act(() => root.render(<MapContainer {...props()} />));
  const popup = group('footprints').layers[0].bindPopup.mock.calls[0][0];
  expect(popup).toContain('<b>pCam</b> 90° E · pTilt 45° (camGimbal)');
  expect(popup).toContain('pCamTrunc');
});

test('turning the layer off hides arrows and cone', () => {
  act(() => root.render(<MapContainer {...props({ activeWaypoint: 0 })} />));
  const map = state.maps[0];
  act(() => root.render(<MapContainer {...props({ activeWaypoint: 0, layers: { ...LAYERS, viewDirection: false } })} />));
  expect(map.removeLayer).toHaveBeenCalledWith(group('viewDirection'));
  expect(map.removeLayer).toHaveBeenCalledWith(group('viewCone'));
});

test('footprints without camera fields (older backend) still render', () => {
  act(() => root.render(<MapContainer {...props({ fpData: { footprints: [fpOldBackend] }, activeWaypoint: 0 })} />));
  expect(group('viewDirection').layers).toHaveLength(0);
  expect(group('viewCone').layers).toHaveLength(0);
  expect(group('footprints').layers).toHaveLength(1);
});

// ── Image missions ───────────────────────────────────────────────
const imgMeasured = { ...fpMeasured, filename: 'DJI_0001.JPG', timestamp: '2024:05:01 10:00:00' };
const imgNadir = { ...fpDerived, filename: 'DJI_0002.JPG' };
const imageFpData = { mission_id: 'IMG', footprints: [imgMeasured, imgNadir] };

test('image mission draws its footprints, camera positions and arrows', () => {
  act(() => root.render(<MapContainer {...props({ fpData: null, imageFpData })} />));
  const kinds = group('imageMission').layers.map((s) => s.kind);
  // route, then polygon + camera marker per image
  expect(kinds).toEqual(['polyline', 'polygon', 'circleMarker', 'polygon', 'circleMarker']);
  expect(group('imageMission').layers[1].args[0]).toEqual(tiltedCorners.map((c) => [c.lat, c.lon]));
  expect(group('imageArrows').layers).toHaveLength(2);
  expect(state.maps[0].fitBounds).toHaveBeenCalledTimes(1);
});

test('image popup shows the file name and camera direction', () => {
  act(() => root.render(<MapContainer {...props({ fpData: null, imageFpData })} />));
  const popup = group('imageMission').layers[1].bindPopup.mock.calls[0][0];
  expect(popup).toContain('DJI_0001.JPG');
  expect(popup).toContain('<b>pCam</b> 90° E · pTilt 45° (camGimbal)');
  expect(popup).not.toContain('pBat'); // no telemetry-only fields
});

test('clicking an image selects it and draws its view cone', () => {
  const onImageClick = vi.fn();
  act(() => root.render(<MapContainer {...props({ fpData: null, imageFpData, onImageClick })} />));
  const marker = group('imageMission').layers[2];
  const [event, handler] = marker.on.mock.calls[0];
  expect(event).toBe('click');
  handler();
  expect(onImageClick).toHaveBeenCalledWith(0);

  expect(group('imageCone').layers).toHaveLength(0);
  act(() => root.render(<MapContainer {...props({ fpData: null, imageFpData, onImageClick, activeImage: 0 })} />));
  expect(group('imageCone').layers.map((s) => s.kind)).toEqual(['polygon', 'polygon', 'polyline', 'polyline', 'circleMarker']);
});

test('image overlay and telemetry mission are drawn side by side', () => {
  act(() => root.render(<MapContainer {...props({ imageFpData })} />));
  expect(group('viewDirection').layers).toHaveLength(2);
  expect(group('imageArrows').layers).toHaveLength(2);
  // a telemetry re-render keeps the image overlay
  act(() => root.render(<MapContainer {...props({ imageFpData, fpData: { footprints: [fpDerived] } })} />));
  expect(group('imageMission').layers.length).toBeGreaterThan(0);
});

test('image layer toggle hides the overlay; camera toggle hides its arrows', () => {
  act(() => root.render(<MapContainer {...props({ imageFpData, activeImage: 0 })} />));
  const map = state.maps[0];
  act(() => root.render(<MapContainer {...props({ imageFpData, activeImage: 0, layers: { ...LAYERS, viewDirection: false } })} />));
  expect(map.removeLayer).toHaveBeenCalledWith(group('imageArrows'));
  expect(map.removeLayer).toHaveBeenCalledWith(group('imageCone'));
  expect(map.removeLayer).not.toHaveBeenCalledWith(group('imageMission'));
  act(() => root.render(<MapContainer {...props({ imageFpData, layers: { ...LAYERS, imageMission: false } })} />));
  expect(map.removeLayer).toHaveBeenCalledWith(group('imageMission'));
});
