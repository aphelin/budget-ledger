/** Column headings of a month grid; weeks start on Monday. */
export const WEEKDAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"] as const;

/** One cell of a month grid. `outside` marks the neighbouring months' days that pad the weeks. */
export type DayCell = {
  iso: string;
  day: number;
  outside: boolean;
};

/** YYYY-MM-DD of a date's UTC calendar day. */
export function utcIsoDate(date: Date): string {
  return (
    date.getUTCFullYear() +
    "-" +
    String(date.getUTCMonth() + 1).padStart(2, "0") +
    "-" +
    String(date.getUTCDate()).padStart(2, "0")
  );
}

/** The whole weeks, Monday to Sunday, that cover a YYYY-MM month. */
export function buildCalendarDays(viewMonth: string): DayCell[] {
  const year = Number(viewMonth.slice(0, 4)) || new Date().getFullYear();
  const monthIdx = (Number(viewMonth.slice(5, 7)) || 1) - 1;
  const firstDay = new Date(Date.UTC(year, monthIdx, 1));
  const leadingOffset = (firstDay.getUTCDay() + 6) % 7;
  const daysInMonth = new Date(Date.UTC(year, monthIdx + 1, 0)).getUTCDate();
  const totalCells = Math.ceil((leadingOffset + daysInMonth) / 7) * 7;

  const cells: DayCell[] = [];
  for (let i = 0; i < totalCells; i += 1) {
    const cellDate = new Date(Date.UTC(year, monthIdx, 1 - leadingOffset + i));
    cells.push({
      iso: utcIsoDate(cellDate),
      day: cellDate.getUTCDate(),
      outside: cellDate.getUTCMonth() !== monthIdx,
    });
  }
  return cells;
}
