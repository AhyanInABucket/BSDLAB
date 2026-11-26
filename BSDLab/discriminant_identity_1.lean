import Mathlib

theorem discriminant_identity (a b : ℚ) :
    -16 * (4*a^3 + 27*b^2) = -64*a^3 - 432*b^2 := by
  ring

#print axioms discriminant_identity
