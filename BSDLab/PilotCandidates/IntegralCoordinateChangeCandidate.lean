import Mathlib.AlgebraicGeometry.EllipticCurve.VariableChange

/-!
BSD Lab — SCI-003 / LP5-05–06
Candidate, NOT compiled. Target: Lean 4.31.0, mathlib
fabf563a7c95a166b8d7b6efca11c8b4dc9d911f.

The scaling-unit lift is an explicit premise: LP5-04 must discharge it
from the two unit discriminants in the DVR application. The units d2 and d3
represent 2 and 3 in the source ring. The construction uses only a1,a2,a3.
No arbitrary generated tactics or production-engine integration is intended.
-/

namespace BSDLab.SCI003
open WeierstrassCurve

variable {R K : Type*} [CommRing R] [Field K]

/-- Recover integral translation parameters once the scaling unit lifts. -/
theorem variableChange_lift_of_unit_lift
    (f : R →+* K) (A B : WeierstrassCurve R) (C : VariableChange K)
    (v d2 d3 : Rˣ)
    (hu : f (v : R) = (C.u : K))
    (h2 : f (d2 : R) = 2) (h3 : f (d3 : R) = 3)
    (hC : C • A.map f = B.map f) :
    ∃ D : VariableChange R, D.map f = C := by
  have h1 := congrArg WeierstrassCurve.a₁ hC
  have hA2 := congrArg WeierstrassCurve.a₂ hC
  have hA3 := congrArg WeierstrassCurve.a₃ hC
  rw [variableChange_a₁] at h1
  rw [variableChange_a₂] at hA2
  rw [variableChange_a₃] at hA3
  simp only [map_a₁, map_a₂, map_a₃] at h1 hA2 hA3
  have e1 : (C.u : K) * f B.a₁ = f A.a₁ + 2 * C.s := by
    rw [← h1, ← mul_assoc, C.u.mul_inv, one_mul]
  have e2 : (C.u : K)^2 * f B.a₂ =
      f A.a₂ - C.s * f A.a₁ + 3 * C.r - C.s^2 := by
    rw [← hA2, ← mul_assoc, ← mul_pow, C.u.mul_inv, one_pow, one_mul]
  have e3 : (C.u : K)^3 * f B.a₃ =
      f A.a₃ + C.r * f A.a₁ + 2 * C.t := by
    rw [← hA3, ← mul_assoc, ← mul_pow, C.u.mul_inv, one_pow, one_mul]
  have hd2 : f (↑d2⁻¹ : R) * (2 : K) = 1 := by
    rw [← h2, ← map_mul, d2.inv_mul, map_one]
  have hd3 : f (↑d3⁻¹ : R) * (3 : K) = 1 := by
    rw [← h3, ← map_mul, d3.inv_mul, map_one]
  let S : R := (↑d2⁻¹ : R) * ((v : R) * B.a₁ - A.a₁)
  let R0 : R := (↑d3⁻¹ : R) *
    ((v : R)^2 * B.a₂ - A.a₂ + S * A.a₁ + S^2)
  let T : R := (↑d2⁻¹ : R) * ((v : R)^3 * B.a₃ - A.a₃ - R0 * A.a₁)
  have hs : f S = C.s := by
    simp only [S, map_mul, map_sub, hu]
    rw [e1]
    linear_combination C.s * hd2
  have hr : f R0 = C.r := by
    simp only [R0, map_mul, map_sub, map_add, map_pow, hu, hs]
    rw [e2]
    linear_combination C.r * hd3
  have ht : f T = C.t := by
    simp only [T, map_mul, map_sub, map_pow, hu, hr]
    rw [e3]
    linear_combination C.t * hd2
  have huv : Units.map f v = C.u := by
    apply Units.ext
    change f (v : R) = (C.u : K)
    exact hu
  refine ⟨⟨v, R0, S, T⟩, ?_⟩
  change VariableChange.mk (Units.map f v) (f R0) (f S) (f T) = C
  rw [huv, hr, hs, ht]

/-- An integral lift of the field coordinate change also relates the
original integral equations, since base extension is injective. -/
theorem integral_equations_of_lift
    (f : R →+* K) (hf : Function.Injective f)
    (A B : WeierstrassCurve R) (C : VariableChange K)
    (D : VariableChange R) (hD : D.map f = C)
    (hC : C • A.map f = B.map f) : D • A = B := by
  apply WeierstrassCurve.map_injective hf
  change (D • A).map f = B.map f
  rw [← WeierstrassCurve.map_variableChange, hD, hC]

/-- A ring-valued coordinate change descends to every ring image,
including the residue field of a DVR. -/
theorem coordinateChange_descends
    {k : Type*} [CommRing k] (q : R →+* k)
    (A B : WeierstrassCurve R) (D : VariableChange R)
    (h : D • A = B) : (D.map q) • A.map q = B.map q := by
  rw [WeierstrassCurve.map_variableChange, h]

#print axioms BSDLab.SCI003.variableChange_lift_of_unit_lift
#print axioms BSDLab.SCI003.integral_equations_of_lift
#print axioms BSDLab.SCI003.coordinateChange_descends

end BSDLab.SCI003
