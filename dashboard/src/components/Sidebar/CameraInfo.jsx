import { useState } from 'react';

// Nominal sensor sizes (mm, long side first) of the common formats.
const SENSOR_PRESETS = [
  { id: '1/2.3', label: '1/2.3"', w: 6.17, h: 4.55 },
  { id: '1/2', label: '1/2"', w: 6.4, h: 4.8 },
  { id: '1/1.3', label: '1/1.3"', w: 9.6, h: 7.2 },
  { id: '1', label: '1"', w: 13.2, h: 8.8 },
  { id: '4/3', label: '4/3 (Micro Four Thirds)', w: 17.3, h: 13.0 },
  { id: 'apsc', label: 'APS-C', w: 23.5, h: 15.6 },
  { id: 'ff', label: 'Full frame', w: 36.0, h: 24.0 },
];

const SOURCE_LABELS = {
  model:       { en: 'camera table', he: 'מטבלת המצלמות' },
  focal_35mm:  { en: '35 mm-equivalent focal length', he: 'ממוקד שקול 35 מ״מ' },
  focal_plane: { en: 'sensor size recorded in the photo', he: 'מגודל החיישן שבתמונה' },
};

const fmt = (deg) => `${Number(deg).toFixed(1)}°`;

/**
 * Which camera an image mission was shot with and where its field of view
 * came from; lets the user add a camera the table doesn't know.
 */
export default function CameraInfo({ camera, lang, onAddCamera }) {
  const he = lang === 'he';
  const [open, setOpen] = useState(false);
  const [preset, setPreset] = useState('');
  const [width, setWidth] = useState('');
  const [height, setHeight] = useState('');
  const [focal, setFocal] = useState('');
  const [name, setName] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  if (!camera) return null;
  const guessed = camera.source === 'default';
  const needsFocal = !camera.focal_length_mm;
  const canAdd = Boolean(camera.model);

  function start() {
    setName(camera.name || camera.model);
    setPreset(''); setWidth(''); setHeight(''); setFocal(''); setError('');
    setOpen(true);
  }

  function choosePreset(id) {
    setPreset(id);
    const p = SENSOR_PRESETS.find(item => item.id === id);
    if (p) { setWidth(String(p.w)); setHeight(String(p.h)); }
  }

  const valid = Number(width) > 0 && (!needsFocal || Number(focal) > 0);

  async function save(event) {
    event.preventDefault();
    if (!valid || saving) return;
    setSaving(true);
    setError('');
    try {
      await onAddCamera({
        make: camera.make,
        model: camera.model,
        name: name.trim(),
        sensor_width_mm: Number(width),
        sensor_height_mm: Number(height) > 0 ? Number(height) : null,
        focal_length_mm: needsFocal ? Number(focal) : null,
      });
      setOpen(false);
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  return <div className={`camera-info${guessed ? ' camera-info-warn' : ''}`}>
    <div className="camera-info-line">
      <span>{he ? 'מצלמה' : 'Camera'}: <strong>{camera.name || (he ? 'לא ידועה' : 'unknown')}</strong></span>
      {canAdd && !open && <button type="button" className="camera-info-link" onClick={start}>
        {guessed ? (he ? 'הוספת מצלמה' : 'Add camera') : (he ? 'תיקון' : 'Correct')}
      </button>}
    </div>
    <div className="camera-info-line">
      <span>{he ? 'שדה ראייה' : 'Field of view'}: <span dir="ltr">{fmt(camera.fov_h)} × {fmt(camera.fov_v)}</span></span>
    </div>
    <div className="camera-info-note">
      {guessed
        ? (he
            ? 'המצלמה לא מוכרת ואין בתמונות מספיק נתונים, ולכן הוחל שדה ראייה משוער. הוסיפו את גודל החיישן כדי שהפסיפס והטביעות יהיו מדויקים.'
            : 'Unknown camera and the photos don’t say enough, so an estimated field of view is used. Add its sensor size for an accurate mosaic and footprints.')
        : `${he ? 'מקור' : 'Source'}: ${SOURCE_LABELS[camera.source]?.[he ? 'he' : 'en'] ?? camera.source}`}
      {camera.other_cameras > 0 && (he
        ? ` · במשימה יש תמונות גם מ-${camera.other_cameras} מצלמות נוספות.`
        : ` · This mission also has photos from ${camera.other_cameras} other camera(s).`)}
    </div>
    {open && <form className="camera-form" onSubmit={save}>
      <div className="camera-form-model">{he ? 'דגם (EXIF)' : 'Model (EXIF)'}: <span dir="ltr">{[camera.make, camera.model].filter(Boolean).join(' ')}</span></div>
      <label>
        <span>{he ? 'שם' : 'Name'}</span>
        <input value={name} maxLength={120} onChange={e => setName(e.target.value)} />
      </label>
      <label>
        <span>{he ? 'פורמט חיישן' : 'Sensor format'}</span>
        <select aria-label="sensor format" value={preset} onChange={e => choosePreset(e.target.value)}>
          <option value="">{he ? '— בחרו או הזינו ידנית —' : '— choose, or type below —'}</option>
          {SENSOR_PRESETS.map(p => <option key={p.id} value={p.id}>{p.label} ({p.w} × {p.h} mm)</option>)}
        </select>
      </label>
      <div className="camera-form-row">
        <label>
          <span>{he ? 'רוחב חיישן (מ״מ) *' : 'Sensor width (mm) *'}</span>
          <input aria-label="sensor width" type="number" min="1" max="60" step="0.01" value={width} onChange={e => { setWidth(e.target.value); setPreset(''); }} />
        </label>
        <label>
          <span>{he ? 'גובה חיישן (מ״מ)' : 'Sensor height (mm)'}</span>
          <input aria-label="sensor height" type="number" min="1" max="60" step="0.01" value={height} onChange={e => { setHeight(e.target.value); setPreset(''); }} />
        </label>
      </div>
      {needsFocal && <label>
        <span>{he ? 'אורך מוקד (מ״מ) * – לא נשמר בתמונות' : 'Focal length (mm) * – not in the photos'}</span>
        <input aria-label="focal length" type="number" min="0.5" max="1000" step="0.01" value={focal} onChange={e => setFocal(e.target.value)} />
      </label>}
      {error && <div className="projection-error" role="alert">{error}</div>}
      <div className="camera-form-actions">
        <button type="submit" className="upload-btn" disabled={!valid || saving}>{he ? 'שמירה וחישוב מחדש' : 'Save and recompute'}</button>
        <button type="button" className="camera-info-link" onClick={() => setOpen(false)}>{he ? 'ביטול' : 'Cancel'}</button>
      </div>
    </form>}
  </div>;
}
