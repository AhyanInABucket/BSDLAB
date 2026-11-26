import Mathlib

namespace BSDLab

theorem rational_point :
    (2 : ℚ)^2 = (3 : ℚ)^3 - 23 := by
  norm_num

theorem nonsingular_curve :
    (4 : ℚ) * 0^3 + 27 * (-23)^2 ≠ 0 := by
  norm_num

end BSDLab

#print axioms BSDLab.rational_point
#print axioms BSDLab.nonsingular_curve
