import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

const requests = vi.hoisted(() => ({ sendAgentMessage: vi.fn(), compareMissionLog: vi.fn() }));
vi.mock('../../dashboard/src/services/missionAgent', async importOriginal => ({
  ...await importOriginal(), ...requests,
}));
import MissionAgent from '../../dashboard/src/components/MissionAgent';

let container, root;
const onPlanSettings = vi.fn();
const props = { lang: 'en', selectedMission: 'flight-1', missionRevision: 0, onPlanSettings };
function render(overrides = {}) { root.render(<MissionAgent {...props} {...overrides} />); }
function button(label) { return [...container.querySelectorAll('button')].find(b => b.textContent === label); }
function change(node, value) {
  const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(node), 'value').set;
  setter.call(node, value);
  node.dispatchEvent(new Event('input', { bubbles: true }));
}
beforeEach(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement('div'); document.body.append(container); root = createRoot(container);
  vi.clearAllMocks();
});
afterEach(() => { act(() => root.unmount()); container.remove(); });

test('confirm requirements, compare selected log, and invalidate after a log replacement', async () => {
  await act(async () => render());
  await act(async () => button('Mission assistant').click());
  expect(container.querySelector('[role="dialog"]')).not.toBeNull();
  await act(async () => change(container.querySelector('textarea'), 'Roof inspection'));
  await act(async () => change(container.querySelector('.ma-form input[type="number"]'), '90'));
  await act(async () => button('Confirm requirements').click());
  expect(container.textContent).toContain('Requirements confirmed');
  const report = { mission_id: 'flight-1', overall: 'unknown', sample_count: 1, checks: [
    { metric: 'max_altitude_m', status: 'unknown', reason: 'altitude_reference_unconfirmed', limit: 90,
      observed: null, unit: 'm', valid_samples: 0, total_samples: 1, violations: null, evidence: [] },
  ] };
  requests.compareMissionLog.mockResolvedValue(report);
  await act(async () => button('Compare selected log').click());
  expect(requests.compareMissionLog.mock.calls[0][0]).toEqual({
    mission_id: 'flight-1', requirements: {objective: 'Roof inspection', max_altitude_m: 90}, altitude_reference_confirmed: false,
  });
  expect(container.textContent).toContain('Height reference not confirmed');
  await act(async () => render({ missionRevision: 1 }));
  expect(container.querySelector('.ma-report')).toBeNull();
});

test('guidance switches sections and applies explicit planning settings without executing a flight', async () => {
  await act(async () => render());
  await act(async () => button('Mission assistant').click());
  await act(async () => button('Plan route').click());
  await act(async () => button('Apply to map planner').click());
  expect(onPlanSettings).toHaveBeenCalledWith({altitude_m: 100, overlap_h: .7, overlap_v: .7});
  await act(async () => button('Restore planner defaults').click());
  expect(onPlanSettings).toHaveBeenLastCalledWith(null);
});
