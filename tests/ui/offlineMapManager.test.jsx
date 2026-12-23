import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';
const api = vi.hoisted(() => ({ uploadMap: vi.fn(), removeMap: vi.fn() }));
vi.mock('../../dashboard/src/services/maps', () => ({
  MAP_STYLES: ['light', 'dark', 'satellite', 'terrain'], ...api,
}));
import OfflineMapManager from '../../dashboard/src/components/OfflineMapManager.jsx';

let root, container;
const row = {style: 'satellite', available: true, name: 'Local test', min_zoom: 4, max_zoom: 12, tile_count: 2, bounds: [1,2,3,4], size_bytes: 4096};
const catalog = {layers: [row], directory: 'maps', max_upload_bytes: 1000000};
beforeEach(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement('div');
  document.body.append(container); root = createRoot(container);
});
afterEach(() => {act(() => root.unmount()); container.remove(); vi.resetAllMocks();});

test('manager shows installed coverage, and selects a local map', () => {
  const onShowMap = vi.fn(), onClose = vi.fn();
  act(() => root.render(<OfflineMapManager lang="en" catalog={catalog} onShowMap={onShowMap} onClose={onClose} />));
  expect(container.textContent).toContain('Local test');
  expect(container.textContent).toContain('Zoom 4–12');
  const button = [...container.querySelectorAll('button')].find(b => b.textContent === 'Show on map' && !b.disabled);
  act(() => button.click());
  expect(onShowMap).toHaveBeenCalledWith(row);
  expect(onClose).toHaveBeenCalled();
});

test('manager imports a selected MBTiles and refreshes the catalog', async () => {
  api.uploadMap.mockResolvedValue(row);
  const onRefresh = vi.fn().mockResolvedValue(catalog);
  act(() => root.render(<OfflineMapManager lang="en" catalog={catalog} onRefresh={onRefresh} />));
  const input = container.querySelector('input[type=file]');
  const file = new File(['db'], 'local.mbtiles');
  Object.defineProperty(input, 'files', {value: [file]});
  act(() => input.dispatchEvent(new Event('change', {bubbles: true})));
  await act(async () => container.querySelector('button[type=submit]').click());
  expect(api.uploadMap).toHaveBeenCalledWith('satellite', file, expect.any(Function));
  expect(onRefresh).toHaveBeenCalled();
  expect(container.textContent).toContain('Offline only');
  expect(container.textContent).toContain('Map imported');
});
