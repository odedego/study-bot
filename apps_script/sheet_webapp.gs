// מחזיר לבוט הלימודים את שורות הגיליון "מיילים מהאוניברסיטה לבוט" כ-JSON. קריאה בלבד: לא משנה כלום בגיליון.
// התקנה: בגיליון, תוספים (Extensions) > Apps Script, להדביק את הקוד הזה במקום מה שיש, לשמור,
// ואז Deploy > New deployment > Web app, Execute as: Me, Who has access: Anyone. את כתובת ה-Web app שמים בסוד MAIL_SHEET_URL ב-GitHub.
function doGet() {
  var sheet = SpreadsheetApp.getActiveSpreadsheet().getSheets()[0];
  var last = sheet.getLastRow();
  var rows = last < 2 ? [] : sheet.getRange(2, 1, last - 1, 6).getDisplayValues();
  return ContentService.createTextOutput(JSON.stringify({ rows: rows }))
    .setMimeType(ContentService.MimeType.JSON);
}
