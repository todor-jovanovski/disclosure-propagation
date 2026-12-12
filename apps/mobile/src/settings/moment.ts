/** Reads "2022-05-02 08:00" as that time on the device's clock, returning an ISO 8601 moment, or
 * null when the text is no such time. */
export function parseMoment(text: string): string | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2}))?$/.exec(text.trim());
  if (!match) return null;
  const [, year, month, day, hour = '0', minute = '0'] = match;
  const moment = new Date(+year, +month - 1, +day, +hour, +minute);
  if (moment.getMonth() !== +month - 1 || moment.getDate() !== +day) return null;
  return moment.toISOString();
}

/** An ISO 8601 moment as "2022-05-02 08:00" on the device's clock, the form `parseMoment` reads. */
export function momentText(iso: string): string {
  const moment = new Date(iso);
  const pad = (value: number) => String(value).padStart(2, '0');
  return (
    `${moment.getFullYear()}-${pad(moment.getMonth() + 1)}-${pad(moment.getDate())} ` +
    `${pad(moment.getHours())}:${pad(moment.getMinutes())}`
  );
}
