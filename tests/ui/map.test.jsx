import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

const state = vi.hoisted(() => ({ maps: [], tiles: [], observers: [] }));
vi.mock('leaflet-draw', () => ({}));
vi.mock('leaflet', () => {
  const shape = () => ({ addTo: vi.fn(function () { return this; }), clearLayers: vi.fn(), addLayer: vi.fn(), bindPopup: vi.fn(), bindTooltip: vi.fn(), on: vi.fn(), getBounds: () => [], setLatLngs: vi.fn(), hasLayer: () => false, removeLayer: vi.fn() });
  class Polygon { getLatLngs() { return [[{ lat: 32, lng: 34 }, { lat: 32.01, lng: 34 }, { lat: 32, lng: 34.01 }]]; } }
  return { default: {
    map: vi.fn(() => {
      const map = { handlers: {}, remove: vi.fn(), addLayer: vi.fn(), addControl: vi.fn(), removeLayer: vi.fn(), hasLayer: () => true, fitBounds: vi.fn(), invalidateSize: vi.fn(), off: vi.fn(), getZoom: () => 11, setView: vi.fn(), panTo: vi.fn(), on(event, callback) { this.handlers[event] = callback; } };
      state.maps.push(map);
      return map;
    }),
    tileLayer: vi.fn((url, options) => { const tile = { url, options, ...shape() }; state.tiles.push(tile); return tile; }),
    layerGroup: shape, FeatureGroup: function () { return shape(); },
    Control: { Draw: function () {} }, Draw: { Event: { CREATED: 'created', DELETED: 'deleted', EDITED: 'edited' } },
    Polygon, Rectangle: Polygon,
    polyline: vi.fn(shape), polygon: vi.fn(shape), marker: vi.fn(shape), divIcon: vi.fn((opts) => ({ divIcon: opts })),
  } };
});
import MapContainer from '../../dashboard/src/components/MapContainer.jsx';
import Header from '../../dashboard/src/components/Header.jsx';

let root, container;
const translate = (key) => key;
const baseProps = { fpData: null, hmData: null, layers: { path: true, footprints: true, heatmap: true, markers: true }, lang: 'en', t: translate, mapStyle: 'dark', activeWaypoint: -1, onWaypointClick: () => {}, onPolygonDrawn: () => {} };
beforeEach(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  state.maps = []; state.tiles = []; state.observers = [];
  vi.stubGlobal('ResizeObserver', class {
    constructor(callback) { this.callback = callback; state.observers.push(this); }
    observe() {} disconnect() {}
  });
  container = document.createElement('div'); document.body.append(container);
  root = createRoot(container);
});
afterEach(() => { act(() => root.unmount()); container.remove(); vi.unstubAllGlobals(); });

test('all map styles switch locally without destroying the map or overlays', () => {
  const localMap = {available: true, revision: 'abc', min_zoom: 5, max_zoom: 12, attribution: 'Map data'};
  act(() => root.render(<MapContainer {...baseProps} localMap={localMap} />));
  const map = state.maps[0];
  for (const mapStyle of ['light', 'satellite', 'terrain', 'demo']) {
    act(() => root.render(<MapContainer {...baseProps} mapStyle={mapStyle} localMap={localMap} />));
  }
  expect(state.maps).toHaveLength(1);
  expect(map.remove).not.toHaveBeenCalled();
  expect(state.tiles).toHaveLength(5);
  const expectedStyles = ['dark', 'light', 'satellite', 'terrain', 'demo'];
  state.tiles.forEach((tile, index) => {
    expect(tile.options.attribution).toBeTruthy();
    expect(tile.url).toBe(`/tiles/${expectedStyles[index]}/{z}/{x}/{y}?v=abc`);
  });
  expect(map.removeLayer).toHaveBeenCalledTimes(4);
  act(() => root.render(<MapContainer {...baseProps} mapStyle="none" />));
  expect(state.tiles).toHaveLength(5);
  expect(map.remove).not.toHaveBeenCalled();
  expect(container.textContent).not.toContain('Local map not installed');
});

test('drawing uses the current callback after drone selection changes', () => {
  const initial = vi.fn(), current = vi.fn();
  act(() => root.render(<MapContainer {...baseProps} onPolygonDrawn={initial} />));
  act(() => root.render(<MapContainer {...baseProps} onPolygonDrawn={current} />));
  act(() => state.maps[0].handlers.deleted());
  expect(initial).not.toHaveBeenCalled();
  expect(current).toHaveBeenCalledWith(null);
  expect(state.maps).toHaveLength(1);
});

test('map dimensions are recalculated when the layout changes', () => {
  act(() => root.render(<MapContainer {...baseProps} />));
  act(() => state.observers[0].callback());
  expect(state.maps[0].invalidateSize).toHaveBeenCalledWith({ pan: false });
});

test('offline mode never falls back to a third-party basemap', () => {
  act(() => root.render(<MapContainer {...baseProps} />));
  expect(state.tiles).toHaveLength(0);
  expect(container.textContent).toContain('Local map not installed');
  act(() => root.render(<MapContainer {...baseProps} mapStyle="satellite"
    localMap={{ available: true, revision: '1', min_zoom: 5, max_zoom: 12, attribution: 'Test <script>' }} />));
  expect(state.tiles).toHaveLength(1);
  expect(state.tiles[0].url).toBe('/tiles/satellite/{z}/{x}/{y}?v=1');
  expect(state.tiles[0].options.maxNativeZoom).toBe(12);
  expect(state.tiles[0].options.attribution).toContain('&lt;script&gt;');
  act(() => root.render(<MapContainer {...baseProps} mapStyle="terrain" />));
  expect(state.tiles).toHaveLength(1);
  expect(state.maps[0].removeLayer).toHaveBeenCalled();
});


test('OpenStreetMap is opt-in, can switch back locally, and is blocked in offline-only mode', () => {
  const localMap = {available: true, revision: '1', min_zoom: 5, max_zoom: 12, attribution: 'Local'};
  act(() => root.render(<MapContainer {...baseProps} mapStyle="demo" onlineMapAllowed={true} localMap={localMap} />));
  expect(state.tiles.map(tile => tile.url)).toEqual(['/tiles/demo/{z}/{x}/{y}?v=1']);

  act(() => root.render(<MapContainer {...baseProps} mapStyle="osm-online" onlineMapAllowed={true} />));
  expect(state.maps).toHaveLength(1);
  const online = state.tiles.at(-1);
  expect(online.url).toBe('https://tile.openstreetmap.org/{z}/{x}/{y}.png');
  expect(online.options.attribution).toContain('OpenStreetMap contributors');
  expect(online.options.attribution).toContain('https://www.openstreetmap.org/copyright');
  expect(online.options.referrerPolicy).toBe('strict-origin-when-cross-origin');
  expect(online.options.maxNativeZoom).toBe(19);
  expect(container.textContent).toContain('viewed area is shared');
  const reportError = online.on.mock.calls.find(([name]) => name === 'tileerror')[1];
  act(() => reportError());
  expect(container.textContent).toContain('OpenStreetMap is not reachable');

  act(() => root.render(<MapContainer {...baseProps} mapStyle="satellite" onlineMapAllowed={true} localMap={localMap} />));
  expect(state.tiles.at(-1).url).toBe('/tiles/satellite/{z}/{x}/{y}?v=1');
  expect(state.maps[0].remove).not.toHaveBeenCalled();

  act(() => root.render(<MapContainer {...baseProps} mapStyle="osm-online" onlineMapAllowed={false} />));
  expect(state.tiles).toHaveLength(3);
  expect(container.textContent).toContain('Online map is unavailable');
});

test('actual map dropdown lists online and local choices separately', () => {
  const onMapStyleChange = vi.fn();
  const props = {lang: 'en', t: translate, theme: 'dark', mapStyle: 'demo',
    missions: [], selectedMission: '', onMapStyleChange};
  act(() => root.render(<Header {...props} />));
  const select = container.querySelector('#basemap-select');
  expect(select.querySelector('option[value="osm-online"]').disabled).toBe(true);
  expect(Array.from(select.querySelectorAll('option')).map(o => o.value))
    .toEqual(['osm-online', 'light', 'dark', 'satellite', 'terrain', 'demo', 'none']);
  act(() => root.render(<Header {...props} onlineMapAllowed={true} />));
  expect(select.querySelector('option[value="osm-online"]').disabled).toBe(false);
  act(() => { select.value = 'osm-online'; select.dispatchEvent(new Event('change', {bubbles: true})); });
  expect(onMapStyleChange).toHaveBeenCalledWith('osm-online');
});
