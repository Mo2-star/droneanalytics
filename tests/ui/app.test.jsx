import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

const api = vi.hoisted(() => Object.fromEntries(`createCustomDrone fetchDrones fetchImageMissions fetchImageMosaic fetchMissionData fetchMissions fetchTask4Reference planMission recommendFlightParams projectGpsToPixel projectPixelToGps uploadTask4Reference uploadImageMissionFiles uploadMissionCsv saveFormatProfile fetchFormats inspectFormat deleteFormatProfile`.split(' ').map(name => [name, vi.fn()])));
vi.mock('../../dashboard/src/services/api', () => api);
const mapAPI = vi.hoisted(() => ({listMaps: vi.fn()}));
vi.mock('../../dashboard/src/services/maps', () => ({
  ...mapAPI, MAP_STYLES: ['light', 'dark', 'satellite', 'terrain'], uploadMap: vi.fn(), removeMap: vi.fn()
}));
vi.mock('../../dashboard/src/components/Header', () => ({ default: (props) => <div>
  <select id="missions" value={props.selectedMission} onChange={event => props.onMissionChange(event.target.value)}>
    <option value="" />{props.missions.map(m => <option key={m.mission_id} value={m.mission_id}>{m.mission_id}</option>)}
  </select>
  <button id="osm-choice" disabled={!props.onlineMapAllowed} onClick={() => props.onMapStyleChange('osm-online')}>Online map</button>
  <button id="upload" onClick={() => props.onUpload(new File(['csv'], 'mission.csv'))}>Upload</button>
</div> }));
vi.mock('../../dashboard/src/components/Sidebar/Sidebar', () => ({ default: (props) => <div>
  <button id="add-format" onClick={() => props.onAddFormat(new File(['x'], 'sample.csv'))} />
  <output id="format-status">{props.formatStatus}</output>
</div> }));
vi.mock('../../dashboard/src/components/MapContainer', () => ({ default: ({ fpData, mapStyle, onPolygonDrawn }) => <><button id="draw-area" onClick={() => onPolygonDrawn([{lat: 0.1, lon: 0.1}, {lat: 0.101, lon: 0.1}, {lat: 0.101, lon: 0.101}])}>Draw test area</button><output id="map-data">{fpData?.mission_id}:{fpData?.count}</output><output id="map-style">{mapStyle}</output></> }));
vi.mock('../../dashboard/src/hooks/useLanguage', () => {
  const t = key => key;
  return { useLanguage: () => ({ lang: 'en', t, toggleLang: () => {} }) };
});
vi.mock('../../dashboard/src/hooks/useTheme', () => ({ useTheme: () => ({ theme: 'dark', toggleTheme: () => {} }) }));
import App from '../../dashboard/src/App.jsx';

let root, container;
const response = (mission_id, count) => ({ footprints: { mission_id, count }, heatmap: {}, mosaic: {} });
beforeEach(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  for (const method of Object.values(api)) method.mockReset();
  mapAPI.listMaps.mockReset().mockResolvedValue({layers: [], offline_only: true});
  api.fetchMissions.mockResolvedValue([{ mission_id: 'M1' }, { mission_id: 'M2' }]);
  api.fetchDrones.mockResolvedValue({ drones: [] });
  api.fetchImageMissions.mockResolvedValue([]);
  api.fetchTask4Reference.mockResolvedValue(null);
  api.fetchMissionData.mockResolvedValue(response('M1', 1));
  api.uploadMissionCsv.mockResolvedValue({ total_rows: 2 });
  api.fetchFormats.mockResolvedValue({ builtin: [], profiles: [] });
  container = document.createElement('div'); document.body.append(container);
  root = createRoot(container);
});
afterEach(() => { act(() => root.unmount()); container.remove(); vi.useRealTimers(); });

test('uploading the same mission ID refreshes footprints and map data', async () => {
  api.fetchMissionData.mockResolvedValueOnce(response('M1', 1)).mockResolvedValueOnce(response('M1', 2));
  await act(async () => root.render(<App />));
  expect(container.querySelector('#map-data').textContent).toBe('M1:1');
  await act(async () => container.querySelector('#upload').click());
  expect(container.querySelector('#map-data').textContent).toBe('M1:2');
  expect(api.fetchMissionData).toHaveBeenCalledTimes(2);
});

test('a slow earlier mission response cannot replace the latest selection', async () => {
  let finishFirst;
  api.fetchMissionData.mockImplementationOnce(() => new Promise(resolve => { finishFirst = resolve; }))
    .mockResolvedValueOnce(response('M2', 5));
  await act(async () => root.render(<App />));
  const firstSignal = api.fetchMissionData.mock.calls[0][1].signal;
  await act(async () => {
    const select = container.querySelector('#missions');
    select.value = 'M2'; select.dispatchEvent(new Event('change', { bubbles: true }));
  });
  expect(firstSignal.aborted).toBe(true);
  expect(container.querySelector('#map-data').textContent).toBe('M2:5');
  await act(async () => finishFirst(response('M1', 99)));
  expect(container.querySelector('#map-data').textContent).toBe('M2:5');
});

test('initial mission data loads when the backend starts after the frontend', async () => {
  vi.useFakeTimers();
  api.fetchMissions.mockRejectedValueOnce(new Error('backend starting'))
    .mockResolvedValueOnce([{ mission_id: 'M1' }]);
  await act(async () => root.render(<App />));
  expect(api.fetchMissionData).not.toHaveBeenCalled();
  await act(async () => vi.advanceTimersByTimeAsync(1000));
  expect(api.fetchMissions).toHaveBeenCalledTimes(2);
  expect(container.querySelector('#map-data').textContent).toBe('M1:1');
});

const detail = {
    code: 'needs_mapping', message: 'unknown columns', filename: 'mission.csv',
    headers: ['lat', 'lng', 'height(feet)', 'note'],
    suggestion: { mapping: { latitude: 'lat', longitude: 'lng' }, altitude_unit: 'ft' },
    sample_rows: [['32.1', '34.8', '164', 'x']],
    fields: [{ id: 'latitude', required: true }, { id: 'longitude', required: true }, { id: 'altitude', required: true }, { id: 'heading', required: false }],
};
const dialog = () => container.querySelector('[role="dialog"]');
const buttonNamed = text => [...dialog().querySelectorAll('button')].find(b => b.textContent === text);

test('an unknown CSV log offers a new format, then asks for its columns, saves and uploads again', async () => {
  api.uploadMissionCsv.mockRejectedValueOnce(Object.assign(new Error('unknown columns'), { detail }))
    .mockResolvedValueOnce({ total_rows: 1 });
  api.saveFormatProfile.mockResolvedValue({ profile: {} });
  await act(async () => root.render(<App />));
  await act(async () => container.querySelector('#upload').click());

  expect(dialog().textContent).toContain('Unknown format');
  expect(dialog().textContent).toContain('mission.csv');
  await act(async () => buttonNamed('Create format').click());

  const form = dialog();
  const submit = form.querySelector('button[type="submit"]');
  expect(submit.disabled).toBe(true);                       // altitude is still unmapped
  expect(form.querySelector('tbody').textContent).toContain('34.8');

  await act(async () => {
    const select = form.querySelector('select[aria-label="altitude"]');
    select.value = 'height(feet)'; select.dispatchEvent(new Event('change', { bubbles: true }));
  });
  expect(submit.disabled).toBe(false);
  await act(async () => submit.click());

  expect(api.saveFormatProfile).toHaveBeenCalledWith({
    name: 'mission', headers: detail.headers, altitude_unit: 'ft',
    mapping: { latitude: 'lat', longitude: 'lng', altitude: 'height(feet)' },
  });
  expect(api.uploadMissionCsv).toHaveBeenCalledTimes(2);
  expect(api.uploadMissionCsv.mock.calls[1][0]).toBe(api.uploadMissionCsv.mock.calls[0][0]);
  expect(dialog()).toBeNull();
});

test('declining to create a format leaves the file unloaded', async () => {
  api.uploadMissionCsv.mockRejectedValueOnce(Object.assign(new Error('unknown columns'), { detail }));
  await act(async () => root.render(<App />));
  await act(async () => container.querySelector('#upload').click());
  await act(async () => buttonNamed('Cancel').click());
  expect(dialog()).toBeNull();
  expect(api.uploadMissionCsv).toHaveBeenCalledTimes(1);
  expect(api.saveFormatProfile).not.toHaveBeenCalled();
});

test('adding a new format from a sample goes straight to the columns and only saves', async () => {
  const mapping = { ...detail, suggestion: { mapping: { latitude: 'lat', longitude: 'lng', altitude: 'height(feet)' }, altitude_unit: 'ft' } };
  api.inspectFormat.mockResolvedValue({ status: 'new', filename: 'mission.csv', mapping });
  api.saveFormatProfile.mockResolvedValue({ profile: { name: 'mission' } });
  await act(async () => root.render(<App />));
  await act(async () => container.querySelector('#add-format').click());

  expect(dialog().textContent).toContain('New format');
  await act(async () => dialog().querySelector('button[type="submit"]').click());
  expect(api.saveFormatProfile).toHaveBeenCalledTimes(1);
  expect(api.uploadMissionCsv).not.toHaveBeenCalled();
  expect(api.fetchFormats).toHaveBeenCalledTimes(2);          // the list is refreshed
  expect(container.querySelector('#format-status').textContent).toBe('Format saved: mission');
});

test('a format that already exists asks before setting it up again, and replaces it', async () => {
  const profile = { id: 'p1', name: 'AirData', mapping: { latitude: 'lat', longitude: 'lng', altitude: 'height(feet)' } };
  api.inspectFormat.mockResolvedValue({ status: 'saved', filename: 'mission.csv', profile,
    mapping: { ...detail, suggestion: { mapping: profile.mapping, altitude_unit: 'ft' } } });
  api.saveFormatProfile.mockResolvedValue({ profile });
  await act(async () => root.render(<App />));
  await act(async () => container.querySelector('#add-format').click());

  expect(dialog().textContent).toContain('Format already exists');
  expect(dialog().textContent).toContain('AirData');
  await act(async () => buttonNamed('Set up again').click());
  expect(dialog().querySelector('input').value).toBe('AirData');
  await act(async () => dialog().querySelector('button[type="submit"]').click());
  expect(api.saveFormatProfile.mock.calls[0][0]).toMatchObject({ name: 'AirData', replaces: 'p1' });
});

test('a built-in format is reported as existing with nothing to add', async () => {
  api.inspectFormat.mockResolvedValue({ status: 'builtin', filename: 'flight.tlog', format: { id: 'ardupilot_tlog', label: 'ArduPilot telemetry log (.tlog)' } });
  await act(async () => root.render(<App />));
  await act(async () => container.querySelector('#add-format').click());
  expect(dialog().textContent).toContain('ArduPilot telemetry log');
  expect(buttonNamed('Set up again')).toBeUndefined();
  await act(async () => buttonNamed('Close').click());
  expect(dialog()).toBeNull();
});

test('a successful upload selects the first uploaded mission', async () => {
  api.fetchMissions.mockResolvedValueOnce([{ mission_id: 'M1' }, { mission_id: 'M2' }])
    .mockResolvedValue([{ mission_id: 'M1' }, { mission_id: 'M2' }, { mission_id: 'NEW' }]);
  api.uploadMissionCsv.mockResolvedValueOnce({ total_rows: 3, missions: ['NEW'] });
  api.fetchMissionData.mockImplementation(id => Promise.resolve(response(id, 3)));
  await act(async () => root.render(<App />));
  expect(container.querySelector('#missions').value).toBe('M1');
  await act(async () => container.querySelector('#upload').click());
  expect(container.querySelector('#missions').value).toBe('NEW');
  expect(container.querySelector('#map-data').textContent).toBe('NEW:3');
});


test('normal launch permits explicit OSM selection but starts on the local grid', async () => {
  mapAPI.listMaps.mockResolvedValue({layers: [], offline_only: false});
  await act(async () => root.render(<App />));
  expect(container.querySelector('#map-style').textContent).toBe('demo');
  expect(container.querySelector('#osm-choice').disabled).toBe(false);
  await act(async () => container.querySelector('#osm-choice').click());
  expect(container.querySelector('#map-style').textContent).toBe('osm-online');
});

test('strict offline launch leaves online maps disabled', async () => {
  await act(async () => root.render(<App />));
  expect(container.querySelector('#map-style').textContent).toBe('demo');
  expect(container.querySelector('#osm-choice').disabled).toBe(true);
  await act(async () => container.querySelector('#osm-choice').click());
  expect(container.querySelector('#map-style').textContent).toBe('demo');
});

test('assistant settings reach existing planner only when an area is explicitly drawn', async () => {
  api.planMission.mockResolvedValue({waypoints: [], route_distance_m: 0});
  await act(async () => root.render(<App />));
  const byLabel = label => [...container.querySelectorAll('button')].find(b => b.textContent === label);
  await act(async () => byLabel('Mission assistant').click());
  await act(async () => byLabel('Plan route').click());
  await act(async () => byLabel('Apply to map planner').click());
  expect(api.planMission).not.toHaveBeenCalled();
  await act(async () => container.querySelector('#draw-area').click());
  expect(api.planMission.mock.calls[0][1]).toEqual({altitude_m: 100, overlap_h: .7, overlap_v: .7});
});
