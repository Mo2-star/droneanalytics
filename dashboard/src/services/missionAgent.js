async function request(path, body, signal) {
  const response = await fetch('/mission_agent/' + path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  });
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new Error(typeof error?.detail === 'string' ? error.detail : 'Mission assistant request failed.');
  }
  return response.json();
}

export const sendAgentMessage = (message, language, signal) => request('chat', { message, language }, signal);
export const compareMissionLog = (body, signal) => request('compare', body, signal);

export function makeRequirements(form) {
  const objective = form.objective.trim();
  if (!objective || objective.length > 500) throw new Error('objective');
  const result = { objective };
  for (const key of ['max_altitude_m', 'max_speed_m_s', 'min_battery_pct', 'min_signal_pct']) {
    const raw = String(form[key] ?? '').trim();
    if (!raw) continue;
    const value = Number(raw);
    const pct = key.endsWith('_pct');
    if (!Number.isFinite(value) || (pct ? value < 0 || value > 100 : value <= 0)) throw new Error(key);
    result[key] = value;
  }
  return result;
}
