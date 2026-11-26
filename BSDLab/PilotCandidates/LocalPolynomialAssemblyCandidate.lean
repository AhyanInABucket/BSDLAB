import Mathlib.AlgebraicGeometry.EllipticCurve.LFunction
import Mathlib.Tactic

/-!
BSD Lab SCI-006: independent conditional assembly test.
UNCOMPILED. The two numerical premises and good reduction must be proved
separately; this theorem is NOT the unconditional PILOT-06 result.
Target: Lean 4.31.0 / Mathlib fabf563a7c95a166b8d7b6efca11c8b4dc9d911f.
-/
namespace BSDLab.SCI006
open WeierstrassCurve Polynomial

theorem localPolynomial_of_counts
    (R : Type*) [CommRing R] [IsDomain R] [IsDiscreteValuationRing R]
    {K : Type*} [Field K] [Algebra R K] [IsFractionRing R K]
    (W : WeierstrassCurve K)
    (hgood : (W.minimal R).HasGoodReduction R)
    (hq : Nat.card (IsLocalRing.ResidueField R) = 5)
    (hN : Nat.card ((W.minimal R).reduction R).toAffine.Point = 8) :
    W.localPolynomial R = 1 + C (2 : ℤ) * X + C (5 : ℤ) * X ^ 2 := by
  classical
  unfold WeierstrassCurve.localPolynomial
  simp only [hgood, if_true, hq, hN]
  norm_num <;> ring

#print axioms BSDLab.SCI006.localPolynomial_of_counts
end BSDLab.SCI006
