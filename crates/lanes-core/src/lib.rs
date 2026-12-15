//! Lane statuses, filter, counts and activity bins for a review board on one clock.
//! Statuses: 0 running, 1 waiting (needs a person), 2 done, 3 failed.
//! Filters:  0 all, 1 running, 2 needs you (waiting or failed), 3 failed.

pub const RUNNING: f64 = 0.0;
pub const WAITING: f64 = 1.0;
pub const DONE: f64 = 2.0;
pub const FAILED: f64 = 3.0;

/// A lane's status is its most urgent task: failed, then waiting, then running, then done.
fn rank(s: f64) -> u8 {
    if s == FAILED { 3 } else if s == WAITING { 2 } else if s == RUNNING { 1 } else { 0 }
}

pub fn matches(status: f64, filter: u8) -> bool {
    match filter {
        0 => true,
        1 => status == RUNNING,
        2 => status == WAITING || status == FAILED,
        3 => status == FAILED,
        _ => false,
    }
}

/// tasks: 5 numbers each: lane, start, end, status, weight.
/// out: lane_status[n_lanes], lane_keep[n_lanes], counts[4], bins[nbins*4]  (bins by status, tasks starting in [since, until]).
pub fn run(n_lanes: usize, tasks: &[f64], since: f64, until: f64, filter: u8, nbins: usize, out: &mut [f64]) {
    let (status, rest) = out.split_at_mut(n_lanes);
    let (keep, rest) = rest.split_at_mut(n_lanes);
    let (counts, bins) = rest.split_at_mut(4);
    for s in status.iter_mut() { *s = DONE; }
    let mut seen = vec![false; n_lanes];
    for t in tasks.chunks_exact(5) {
        let l = t[0] as usize;
        if l >= n_lanes { continue; }
        if !seen[l] || rank(t[3]) > rank(status[l]) { status[l] = t[3]; seen[l] = true; }
    }
    for c in counts.iter_mut() { *c = 0.0; }
    for l in 0..n_lanes {
        keep[l] = if matches(status[l], filter) { 1.0 } else { 0.0 };
        for f in 0..4u8 { if matches(status[l], f) { counts[f as usize] += 1.0; } }
    }
    for b in bins.iter_mut() { *b = 0.0; }
    if nbins > 0 && until > since {
        let w = (until - since) / nbins as f64;
        for t in tasks.chunks_exact(5) {
            let l = t[0] as usize;
            if l >= n_lanes || keep[l] == 0.0 || t[1] < since || t[1] > until { continue; }
            let mut b = ((t[1] - since) / w) as usize;
            if b >= nbins { b = nbins - 1; }
            let k = (t[3] as usize).min(3);
            bins[b * 4 + k] += 1.0;
        }
    }
}

// ---- C ABI for WebAssembly: everything is f64 arrays in linear memory ----
#[cfg(target_arch = "wasm32")]
mod abi {
    #[no_mangle]
    pub extern "C" fn alloc(n: usize) -> *mut u8 {
        let mut v = Vec::<f64>::with_capacity((n + 7) / 8 + 1);
        let p = v.as_mut_ptr() as *mut u8;
        core::mem::forget(v);
        p
    }
    /// # Safety
    /// `p` and `n` must come from a matching `alloc`.
    #[no_mangle]
    pub unsafe extern "C" fn dealloc(p: *mut u8, n: usize) {
        drop(Vec::from_raw_parts(p as *mut f64, 0, (n + 7) / 8 + 1));
    }
    /// Output length in f64s for a given shape.
    #[no_mangle]
    pub extern "C" fn out_len(n_lanes: usize, nbins: usize) -> usize { 2 * n_lanes + 4 + 4 * nbins }
    /// # Safety
    /// `tasks` points to `n_tasks*5` f64s; `out` to `out_len(n_lanes, nbins)` f64s; both from `alloc`.
    #[no_mangle]
    pub unsafe extern "C" fn compute(n_lanes: usize, tasks: *const f64, n_tasks: usize, since: f64, until: f64, filter: u32, nbins: usize, out: *mut f64) {
        let t = core::slice::from_raw_parts(tasks, n_tasks * 5);
        let o = core::slice::from_raw_parts_mut(out, super::lanes_out_len(n_lanes, nbins));
        super::run(n_lanes, t, since, until, filter as u8, nbins, o);
    }
}
pub fn lanes_out_len(n_lanes: usize, nbins: usize) -> usize { 2 * n_lanes + 4 + 4 * nbins }

#[cfg(test)]
mod tests {
    use super::*;
    fn go(n: usize, t: &[f64], f: u8, nb: usize) -> Vec<f64> {
        let mut o = vec![0.0; lanes_out_len(n, nb)];
        run(n, t, 0.0, 100.0, f, nb, &mut o);
        o
    }
    #[test]
    fn lane_status_is_the_most_urgent_task() {
        let t = [0.0, 1.0, 2.0, DONE, 1.0, 0.0, 5.0, 6.0, FAILED, 1.0, 0.0, 7.0, 8.0, WAITING, 1.0, 1.0, 9.0, 9.0, RUNNING, 1.0];
        let o = go(3, &t, 0, 0);
        assert_eq!(&o[0..3], &[FAILED, RUNNING, DONE], "lane 2 has no tasks and counts as done");
    }
    #[test]
    fn needs_you_includes_failed() {
        let t = [0.0, 1.0, 2.0, WAITING, 1.0, 1.0, 1.0, 2.0, FAILED, 1.0, 2.0, 1.0, 2.0, RUNNING, 1.0];
        let o = go(3, &t, 2, 0);
        assert_eq!(&o[3..6], &[1.0, 1.0, 0.0]);
        assert_eq!(&o[6..10], &[3.0, 1.0, 2.0, 1.0], "all, running, needs you, failed");
    }
    #[test]
    fn bins_count_only_kept_lanes_inside_the_window() {
        let t = [0.0, 10.0, 11.0, WAITING, 1.0, 1.0, 60.0, 61.0, DONE, 1.0, 0.0, 500.0, 501.0, DONE, 1.0];
        let o = go(2, &t, 2, 2);
        let bins = &o[2 * 2 + 4..];
        assert_eq!(bins, &[0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0], "lane 1 is filtered out, the late task is outside");
    }
    #[test]
    fn out_of_range_lane_is_ignored() {
        let o = go(1, &[9.0, 1.0, 1.0, FAILED, 1.0], 0, 0);
        assert_eq!(o[0], DONE);
    }
}
