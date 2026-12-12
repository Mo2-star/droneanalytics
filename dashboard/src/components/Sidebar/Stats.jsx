/**
 * Stats sub-component — 4 stat cards + coverage bar
 *
 * Props:
 *  fpData – footprints API response (or null)
 *  hmData – heatmap API response (or null)
 *  t      – translator function
 */
// Average of a percentage field; logs from other drones may not record it ('—').
function avgPct(fps, key) {
  const values = (fps ?? []).map(fp => parseFloat(fp[key])).filter(Number.isFinite);
  return values.length ? (values.reduce((a, b) => a + b, 0) / values.length).toFixed(1) + '%' : '—';
}

export default function Stats({ fpData, hmData, t }) {
  const fps = fpData?.footprints;

  const waypoints = fps ? fps.length : '—';
  const avgAlt    = fps ? (fps.reduce((a, b) => a + b.altitude_m, 0) / fps.length).toFixed(0) : '—';
  const avgBat    = avgPct(fps, 'battery_pct');
  const avgSig    = avgPct(fps, 'signal_pct');
  const coveragePct = hmData ? hmData.coverage_pct : null;
  const maxOverlap  = hmData ? hmData.max_overlap : '—';

  return (
    <>
      <div className="stats-grid">
        <div className="stat-card blue">
          <div className="stat-val">{waypoints}</div>
          <div className="stat-label">{t('statWp')}</div>
        </div>
        <div className="stat-card cyan">
          <div className="stat-val">{avgAlt}</div>
          <div className="stat-label">{t('statAlt')}</div>
        </div>
        <div className="stat-card green">
          <div className="stat-val">{avgBat}</div>
          <div className="stat-label">{t('statBat')}</div>
        </div>
        <div className="stat-card yellow">
          <div className="stat-val">{avgSig}</div>
          <div className="stat-label">{t('statSig')}</div>
        </div>
      </div>

      {/* Coverage bar */}
      <div className="coverage-bar-wrap" style={{ marginTop: 14 }}>
        <div className="coverage-label">
          <span style={{ color: 'var(--muted)', fontSize: 12 }}>{t('lblCoverage')}</span>
          <span style={{ fontWeight: 600, fontSize: 12 }}>
            {coveragePct !== null ? `${coveragePct}%` : '—'}
          </span>
        </div>
        <div className="bar-track">
          <div
            className="bar-fill"
            style={{ width: coveragePct !== null ? `${Math.min(coveragePct, 100)}%` : '0%' }}
          />
        </div>
      </div>
      <div style={{ fontSize: 11, color: 'var(--muted)', marginTop: 6 }}>
        {t('lblMaxOverlap')} <span style={{ color: 'var(--accent2)', fontWeight: 600 }}>{maxOverlap}</span>x
      </div>
    </>
  );
}
