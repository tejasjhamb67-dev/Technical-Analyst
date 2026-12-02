type Fn = (t: number) => void
const subs = new Map<string, Map<string, Fn>>()

/** Crosshair sync between charts in the multi-chart grid (same group id). */
export const crosshairBus = {
  on(group: string, key: string, fn: Fn) {
    if (!subs.has(group)) subs.set(group, new Map())
    subs.get(group)!.set(key + Math.random(), fn)
    const k = [...subs.get(group)!.keys()].pop()!
    return () => { subs.get(group)?.delete(k) }
  },
  emit(group: string, _from: string, t: number) {
    subs.get(group)?.forEach((fn) => fn(t))
  },
}
