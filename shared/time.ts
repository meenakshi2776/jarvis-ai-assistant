export function sameDay(a: Date, b: Date) {
  return a.toDateString() === b.toDateString()
}

export function clock(iso: string | Date) {
  return new Date(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })
}

/** "Today, 5:30 PM", "Tomorrow, 9:00 AM", "Fri 3 Jan, 9:00 AM" */
export function when(iso: string, now = new Date()) {
  const date = new Date(iso)
  const day = (offset: number) => {
    const d = new Date(now)
    d.setDate(d.getDate() + offset)
    return d
  }
  if (sameDay(date, now)) return `Today, ${clock(date)}`
  if (sameDay(date, day(1))) return `Tomorrow, ${clock(date)}`
  if (sameDay(date, day(-1))) return `Yesterday, ${clock(date)}`
  const year = date.getFullYear() === now.getFullYear() ? {} : { year: "numeric" as const }
  return `${date.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short", ...year })}, ${clock(date)}`
}

export function greeting(now = new Date()) {
  const h = now.getHours()
  return h < 5 ? "Still up" : h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening"
}

/** Value for <input type="datetime-local"> in the device's timezone. */
export function toLocalInput(date: Date) {
  const pad = (n: number) => String(n).padStart(2, "0")
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

/** Fraction of the day that has passed, 0 to 1. Used to place marks on the day dial. */
export function dayFraction(date: Date) {
  return (date.getHours() * 60 + date.getMinutes()) / 1440
}
