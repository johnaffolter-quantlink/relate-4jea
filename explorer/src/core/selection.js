// The shared selection: what is selected, hovered, filtered and the time range, read by every view.
// Plain pub/sub, no database access, so brushing and hovering never run a query.
export function createSelection() {
  let state = { ids: new Set(), hover: null, filter: {}, range: null, source: null };
  const subs = new Set();
  const emit = () => subs.forEach((fn) => fn(state));
  return {
    get: () => state,
    /** Replaces the selection; `source` names the view that did it so it can skip its own echo. */
    select(ids, source = null) {
      state = { ...state, ids: new Set(ids), source };
      emit();
    },
    toggle(id, source = null) {
      const ids = new Set(state.ids);
      ids.has(id) ? ids.delete(id) : ids.add(id);
      state = { ...state, ids, source };
      emit();
    },
    hover(id, source = null) {
      if (state.hover === id) return;
      state = { ...state, hover: id, source };
      emit();
    },
    filter(key, value, source = null) {
      const filter = { ...state.filter };
      if (value == null || value === '') delete filter[key];
      else filter[key] = value;
      state = { ...state, filter, source };
      emit();
    },
    range(r, source = null) {
      state = { ...state, range: r, source };
      emit();
    },
    subscribe(fn) {
      subs.add(fn);
      return () => subs.delete(fn);
    },
  };
}
