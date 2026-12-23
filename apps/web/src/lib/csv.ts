/**
 * A table as a CSV file that opens as it should in Excel, which is where most
 * of these end up: a byte order mark, or é arrives as Ã©, and CRLF, which is
 * what the format asks for.
 */
type Cell = string | number;

function cell(value: Cell): string {
  // Some of these names were typed by strangers, and a spreadsheet runs a cell
  // that starts like a formula. The apostrophe is how it is told not to.
  const s = typeof value === "string" ? value.replace(/^(?=[=+\-@\t\r])/, "'") : String(value);
  return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

export const csv = (columns: string[], rows: Cell[][]): string =>
  "\uFEFF" + [columns, ...rows].map((row) => row.map(cell).join(",") + "\r\n").join("");
