import BSDLab.PilotCandidates.MinimalityCandidateV2
import BSDLab.PilotCandidates.IntegralCoordinateChangeCandidate
import BSDLab.PilotCandidates.PointCountInvarianceCandidate
import BSDLab.PilotCandidates.ResidueFieldTransportCandidate
import BSDLab.PilotCandidates.LocalPolynomialAssemblyCandidate
import Mathlib.AlgebraicGeometry.EllipticCurve.LFunction
import Mathlib.Tactic

/-!
BSD Lab SCI-006 / LP5-01,04,10. UNCOMPILED candidate.
Lean 4.31.0 / Mathlib fabf563a7c95a166b8d7b6efca11c8b4dc9d911f.
All five imported candidate files must first be reviewed and repaired, compiled
and axiom-audited. Imports assume a separate BSDLab/PilotCandidates directory;
Codex must check Lake module availability before compiling. Do not add imports
into the production engine or the original Millennium problem.
The final theorem has no assumed good reduction, unit lift or point count.
This is a candidate reference proof, not an agent-generated research success.
-/
namespace BSDLab.SCI006
open WeierstrassCurve IsDiscreteValuationRing
  IsDedekindDomain.HeightOneSpectrum Polynomial

section Lift
variable (R : Type*) [CommRing R] [IsDomain R] [IsDiscreteValuationRing R]
variable {K : Type*} [Field K] [Algebra R K] [IsFractionRing R K]

/-- Candidate: compare discriminant valuations to lift the scaling unit. -/
theorem scaling_unit_lift (W : WeierstrassCurve K) (D : VariableChange K)
    (hW : valuation K (maximalIdeal R) W.Δ = 1)
    (hD : valuation K (maximalIdeal R) (D • W).Δ = 1) :
    ∃ v : Rˣ, algebraMap R K (v : R) = (D.u : K) := by
  let ν := valuation K (maximalIdeal R)
  change ν W.Δ = 1 at hW
  change ν (D • W).Δ = 1 at hD
  have hp : (ν (↑(D.u⁻¹) : K)) ^ (12 : ℕ) = 1 := by
    simpa only [variableChange_Δ, map_mul, map_pow, hW, mul_one] using hD
  have hi : ν (↑(D.u⁻¹) : K) = 1 := by
    have hn : (12 : ℕ) ≠ 0 := by decide
    exact (pow_eq_one_iff_left hn).mp hp
  have hu : ν (D.u : K) = 1 := by
    have hm := congrArg (fun x : K => ν x) D.u.mul_inv
    simpa only [map_mul, map_one, hi, mul_one] using hm
  obtain ⟨v, hv⟩ := IsDiscreteValuationRing.associated_of_valuation_eq
    (A := R) (1 : K) (D.u : K) (by simpa only [map_one] using hu.symm)
  refine ⟨v, ?_⟩
  simpa [Units.smul_def, Algebra.smul_def] using hv
end Lift

section Five
local instance : Fact (Nat.Prime 5) := ⟨by decide⟩

abbrev R5 := ℤ_[5]
abbrev K5 := ℚ_[5]
abbrev k5 := IsLocalRing.ResidueField R5

/-- The exact displayed curve over the p-adic field. -/
noncomputable def curvePadic : WeierstrassCurve K5 := BSDLab.SCI005.curve K5

/-- The displayed model really is integral. -/
instance curvePadicIntegral : IsIntegral R5 curvePadic := by
  constructor
  refine ⟨BSDLab.SCI005.curve R5, ?_⟩
  change BSDLab.SCI005.curve K5 = (BSDLab.SCI005.curve R5).map (algebraMap R5 K5)
  rw [BSDLab.SCI005.curve_map]

/-- A natural numeral with nonzero reduction in ZMod 5 is a p-adic unit. -/
theorem nat_unit_of_mod_five_ne_zero (n : ℕ) (hn : (n : ZMod 5) ≠ 0) :
    IsUnit (n : R5) := by
  have hres : IsLocalRing.residue R5 (n : R5) ≠ 0 := by
    intro hz
    apply hn
    have hz' := congrArg (PadicInt.residueField (p := 5)) hz
    simpa using hz'
  have hnot : (n : R5) ∉ IsLocalRing.maximalIdeal R5 := by
    intro hm
    exact hres ((IsLocalRing.residue_eq_zero_iff (n : R5)).2 hm)
  simpa only [IsLocalRing.mem_maximalIdeal, mem_nonunits_iff, not_not] using hnot

/-- LP5-01: valuation one for the actual displayed discriminant. -/
theorem curvePadic_discriminant_valuation :
    valuation K5 (maximalIdeal R5) curvePadic.Δ = 1 := by
  have h64 : IsUnit (64 : R5) := nat_unit_of_mod_five_ne_zero 64 (by decide)
  have hnot : (64 : R5) ∉ (maximalIdeal R5).asIdeal := by
    simpa only [IsDiscreteValuationRing.maximalIdeal, IsLocalRing.mem_maximalIdeal,
      mem_nonunits_iff, not_not] using h64
  have hv := (valuation_eq_one_iff_notMem (K := K5) (maximalIdeal R5)).2 hnot
  unfold curvePadic
  rw [BSDLab.SCI005.curve_discriminant]
  simpa only [map_ofNat] using hv

/-- LP5-03: chosen model has good reduction, not assumed in final theorem. -/
theorem chosen_good : (curvePadic.minimal R5).HasGoodReduction R5 :=
  BSDLab.Pilot.minimal_hasGoodReduction_of_discriminant_valuation_one
    R5 curvePadic curvePadic_discriminant_valuation

/-- LP5-04–07: transport the count to Mathlib's chosen reduction. -/
theorem chosen_point_count : Nat.card ((curvePadic.minimal R5).reduction R5).toAffine.Point = 8 := by
  let D : VariableChange K5 := (curvePadic.exists_isMinimal R5).choose
  let M := curvePadic.minimal R5
  let A := BSDLab.SCI005.curve R5
  let B := M.integralModel R5
  have hM : D • curvePadic = M := rfl
  have hval : valuation K5 (maximalIdeal R5) (D • curvePadic).Δ = 1 := by
    rw [hM]
    exact chosen_good.goodReduction
  obtain ⟨v, hv⟩ := scaling_unit_lift R5 curvePadic D curvePadic_discriminant_valuation hval
  have h2 : IsUnit (2 : R5) := nat_unit_of_mod_five_ne_zero 2 (by decide)
  have h3 : IsUnit (3 : R5) := nat_unit_of_mod_five_ne_zero 3 (by decide)
  have hA : A.map (algebraMap R5 K5) = curvePadic := BSDLab.SCI005.curve_map _
  have hB : B.map (algebraMap R5 K5) = M := baseChange_integralModel_eq R5 M
  have hchange : D • A.map (algebraMap R5 K5) = B.map (algebraMap R5 K5) := by
    rw [hA, hB, hM]
  have hd2 : algebraMap R5 K5 (↑h2.unit : R5) = 2 := by
    simpa only [h2.unit_spec, map_ofNat]
  have hd3 : algebraMap R5 K5 (↑h3.unit : R5) = 3 := by
    simpa only [h3.unit_spec, map_ofNat]
  obtain ⟨C, hC⟩ := BSDLab.SCI003.variableChange_lift_of_unit_lift
    (algebraMap R5 K5) A B D v h2.unit h3.unit hv hd2 hd3 hchange
  have hint : C • A = B := BSDLab.SCI003.integral_equations_of_lift
    (algebraMap R5 K5) (IsFractionRing.injective R5 K5) A B D C hC hchange
  have hred := BSDLab.SCI003.coordinateChange_descends (IsLocalRing.residue R5) A B C hint
  have hred' : (C.map (IsLocalRing.residue R5)) • BSDLab.SCI005.displayedReduction =
      (curvePadic.minimal R5).reduction R5 := hred
  rw [← hred']
  rw [BSDLab.SCI004.pointCount_invariant]
  exact BSDLab.SCI005.displayedReduction_pointCard

/-- PILOT-06 final target: no additional mathematical hypotheses. -/
theorem localPolynomial_five : curvePadic.localPolynomial R5 =
    1 + C (2 : ℤ) * X + C (5 : ℤ) * X ^ 2 := by
  exact localPolynomial_of_counts R5 curvePadic chosen_good
    (BSDLab.SCI005.residueCard 5) chosen_point_count

#print axioms BSDLab.SCI006.scaling_unit_lift
#print axioms BSDLab.SCI006.nat_unit_of_mod_five_ne_zero
#print axioms BSDLab.SCI006.curvePadic_discriminant_valuation
#print axioms BSDLab.SCI006.chosen_good
#print axioms BSDLab.SCI006.chosen_point_count
#print axioms BSDLab.SCI006.localPolynomial_five
#print localPolynomial_five
end Five
end BSDLab.SCI006
