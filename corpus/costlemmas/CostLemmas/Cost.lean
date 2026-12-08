-- Illustrative cost-model lemmas written for this demo (Lean 4 core). Not compiled here: sovctx parses them.
namespace CostLemmas

def fresh (f q : Nat) : Nat := f * q
def cached (e r q : Nat) : Nat := e + r * q

theorem fresh_step (f q : Nat) : fresh f (q + 1) = fresh f q + f := by
  unfold fresh
  rw [Nat.mul_succ]

theorem cached_step (e r q : Nat) : cached e r (q + 1) = cached e r q + r := by
  unfold cached
  rw [Nat.mul_succ]
  omega

theorem cached_le_fresh_of_small (e r f q : Nat) (h : e + r * q <= f * q) : cached e r q <= fresh f q := by
  unfold cached fresh
  exact h

theorem breakeven (e r f q : Nat) (h : e + r * q <= f * q) : cached e r q <= fresh f q :=
  cached_le_fresh_of_small e r f q h

end CostLemmas
