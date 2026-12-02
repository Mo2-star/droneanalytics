/**
 * Display names for telemetry missions that stay unique in a dropdown.
 *
 * Uploaded missions keep their original Mission_ID for display, but the same
 * ID can appear more than once (two files with M_0001, or one file uploaded
 * twice). Duplicates get the source filename, and if that still collides an
 * upload counter: "M_0001 · flight.csv (2)".
 *
 * @param {Array<{mission_id: string, original_mission_id?: string, filename?: string}>} missions
 * @returns {Map<string, string>} mission_id → label
 */
export function missionLabels(missions) {
  const base = (m) => m.original_mission_id || m.mission_id;
  const withFile = (m) => (m.filename ? `${base(m)} · ${m.filename}` : base(m));

  const countBy = (keyFn) => {
    const counts = new Map();
    missions.forEach((m) => counts.set(keyFn(m), (counts.get(keyFn(m)) || 0) + 1));
    return counts;
  };

  const baseCounts = countBy(base);
  const fileCounts = countBy(withFile);
  const seen = new Map();
  const labels = new Map();

  missions.forEach((m) => {
    if (baseCounts.get(base(m)) === 1) {
      labels.set(m.mission_id, base(m));
      return;
    }
    const label = withFile(m);
    if (fileCounts.get(label) === 1) {
      labels.set(m.mission_id, label);
      return;
    }
    const n = (seen.get(label) || 0) + 1;
    seen.set(label, n);
    labels.set(m.mission_id, `${label} (${n})`);
  });

  return labels;
}
