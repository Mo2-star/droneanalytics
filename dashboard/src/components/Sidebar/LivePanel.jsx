import { useEffect, useState, useSyncExternalStore } from 'react';
import { cruiseSpeedMs, liveStore, missionSignature } from '../../services/liveStore';

const num = (value, digits = 1) => (Number.isFinite(value) ? value.toFixed(digits) : '–');

const NOTICES = { uploaded: 'liveSent', started: 'liveStarted', returning: 'liveReturning' };

function Progress({ progress, t }) {
  const { phase, waypoint, waypoints, mode } = progress;
  const done = phase === 'complete' || phase === 'ended';
  const text = {
    takeoff: t('liveTakeoff'),
    survey: `${t('liveSurvey')} ${waypoint} / ${waypoints}`,
    returning: t('liveReturningHome'),
    interrupted: `${t('liveInterrupted')} ${mode ?? ''}`.trim(),
    complete: t('liveComplete'),
    ended: t('liveEnded'),
  }[phase];
  if (!text) return null;
  return (
    <div className={`live-progress-box${done ? ' live-done' : ''}${phase === 'interrupted' ? ' live-warn' : ''}`} role="status">
      <span>{text}</span>
      {(phase === 'survey' || phase === 'returning' || phase === 'complete') && (
        <progress className="live-progress" value={waypoint} max={waypoints} aria-label={t('liveSurvey')} />
      )}
    </div>
  );
}

export default function LivePanel({ t, mission = null, drone = null }) {
  const live = useSyncExternalStore(liveStore.subscribe, liveStore.getState);
  const [address, setAddress] = useState('');
  const [formError, setFormError] = useState('');
  const [confirming, setConfirming] = useState(false);

  useEffect(() => { liveStore.syncStatus(); }, []);

  const active = live.phase !== 'idle';
  const status = live.problem === 'stream' ? 'liveStreamLost'
    : live.phase === 'live' ? 'liveOn'
      : live.phase === 'connecting' ? 'liveConnecting'
        : 'liveIdle';

  function submit(event) {
    event.preventDefault();
    if (active) {
      setConfirming(false);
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

  // ── Mission to the drone ────────────────────────────────────────────────
  const planned = mission?.waypoints ?? [];
  const plannedAlt = planned[0]?.alt;
  const plannedSpeed = cruiseSpeedMs(drone);
  const uploaded = live.uploaded;
  const stale = Boolean(uploaded) && uploaded.signature !== missionSignature(mission);
  const armed = data?.armed === true;
  const isLive = live.phase === 'live' && !live.problem;

  function startConfirmed() {
    setConfirming(false);
    liveStore.startMission();
  }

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
            <div>
              <dt>{t('liveMode')}</dt>
              <dd>{data.mode ?? '–'}{data.armed ? ` · ${t('liveArmed')}` : ''}</dd>
            </div>
            <div><dt>{t('liveRows')}</dt><dd>{live.rows}</dd></div>
            <div className="live-grid-wide"><dt>GPS</dt><dd dir="ltr">{num(data.lat, 5)}, {num(data.lon, 5)}</dd></div>
          </dl>
          {!live.footprint && <p className="live-hint">{t('liveGround')}</p>}
        </>
      )}

      {isLive && (
        <div className="live-mission" aria-label={t('liveMissionTitle')}>
          <h4>{t('liveMissionTitle')}</h4>
          {planned.length === 0 ? (
            <p className="live-hint">{t('liveNoMission')}</p>
          ) : (
            <p className="live-hint">
              {planned.length} {t('liveWaypoints')} · {plannedAlt} m · {plannedSpeed ? `${plannedSpeed} m/s` : t('liveDefaultSpeed')}
            </p>
          )}

          <button
            type="button"
            className="upload-btn"
            disabled={planned.length === 0 || live.commandBusy || armed}
            onClick={() => { setConfirming(false); liveStore.uploadMission(mission, drone); }}
          >
            {t('liveSend')}
          </button>

          {uploaded && !stale && (
            <button
              type="button"
              className="upload-btn live-start"
              disabled={live.commandBusy || confirming}
              onClick={() => setConfirming(true)}
            >
              {t('liveStart')}
            </button>
          )}
          {stale && <p className="live-error" role="alert">{t('liveStale')}</p>}

          {confirming && uploaded && !stale && (
            <div className="live-confirm" role="alertdialog" aria-label={t('liveConfirmTitle')}>
              <strong>{t('liveConfirmTitle')}</strong>
              <ul>
                <li dir="ltr">{live.address}</li>
                <li>{uploaded.waypoints} {t('liveWaypoints')} · {uploaded.altitude_m} m</li>
                <li>{uploaded.speed_m_s ? `${uploaded.speed_m_s} m/s` : t('liveDefaultSpeed')}</li>
              </ul>
              <p>{t('liveConfirmText')}</p>
              <div className="live-confirm-buttons">
                <button type="button" className="live-danger" onClick={startConfirmed}>{t('liveConfirmGo')}</button>
                <button type="button" onClick={() => setConfirming(false)}>{t('liveCancel')}</button>
              </div>
            </div>
          )}

          {live.progress && <Progress progress={live.progress} t={t} />}
          {live.notice && !live.commandError && !(live.notice === 'started' && live.progress) && (
            <p className="live-notice" role="status">{t(NOTICES[live.notice])}</p>
          )}
          {live.commandError && <p className="live-error" role="alert">{live.commandError}</p>}

          <button type="button" className="live-danger live-home" onClick={() => liveStore.returnHome()}>
            {t('liveReturnHome')}
          </button>
        </div>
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
