const inrFmt = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });

/** ₹1,29,49,290 */
export function inr(v: string | number): string {
  return inrFmt.format(Number(v));
}

/** ₹1.29 Cr, ₹85.4 L, ₹40K — for chart axes and tight spaces. */
export function inrCompact(v: string | number): string {
  const n = Number(v);
  const a = Math.abs(n);
  const sign = n < 0 ? "-" : "";
  if (a >= 1e7) return `${sign}₹${trim(a / 1e7, 2)} Cr`;
  if (a >= 1e5) return `${sign}₹${trim(a / 1e5, 1)} L`;
  if (a >= 1e3) return `${sign}₹${trim(a / 1e3, 0)}K`;
  return `${sign}₹${a}`;
}

function trim(n: number, digits: number): string {
  return n.toFixed(digits).replace(/\.0+$|(\.\d*?)0+$/, "$1");
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const MONTHS_LONG = ["January", "February", "March", "April", "May", "June", "July", "August",
  "September", "October", "November", "December"];

/** "2026-11" -> "Nov 2026" (or "November 2026" with long=true) */
export function monthLabel(m: string, long = false): string {
  const [y, mo] = m.split("-").map(Number);
  return `${(long ? MONTHS_LONG : MONTHS)[mo - 1]} ${y}`;
}

/** "2026-11-17" -> "17 Nov" */
export function dayLabel(d: string): string {
  const [, mo, day] = d.split("-").map(Number);
  return `${day} ${MONTHS[mo - 1]}`;
}

export function pct(v: string | number | null, digits = 0): string {
  return v === null ? "—" : `${Number(v).toFixed(digits)}%`;
}

export function greeting(now = new Date()): string {
  const h = now.getHours();
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}
