import Mathlib

theorem point_symmetry (x y : ℚ) (h : y^2 = x^3 - 23) :
    (-y)^2 = x^3 - 23 := by
  simp

#print axioms point_symmetry
