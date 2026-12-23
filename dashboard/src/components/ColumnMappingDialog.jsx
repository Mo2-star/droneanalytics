import { useState } from 'react';

const FIELD_LABELS = {
  latitude:     { en: 'Latitude', he: 'קו רוחב' },
  longitude:    { en: 'Longitude', he: 'קו אורך' },
  altitude:     { en: 'Altitude (above take-off)', he: 'גובה (מעל נקודת ההמראה)' },
  mission_id:   { en: 'Mission / flight ID', he: 'מזהה משימה / טיסה' },
  timestamp:    { en: 'Time', he: 'זמן' },
  heading:      { en: 'Heading', he: 'כיוון טיסה' },
  gimbal_yaw:   { en: 'Gimbal yaw', he: 'סבסוב גימבל' },
  gimbal_pitch: { en: 'Gimbal pitch (−90 = down)', he: 'הטיית גימבל (מינוס 90 = מטה)' },
  drone_id:     { en: 'Drone ID', he: 'מזהה רחפן' },
  battery_pct:  { en: 'Battery %', he: 'סוללה %' },
};

function defaultName(filename) {
  return (filename || '').replace(/\.[^.]+$/, '').replace(/[_-]+/g, ' ').trim();
}

/**
 * Asks which column of an unknown CSV flight log holds which value.
 * `request` is the server's needs_mapping payload; onSave receives the profile to store.
 * mode: "upload" (save, then load the file), "define" (a new format from a sample file)
 * or "redefine" (change a saved format; `initialName` is its current name).
 */
export default function ColumnMappingDialog({ request, lang, onSave, onCancel, mode = 'upload', initialName }) {
  const he = lang === 'he';
  const [mapping, setMapping] = useState(() => ({ ...(request.suggestion?.mapping ?? {}) }));
  const [unit, setUnit] = useState(request.suggestion?.altitude_unit ?? 'm');
  const [name, setName] = useState(() => initialName || defaultName(request.filename));
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  const fields = request.fields ?? [];
  const missing = fields.filter(f => f.required && !mapping[f.id]);
  const previewFields = fields.filter(f => mapping[f.id]);
  const columnIndex = column => request.headers.indexOf(column);

  async function save(event) {
    event.preventDefault();
    if (missing.length || saving) return;
    setSaving(true);
    setError('');
    try {
      const chosen = Object.fromEntries(Object.entries(mapping).filter(([, column]) => column));
      await onSave({ name, headers: request.headers, mapping: chosen, altitude_unit: unit });
    } catch (err) {
      setError(err.message);
      setSaving(false);
    }
  }

  return <div className="image-preview-modal" role="dialog" aria-modal="true" aria-labelledby="column-mapping-title">
    <form className="image-preview-modal-card column-mapping-card" onSubmit={save}>
      <div className="image-preview-modal-head">
        <h3 id="column-mapping-title">{mode === 'redefine'
          ? (he ? 'הגדרת הפורמט מחדש' : 'Set up the format again')
          : (he ? 'פורמט חדש – מיפוי עמודות' : 'New format – map the columns')}</h3>
        <button type="button" className="image-preview-modal-close" onClick={onCancel}>{he ? 'ביטול' : 'Cancel'}</button>
      </div>
      <p className="column-mapping-hint">
        {he
          ? <>בחרו איזו עמודה בקובץ <bdi><strong>{request.filename}</strong></bdi> מכילה כל ערך. המיפוי יישמר, וקבצים עם אותן עמודות ייקלטו מעכשיו אוטומטית.</>
          : <>Choose which column of <bdi><strong>{request.filename}</strong></bdi> holds each value. The mapping is saved, so files with the same columns load automatically from now on.</>}
      </p>
      <div className="column-mapping-body">
        <label className="column-mapping-row">
          <span>{he ? 'שם הפורמט' : 'Format name'}</span>
          <input value={name} maxLength={120} onChange={e => setName(e.target.value)} placeholder={he ? 'לדוגמה: AirData' : 'e.g. AirData'} />
        </label>
        {fields.map(field => <label className="column-mapping-row" key={field.id}>
          <span>{FIELD_LABELS[field.id]?.[he ? 'he' : 'en'] ?? field.id}{field.required && ' *'}</span>
          <select aria-label={field.id} value={mapping[field.id] ?? ''} onChange={e => setMapping(m => ({ ...m, [field.id]: e.target.value }))}>
            <option value="">{he ? '— ללא —' : '— none —'}</option>
            {request.headers.map((header, i) => <option key={`${header}-${i}`} value={header}>{header}</option>)}
          </select>
          {field.id === 'altitude' && <select aria-label="altitude unit" value={unit} onChange={e => setUnit(e.target.value)}>
            <option value="m">{he ? 'מטרים' : 'metres'}</option>
            <option value="ft">{he ? 'רגל' : 'feet'}</option>
          </select>}
        </label>)}
        {previewFields.length > 0 && request.sample_rows?.length > 0 && <div className="column-mapping-preview">
          <strong>{he ? 'תצוגה מקדימה' : 'Preview'}</strong>
          <table>
            <thead><tr>{previewFields.map(f => <th key={f.id}>{FIELD_LABELS[f.id]?.[he ? 'he' : 'en'] ?? f.id}</th>)}</tr></thead>
            <tbody>{request.sample_rows.map((row, r) => <tr key={r}>
              {previewFields.map(f => <td key={f.id}>{row[columnIndex(mapping[f.id])] ?? ''}</td>)}
            </tr>)}</tbody>
          </table>
        </div>}
      </div>
      {error && <p role="alert" className="column-mapping-error">{error}</p>}
      <button type="submit" className="upload-btn" disabled={missing.length > 0 || saving}>
        {missing.length
          ? (he ? 'חסרות עמודות חובה (*)' : 'Required columns missing (*)')
          : mode === 'upload'
            ? (he ? 'שמירה וטעינה' : 'Save and load')
            : (he ? 'שמירת הפורמט' : 'Save format')}
      </button>
    </form>
  </div>;
}
