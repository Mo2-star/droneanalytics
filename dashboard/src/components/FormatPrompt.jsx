/**
 * The question asked before a format is created or redefined, or the reason it cannot be.
 * `prompt` comes from App's format flow; onConfirm is absent when there is nothing to do.
 */
export default function FormatPrompt({ prompt, lang, onConfirm, onCancel }) {
  const he = lang === 'he';
  const file = <bdi><strong>{prompt.filename}</strong></bdi>;
  const name = <bdi><strong>{prompt.profile?.name || prompt.format?.label}</strong></bdi>;

  const text = {
    unknown: {
      title: he ? 'פורמט לא מוכר' : 'Unknown format',
      body: he
        ? <>הקובץ {file} בפורמט שהמערכת לא מכירה. ליצור עבורו פורמט חדש?</>
        : <>{file} is in a format the app doesn’t know. Create a new format for it?</>,
      confirm: he ? 'יצירת פורמט' : 'Create format',
    },
    saved: {
      title: he ? 'הפורמט כבר קיים' : 'Format already exists',
      body: he
        ? <>העמודות של {file} כבר מוגדרות בפורמט {name}. להגדיר אותו מחדש?</>
        : <>The columns of {file} are already set up as the format {name}. Set it up again?</>,
      confirm: he ? 'הגדרה מחדש' : 'Set up again',
    },
    builtin: {
      title: he ? 'הפורמט כבר קיים' : 'Format already exists',
      body: he
        ? <>{file} בפורמט {name}, שהמערכת קוראת בעצמה. אין צורך להוסיף אותו: אפשר להעלות את הקובץ כמו שהוא.</>
        : <>{file} is a {name} file, which the app reads by itself. There is nothing to add: upload the file as it is.</>,
    },
    unsupported: {
      title: he ? 'אי אפשר ליצור פורמט מהקובץ' : 'Can’t create a format from this file',
      body: he
        ? <>{file} אינו טבלה (CSV או TSV) עם שורת כותרות, ולכן אי אפשר להגדיר את העמודות שלו.</>
        : <>{file} isn’t a table (CSV or TSV) with a header row, so its columns can’t be set up.</>,
    },
  }[prompt.reason];

  return <div className="image-preview-modal" role="dialog" aria-modal="true" aria-labelledby="format-prompt-title">
    <div className="image-preview-modal-card format-prompt-card" dir={he ? 'rtl' : 'ltr'}>
      <h3 id="format-prompt-title">{text.title}</h3>
      <p className="column-mapping-hint">{text.body}</p>
      <div className="format-prompt-actions">
        {onConfirm && <button type="button" className="upload-btn" onClick={onConfirm}>{text.confirm}</button>}
        <button type="button" className="image-preview-modal-close" onClick={onCancel}>
          {onConfirm ? (he ? 'ביטול' : 'Cancel') : (he ? 'סגירה' : 'Close')}
        </button>
      </div>
    </div>
  </div>;
}
