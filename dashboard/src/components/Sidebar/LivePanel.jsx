import { useEffect, useState, useSyncExternalStore } from 'react';
import { liveStore } from '../../services/liveStore';

const num = (value, digits = 1) => (Number.isFinite(value) ? value.toFixed(digits) : '–');

export default function LivePanel({ t }) {
  const live = useSyncExternalStore(liveStore.subscribe, liveStore.getState);
  const [address, setAddress] = useState('');
  const [formError, setFormError] = useState('');

  useEffect(() => { liveStore.syncStatus(); }, []);

  const active = live.phase !== 'idle';
  const status = live.problem === 'stream' ? 'liveStreamLost'
    : live.phase === 'live' ? 'liveOn'
      : live.phase === 'connecting' ? 'liveConnecting'
        : 'liveIdle';

  function submit(event) {
    event.preventDefault();
    if (active) {
      liveStore.disconnect();
      return;
    }
    if (!address.trim()) {
      setFormError(t('liveAddrRequired'));
      return;
    }
    setFormError('');
    liveStore.connect(address);
  }

  const data = live.data;
  const error = formError || live.requestError || (live.phase === 'connecting' ? live.backendError : '');

  return (
    <section className="panel-section live-panel" aria-label={t('liveTitle')}>
      <h3>{t('liveTitle')}</h3>
      <form onSubmit={submit}>
        <label className="live-label" htmlFor="live-address">{t('liveAddress')}</label>
        <input
          id="live-address"
          className="live-input"
          dir="ltr"
          value={active ? (live.address || address) : address}
          disabled={active || live.busy}
          spellCheck={false}
          autoComplete="off"
          onChange={(event) => setAddress(event.target.value)}
        />
        <button type="submit" className="upload-btn" disabled={live.busy}>
          {active ? t('liveDisconnect') : t('liveConnect')}
        </button>
      </form>

      <p className={`live-status live-${live.phase === 'live' && !live.problem ? 'on' : 'off'}`} role="status">
        <span className="live-dot" aria-hidden="true" /> {t(status)}
      </p>
      {error && <p className="live-error" role="alert">{error}</p>}

      {active && data && (
        <>
          <dl className="live-grid">
            <div><dt>{t('liveAlt')}</dt><dd>{num(data.alt_agl_m)} m</dd></div>
            <div><dt>{t('liveSpeed')}</dt><dd>{num(data.groundspeed_m_s)} m/s</dd></div>
            <div><dt>{t('liveBattery')}</dt><dd>{num(data.battery_pct, 0)} %</dd></div>
            <div><dt>{t('liveHeading')}</dt><dd>{num(data.heading_deg, 0)}°</dd></div>
            <div><dt>{t('liveRows')}</dt><dd>{live.rows}</dd></div>
            <div><dt>GPS</dt><dd dir="ltr">{num(data.lat, 5)}, {num(data.lon, 5)}</dd></div>
          </dl>
          {!live.footprint && <p className="live-hint">{t('liveGround')}</p>}
        </>
      )}

      {(active || live.trail.length > 0) && (
        <div className="live-actions">
          <label>
            <input
              type="checkbox"
              checked={live.follow}
              onChange={(event) => liveStore.setFollow(event.target.checked)}
            />{' '}
            {t('liveFollow')}
          </label>
          <button type="button" className="live-link" onClick={() => liveStore.clearTrack()}>{t('liveClear')}</button>
          {live.missionId && live.rows > 0 && (
            <a className="live-link" href={`/live/mission/${encodeURIComponent(live.missionId)}/csv`} download>
              {t('liveCsv')}
            </a>
          )}
        </div>
      )}
    </section>
  );
}
