import Mathlib.AlgebraicGeometry.EllipticCurve.Reduction

/-
BSD Lab, PILOT-06 / LP5-02 and LP5-03.
Candidate proof, NOT compiled or approved for production use.
Target environment: Lean 4.31.0, Mathlib fabf563a7c95a166b8d7b6efca11c8b4dc9d911f.
Run only after B1 checkpoint is frozen, with human approval and trusted-source review.
Candidate scripts may require elaboration repairs; preserve theorem statements.
-/

namespace BSDLab.Pilot

open WeierstrassCurve IsDiscreteValuationRing
  IsDedekindDomain.HeightOneSpectrum WithZero Multiplicative

variable (R : Type*) [CommRing R] [IsDomain R] [IsDiscreteValuationRing R]
variable {K : Type*} [Field K] [Algebra R K] [IsFractionRing R K]

/-- Candidate: an integral equation with maximal multiplicative discriminant
valuation is minimal. -/
theorem isMinimal_of_discriminant_valuation_one
    (W : WeierstrassCurve K) [IsIntegral R W]
    (h : valuation K (maximalIdeal R) W.Δ = 1) : IsMinimal R W := by
  let oneVal : {v : ℤᵐ⁰ // v ≤ 1} := ⟨1, le_rfl⟩
  have hWaux : valuation_Δ_aux R W = oneVal := by
    apply Subtype.ext
    change (valuation_Δ_aux R W).val = 1
    rw [valuation_Δ_aux_eq_of_isIntegral R W]
    exact h
  constructor
  constructor
  · simpa only [one_smul] using (inferInstance : IsIntegral R W)
  · intro C _ _
    simp only [one_smul]
    rw [hWaux]
    exact (valuation_Δ_aux R (C • W)).property

/-- Candidate: the same hypotheses give good reduction of the displayed model. -/
theorem hasGoodReduction_of_discriminant_valuation_one
    (W : WeierstrassCurve K) [IsIntegral R W]
    (h : valuation K (maximalIdeal R) W.Δ = 1) : HasGoodReduction R W := by
  letI : IsMinimal R W := isMinimal_of_discriminant_valuation_one R W h
  exact ⟨h⟩

/-- Candidate: Mathlib's chosen minimal model also attains valuation one.
Compare it to the original integral equation using the inverse variable change. -/
theorem minimal_hasGoodReduction_of_discriminant_valuation_one
    (W : WeierstrassCurve K) [IsIntegral R W]
    (h : valuation K (maximalIdeal R) W.Δ = 1) :
    HasGoodReduction R (W.minimal R) := by
  let oneVal : {v : ℤᵐ⁰ // v ≤ 1} := ⟨1, le_rfl⟩
  have hWaux : valuation_Δ_aux R W = oneVal := by
    apply Subtype.ext
    change (valuation_Δ_aux R W).val = 1
    rw [valuation_Δ_aux_eq_of_isIntegral R W]
    exact h
  let C : VariableChange K := (W.exists_isMinimal R).choose
  have hinv : C⁻¹ • W.minimal R = W := by
    change C⁻¹ • (C • W) = W
    simp
  have hint : IsIntegral R (C⁻¹ • W.minimal R) := by
    rw [hinv]
    infer_instance
  have hmax := (inferInstance : IsMinimal R (W.minimal R)).val_Δ_maximal
  have hbase :
      (fun D : VariableChange K => valuation_Δ_aux R (D • W.minimal R)) 1 ≤
      (fun D : VariableChange K => valuation_Δ_aux R (D • W.minimal R)) C⁻¹ := by
    simp only [one_smul]
    rw [hinv, hWaux]
    exact (valuation_Δ_aux R (W.minimal R)).property
  have hle : valuation_Δ_aux R (C⁻¹ • W.minimal R) ≤
      valuation_Δ_aux R (W.minimal R) := by
    have hm := hmax.2 hint
    simpa only [one_smul] using hm hbase
  have hval : valuation K (maximalIdeal R) (W.minimal R).Δ = 1 := by
    rw [hinv] at hle
    rw [hWaux] at hle
    have heq : valuation_Δ_aux R (W.minimal R) = oneVal :=
      le_antisymm (valuation_Δ_aux R (W.minimal R)).property hle
    have heq' := congrArg Subtype.val heq
    rw [valuation_Δ_aux_eq_of_isIntegral R (W.minimal R)] at heq'
    exact heq'
  exact ⟨hval⟩

#print axioms BSDLab.Pilot.isMinimal_of_discriminant_valuation_one
#print axioms BSDLab.Pilot.hasGoodReduction_of_discriminant_valuation_one

#print axioms BSDLab.Pilot.minimal_hasGoodReduction_of_discriminant_valuation_one

end BSDLab.Pilot
