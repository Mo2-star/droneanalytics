import { useEffect, useState } from 'react';
import { MAP_STYLES, removeMap, uploadMap } from '../services/maps';

const names = {
  en: { light: 'Street', dark: 'Dark', satellite: 'Satellite', terrain: 'Terrain' },
  he: { light: 'רחובות', dark: 'כהה', satellite: 'לוויין', terrain: 'פני שטח' },
};
const files = { light: 'street.mbtiles', dark: 'dark.mbtiles', satellite: 'satellite.mbtiles', terrain: 'terrain.mbtiles' };

function sizeLabel(bytes) {
  return bytes >= 1024**3 ? `${(bytes / 1024**3).toFixed(2)} GB` : `${(bytes / 1024**2).toFixed(2)} MB`;
}

export default function OfflineMapManager({ lang, catalog, error, onRefresh, onClose, onShowMap }) {
  const he = lang === 'he';
  const s = (en, heb) => he ? heb : en;
  const [style, setStyle] = useState('satellite');
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState('');
  const [progress, setProgress] = useState(0);
  const [message, setMessage] = useState('');
  const [failure, setFailure] = useState('');
  const [confirmDelete, setConfirmDelete] = useState(null);
  const rows = catalog?.layers || [];
  const selected = rows.find(row => row.style === style);

  useEffect(() => {
    function handleEscape(event) { if (event.key === 'Escape' && !busy) onClose(); }
    window.addEventListener('keydown', handleEscape);
    return () => window.removeEventListener('keydown', handleEscape);
  }, [busy, onClose]);

  async function handleImport(event) {
    event.preventDefault();
    if (!file || busy) return;
    if (!file.name.toLowerCase().endsWith('.mbtiles')) {
      setFailure(s('Select a raster .mbtiles file.', 'יש לבחור קובץ raster .mbtiles.')); return;
    }
    if (catalog?.max_upload_bytes && file.size > catalog.max_upload_bytes) {
      setFailure(s('Map exceeds the maximum file size.', 'הקובץ חורג מהגודל המרבי.')); return;
    }
    setBusy('upload'); setProgress(0); setFailure(''); setMessage('');
    try {
      await uploadMap(style, file, setProgress);
      setFile(null);
      event.target.reset();
      await onRefresh();
      setMessage(s('Map imported. Select Show on map to view its coverage.', 'המפה יובאה. לחצו הצג במפה כדי לראות את אזור הכיסוי.'));
    } catch (err) { setFailure(err.message); }
    finally { setBusy(''); }
  }

  async function handleDelete(layer) {
    setBusy('delete'); setFailure(''); setMessage('');
    try { await removeMap(layer); await onRefresh(); setMessage(s('Map removed.', 'המפה הוסרה.')); }
    catch (err) { setFailure(err.message); }
    finally { setBusy(''); setConfirmDelete(null); }
  }

  return (
    <div className="offline-map-backdrop" onClick={event => { if (event.target === event.currentTarget && !busy) onClose(); }}>
      <section className="offline-map-dialog" role="dialog" aria-modal="true" aria-labelledby="offline-map-title">
        <div className="offline-map-heading">
          <div>
            <h2 id="offline-map-title">{s('Offline Map Manager', 'ניהול מפות אופליין')}</h2>
            <p>{s('Import local raster maps and keep flight overlays available without internet.', 'ייבוא מפות מקומיות והצגת שכבות הטיסה ללא אינטרנט.')}</p>
          </div>
          <button type="button" className="theme-toggle" onClick={onClose} disabled={!!busy} autoFocus>{s('Close', 'סגור')}</button>
        </div>
        <div className="offline-map-mode">
          <span>{s('Offline only – local files', 'אופליין בלבד – קבצים מקומיים')}</span>
          <button type="button" className="theme-toggle" disabled={!!busy} onClick={onRefresh}>{s('Refresh', 'רענון')}</button>
        </div>
        {error && <p role="alert" className="offline-map-error">{error}</p>}
        {!catalog && !error && <p role="status">{s('Loading local map catalog…', 'טוען מפות מקומיות…')}</p>}
        <div className="offline-map-grid">
          {MAP_STYLES.map(layer => {
            const item = rows.find(row => row.style === layer);
            return (
              <article key={layer} className="offline-map-item">
                <div className="offline-map-item-heading">
                  <strong>{names[lang]?.[layer] || names.en[layer]}</strong>
                  <span className={item?.available ? 'map-ready' : 'map-missing'}>{item?.available ? s('Installed', 'מותקן') : item?.error ? s('Invalid', 'לא תקין') : catalog ? s('Missing', 'חסר') : s('Unknown', 'לא ידוע')}</span>
                </div>
                <small dir="ltr">{files[layer]}</small>
                {item?.available && <>
                  <span>{item.name}</span>
                  <small>{sizeLabel(item.size_bytes)} · {s('Zoom', 'זום')} {item.min_zoom}–{item.max_zoom} · {item.tile_count.toLocaleString()} {s('tiles', 'אריחים')}</small>
                  <small dir="ltr">{item.bounds.map(n => n.toFixed(3)).join(', ')}</small>
                  {item.attribution && <small>{item.attribution}</small>}
                  {item.license && <small>{item.license}</small>}
                </>}
                {item?.error && <small className="offline-map-error">{item.error}</small>}
                <div className="offline-map-actions">
                  <button type="button" className="theme-toggle" disabled={!item?.available || !!busy} onClick={() => { onShowMap(item); onClose(); }}>{s('Show on map', 'הצג במפה')}</button>
                  {item && (item.available || item.error) && <button type="button" className="theme-toggle" disabled={!!busy} onClick={() => setConfirmDelete(layer)}>{s('Remove', 'הסר')}</button>}
                </div>
                {confirmDelete === layer && <div className="offline-map-actions">
                  <small>{s('Delete this local file?', 'למחוק את הקובץ המקומי?')}</small>
                  <button type="button" disabled={!!busy} onClick={() => handleDelete(layer)}>{s('Delete', 'מחק')}</button>
                  <button type="button" disabled={!!busy} onClick={() => setConfirmDelete(null)}>{s('Cancel', 'ביטול')}</button>
                </div>}
              </article>
            );
          })}
        </div>
        <form className="offline-map-import" onSubmit={handleImport}>
          <h3>{s('Import map package', 'ייבוא חבילת מפה')}</h3>
          <label htmlFor="map-import-style">{s('Layer', 'שכבה')}</label>
          <select id="map-import-style" value={style} onChange={e => setStyle(e.target.value)} disabled={!!busy}>
            {MAP_STYLES.map(layer => <option key={layer} value={layer}>{names[lang]?.[layer] || names.en[layer]}</option>)}
          </select>
          <label htmlFor="map-import-file">{s('Raster MBTiles file', 'קובץ MBTiles מסוג Raster')}</label>
          <input id="map-import-file" type="file" accept=".mbtiles" onChange={e => setFile(e.target.files?.[0] || null)} disabled={!!busy} />
          <button type="submit" className="upload-btn" disabled={!file || !!busy}>{selected?.available ? s('Replace map', 'החלף מפה') : s('Import map', 'ייבוא מפה')}</button>
          {busy === 'upload' && <div role="status"><progress max="100" value={progress} /> {progress === 100 ? s('Validating map…', 'בודק תקינות…') : `${progress}%`}</div>}
          {message && <p role="status" className="map-ready">{message}</p>}
          {failure && <p role="alert" className="offline-map-error">{failure}</p>}
        </form>
        <details className="offline-map-help">
          <summary>{s('How to obtain compatible maps', 'איך להשיג מפות מתאימות')}</summary>
          <p>{s('On an internet-connected computer, download imagery or elevation data from a provider allowing offline storage. Convert GeoTIFF to raster MBTiles with tools/prepare_offline_map.py or QGIS. Copy the package to the offline computer, or import it above. Do not scrape Google Maps or public tile servers.', 'במחשב המחובר לאינטרנט הורידו תצלום או נתוני גובה ממקור המאפשר שמירה מקומית. המירו GeoTIFF ל־Raster MBTiles בעזרת tools/prepare_offline_map.py או QGIS. העבירו למחשב המנותק וייבאו כאן. אין לגרד אריחים מ־Google Maps או משרתי מפות ציבוריים.')}</p>
          <ul>
            <li><a href="https://browser.dataspace.copernicus.eu/" target="_blank" rel="noreferrer">Copernicus Browser</a> — {s('satellite imagery', 'תצלומי לוויין')}</li>
            <li><a href="https://dataspace.copernicus.eu/" target="_blank" rel="noreferrer">Copernicus Data Space</a> — {s('DEM / elevation products', 'מודלי גובה DEM')}</li>
            <li><a href="https://download.geofabrik.de/" target="_blank" rel="noreferrer">Geofabrik</a> — {s('OpenStreetMap data (render to raster first)', 'נתוני OpenStreetMap (נדרש רינדור Raster)')}</li>
          </ul>
          <small>{s('Local folder:', 'תיקייה מקומית:')} <span dir="ltr">{catalog?.directory || 'maps/'}</span></small>
        </details>
      </section>
    </div>
  );
}
