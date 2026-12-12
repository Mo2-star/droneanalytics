import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import CameraInfo from '../../dashboard/src/components/Sidebar/CameraInfo.jsx';

let root, container;
beforeEach(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement('div'); document.body.append(container);
  root = createRoot(container);
});
afterEach(() => { act(() => root.unmount()); container.remove(); });

const unknown = { name: 'ACME X1', make: 'ACME', model: 'X1', known: false, source: 'default', fov_h: 65.8, fov_v: 46.4, focal_length_mm: 4, other_cameras: 0 };

function change(selector, value) {
  const el = container.querySelector(selector);
  const proto = el.tagName === 'SELECT' ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, value);
  el.dispatchEvent(new Event(el.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true }));
}

test('a known camera shows its field of view and where it came from', async () => {
  await act(async () => root.render(<CameraInfo lang="en" camera={{ ...unknown, name: 'Sony WX220', known: true, source: 'model', fov_h: 69.46, fov_v: 54.94 }} />));
  expect(container.textContent).toContain('Sony WX220');
  expect(container.textContent).toContain('69.5° × 54.9°');
  expect(container.textContent).toContain('camera table');
  expect(container.querySelector('.camera-info-warn')).toBeNull();
});

test('an unknown camera warns and saves a sensor preset', async () => {
  const onAddCamera = vi.fn().mockResolvedValue({});
  await act(async () => root.render(<CameraInfo lang="en" camera={unknown} onAddCamera={onAddCamera} />));
  expect(container.querySelector('.camera-info-warn')).not.toBeNull();
  await act(async () => container.querySelector('.camera-info-link').click());
  const submit = container.querySelector('button[type="submit"]');
  expect(submit.disabled).toBe(true);
  expect(container.querySelector('[aria-label="focal length"]')).toBeNull();   // the photos have it
  await act(async () => change('[aria-label="sensor format"]', '1'));
  expect(submit.disabled).toBe(false);
  await act(async () => submit.click());
  expect(onAddCamera).toHaveBeenCalledWith({
    make: 'ACME', model: 'X1', name: 'ACME X1',
    sensor_width_mm: 13.2, sensor_height_mm: 8.8, focal_length_mm: null,
  });
  expect(container.querySelector('.camera-form')).toBeNull();
});

test('photos without a focal length also ask for it', async () => {
  const onAddCamera = vi.fn().mockRejectedValue(new Error('Sensor width must be between 1 and 60 mm.'));
  await act(async () => root.render(<CameraInfo lang="he" camera={{ ...unknown, focal_length_mm: null }} onAddCamera={onAddCamera} />));
  await act(async () => container.querySelector('.camera-info-link').click());
  await act(async () => change('[aria-label="sensor width"]', '6.17'));
  expect(container.querySelector('button[type="submit"]').disabled).toBe(true);
  await act(async () => change('[aria-label="focal length"]', '4.5'));
  await act(async () => container.querySelector('button[type="submit"]').click());
  expect(onAddCamera.mock.calls[0][0].focal_length_mm).toBe(4.5);
  expect(container.querySelector('[role="alert"]').textContent).toContain('between 1 and 60');
});
