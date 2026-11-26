/-
BSD Lab SCI-004 / LP5-07 — uncompiled candidate, not an accepted result.
Pinned Mathlib: fabf563a7c95a166b8d7b6efca11c8b4dc9d911f
Goal: point cardinality is unchanged by an admissible coordinate change.
No minimal-model or good-reduction claim is made by this file.
-/
import Mathlib.AlgebraicGeometry.EllipticCurve.Affine.Point
import Mathlib.SetTheory.Cardinal.Finite
import Mathlib.Tactic

namespace BSDLab.SCI004
open WeierstrassCurve

variable {F : Type*} [Field F]

/-- Transformation from the changed coordinates to the original coordinates. -/
def coordinates (C : VariableChange F) : F × F ≃ F × F where
  toFun p := ((C.u : F)^2 * p.1 + C.r,
    (C.u : F)^3 * p.2 + (C.u : F)^2 * C.s * p.1 + C.t)
  invFun p := ((p.1 - C.r) / (C.u : F)^2,
    (p.2 - C.s * (p.1 - C.r) - C.t) / (C.u : F)^3)
  left_inv p := by
    have hu : (C.u : F) ≠ 0 := C.u.ne_zero
    apply Prod.ext <;> dsimp <;> field_simp [hu] <;> ring
  right_inv p := by
    have hu : (C.u : F) ≠ 0 := C.u.ne_zero
    apply Prod.ext <;> dsimp <;> field_simp [hu] <;> ring

/-- Scalar residual of the affine equation. -/
def residual (W : WeierstrassCurve F) (x y : F) : F :=
  y^2 + W.a₁*x*y + W.a₃*y - (x^3 + W.a₂*x^2 + W.a₄*x + W.a₆)

/-- The original residual equals the transformed residual times a nonzero factor. -/
theorem residual_transform (W : WeierstrassCurve F) (C : VariableChange F)
    (x y : F) :
    residual W ((C.u : F)^2*x+C.r)
      ((C.u : F)^3*y+(C.u : F)^2*C.s*x+C.t) =
      (C.u : F)^6 * residual (C • W) x y := by
  have hu : (C.u : F) ≠ 0 := C.u.ne_zero
  have hv : ((C.u⁻¹ : Fˣ) : F) = (C.u : F)⁻¹ := by
    simpa using C.u.val_inv_eq_inv_val
  simp only [residual, variableChange_a₁, variableChange_a₂,
    variableChange_a₃, variableChange_a₄, variableChange_a₆, hv]
  field_simp [hu] <;> ring

/-- Restrict the coordinate bijection to affine equation solutions. -/
def equationSolutionsEquiv (W : WeierstrassCurve F) (C : VariableChange F) :
    {p : F × F // (C • W).toAffine.Equation p.1 p.2} ≃
      {p : F × F // W.toAffine.Equation p.1 p.2} :=
  (coordinates C).subtypeEquiv (by
    intro p
    rw [Affine.equation_iff', Affine.equation_iff']
    change residual (C • W) p.1 p.2 = 0 ↔
      residual W ((C.u : F)^2*p.1+C.r)
        ((C.u : F)^3*p.2+(C.u : F)^2*C.s*p.1+C.t) = 0
    rw [residual_transform, mul_eq_zero]
    simp [C.u.ne_zero])

/-- Include the point at infinity via the existing point equivalence. -/
noncomputable def pointsEquiv (W : WeierstrassCurve F) [W.IsElliptic]
    (C : VariableChange F) : (C • W).toAffine.Point ≃ W.toAffine.Point :=
  (Affine.pointEquiv (C • W).toAffine).trans
    ((equationSolutionsEquiv W C).optionCongr.trans
      (Affine.pointEquiv W.toAffine).symm)

/-- The relevant cardinality, in the same convention as localPolynomial. -/
theorem pointCount_invariant (W : WeierstrassCurve F) [W.IsElliptic]
    (C : VariableChange F) :
    Nat.card (C • W).toAffine.Point = Nat.card W.toAffine.Point :=
  Nat.card_congr (pointsEquiv W C)

end BSDLab.SCI004

#print axioms BSDLab.SCI004.residual_transform
#print axioms BSDLab.SCI004.equationSolutionsEquiv
#print axioms BSDLab.SCI004.pointsEquiv
#print axioms BSDLab.SCI004.pointCount_invariant
