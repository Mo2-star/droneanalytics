import { useRef, useState } from 'react';

/** The telemetry formats the app reads, the ones the user set up, and a way to add one. */
export default function TelemetryFormats({ formats, lang, onAdd, onDelete, status }) {
  const input = useRef(null);
  const [busy, setBusy] = useState(false);
  const he = lang === 'he';
  const builtin = (formats?.builtin ?? []).filter(f => f.id !== 'mapped_csv');
  const profiles = formats?.profiles ?? [];

  async function run(action) {
    if (busy) return;
    setBusy(true);
    try { await action(); } finally { setBusy(false); }
  }

  function remove(profile) {
    const question = he ? `למחוק את הפורמט "${profile.name}"?` : `Delete the format "${profile.name}"?`;
    if (window.confirm(question)) run(() => onDelete(profile.id));
  }

  return <section className="panel-section telemetry-formats">
    <h3>{he ? 'פורמטים של טלמטריה' : 'Telemetry formats'}</h3>
    <p className="telemetry-formats-note">
      {he ? 'נתמכים מובנית: ' : 'Built in: '}
      {builtin.map(f => f.label).join(' · ')}
    </p>
    {profiles.length > 0 && <ul className="telemetry-formats-list">
      {profiles.map(profile => <li key={profile.id}>
        <span title={profile.headers?.join(', ')}><bdi>{profile.name}</bdi></span>
        <button type="button" disabled={busy} aria-label={`${he ? 'מחיקה' : 'Delete'} ${profile.name}`} onClick={() => remove(profile)}>×</button>
      </li>)}
    </ul>}
    <button type="button" className="upload-btn" disabled={busy} onClick={() => input.current.click()}>
      {he ? '+ הוספת פורמט חדש' : '+ Add a new format'}
    </button>
    <input ref={input} type="file" accept=".csv,.tsv,.txt,.srt,.tlog,.bin" hidden aria-label="format sample"
      onChange={e => { const file = e.target.files[0]; e.target.value = ''; if (file) run(() => onAdd(file)); }} />
    <p className="telemetry-formats-note">
      {he ? 'בחרו קובץ לדוגמה מהרחפן. הוא לא ייטען למפה.' : 'Pick a sample file from the drone. It won’t be loaded onto the map.'}
    </p>
    {status && <p role="status">{status}</p>}
  </section>;
}
