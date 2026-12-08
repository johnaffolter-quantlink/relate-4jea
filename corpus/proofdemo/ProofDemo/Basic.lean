-- Illustrative proof sources written for this demo (Lean 4 syntax, core only). Not compiled here: sovctx parses them.
namespace ProofDemo

def dense (a b : Nat) : Nat := a + b
def cross (a b : Nat) : Nat := a * b
def total (a b : Nat) : Nat := dense a b + cross a b

theorem dense_swap (a b : Nat) : a + b = b + a := Nat.add_comm a b

theorem dense_comm (a b : Nat) : dense a b = dense b a := by
  unfold dense
  exact dense_swap a b

theorem cross_comm (a b : Nat) : cross a b = cross b a := by
  unfold cross
  exact Nat.mul_comm a b

theorem total_split (a b : Nat) : total a b = dense a b + cross a b := rfl

theorem total_comm (a b : Nat) : total a b = total b a := by
  rw [total_split, total_split, dense_comm, cross_comm]

end ProofDemo
