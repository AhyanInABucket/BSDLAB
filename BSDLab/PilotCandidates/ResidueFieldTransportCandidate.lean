import Mathlib.AlgebraicGeometry.EllipticCurve.Affine.Point
import Mathlib.NumberTheory.Padics.RingHoms
import Mathlib.SetTheory.Cardinal.Finite
import Mathlib.Tactic

/-!
BSD Lab SCI-005 / LP5-08–09. UNCOMPILED candidate.
Target: Lean 4.31.0, Mathlib fabf563a7c95a166b8d7b6efca11c8b4dc9d911f.
This file is independent of SCI-002–004 and does not assert anything about
Mathlib's chosen minimal model. No production integration is authorized.
The finite calculation uses kernel `decide`, not `native_decide`.
-/
namespace BSDLab.SCI005
open WeierstrassCurve

section Transport
variable {F G : Type*} [Field F] [Field G]

/-- A ring equivalence induces an equivalence of affine solutions. -/
def solutionsEquiv (W : WeierstrassCurve F) (e : F ≃+* G) :
    {xy : F × F // W.toAffine.Equation xy.1 xy.2} ≃
      {xy : G × G // (W.map e.toRingHom).toAffine.Equation xy.1 xy.2} :=
  (e.toEquiv.prodCongr e.toEquiv).subtypeEquiv (by
    intro xy
    change W.toAffine.Equation xy.1 xy.2 ↔
      (W.toAffine.map e.toRingHom).Equation (e xy.1) (e xy.2)
    exact (W.toAffine.map_equation e.injective xy.1 xy.2).symm)

/-- Extend the affine equivalence by the unique point at infinity. -/
noncomputable def pointsEquiv (W : WeierstrassCurve F) [W.IsElliptic]
    (e : F ≃+* G) : W.toAffine.Point ≃ (W.map e.toRingHom).toAffine.Point :=
  (Affine.pointEquiv W.toAffine).trans
    ((solutionsEquiv W e).optionCongr.trans
      (Affine.pointEquiv (W.map e.toRingHom).toAffine).symm)

theorem pointCard_map_ringEquiv (W : WeierstrassCurve F) [W.IsElliptic]
    (e : F ≃+* G) :
    Nat.card W.toAffine.Point = Nat.card (W.map e.toRingHom).toAffine.Point :=
  Nat.card_congr (pointsEquiv W e)
end Transport

/-- The cardinality of the p-adic residue field for any prime p. -/
theorem residueCard (p : ℕ) [Fact (Nat.Prime p)] :
    Nat.card (IsLocalRing.ResidueField ℤ_[p]) = p := by
  calc
    _ = Nat.card (ZMod p) := Nat.card_congr (PadicInt.residueField (p := p)).toEquiv
    _ = p := Nat.card_zmod p

/-- The displayed equation, independent of the base ring. -/
def curve (R : Type*) [CommRing R] : WeierstrassCurve R := ⟨0, 0, 0, -1, 0⟩

theorem curve_map {R S : Type*} [CommRing R] [CommRing S] (f : R →+* S) :
    (curve R).map f = curve S := by
  simp [curve, WeierstrassCurve.map]

theorem curve_discriminant (R : Type*) [CommRing R] : (curve R).Δ = 64 := by
  simp [curve, WeierstrassCurve.Δ, WeierstrassCurve.b₂, WeierstrassCurve.b₄,
    WeierstrassCurve.b₆, WeierstrassCurve.b₈] <;> ring

local instance : Fact (Nat.Prime 5) := ⟨by decide⟩

instance curveFiveElliptic : (curve (ZMod 5)).IsElliptic := by
  constructor
  rw [curve_discriminant]
  apply isUnit_iff_ne_zero.mpr
  decide

/-- Computable predicate, separate from the noncomputable polynomial API. -/
def affinePredicate (xy : ZMod 5 × ZMod 5) : Prop :=
  xy.2 ^ 2 = xy.1 ^ 3 - xy.1

instance (xy : ZMod 5 × ZMod 5) : Decidable (affinePredicate xy) := by
  unfold affinePredicate
  infer_instance

def affineFinset : Finset (ZMod 5 × ZMod 5) :=
  Finset.univ.filter affinePredicate

theorem affineFinset_card : affineFinset.card = 7 := by decide

theorem affinePredicate_iff (xy : ZMod 5 × ZMod 5) :
    (curve (ZMod 5)).toAffine.Equation xy.1 xy.2 ↔ affinePredicate xy := by
  rw [Affine.equation_iff]
  simp [curve, affinePredicate, sub_eq_add_neg]

theorem affineCard : Nat.card {xy : ZMod 5 × ZMod 5 // affinePredicate xy} = 7 := by
  rw [Nat.subtype_card affineFinset (fun xy => by simp [affineFinset]), affineFinset_card]

/-- Include infinity, using a computable finite type for the affine pairs. -/
theorem curveFive_pointCard : Nat.card (curve (ZMod 5)).toAffine.Point = 8 := by
  let e : {xy : ZMod 5 × ZMod 5 // (curve (ZMod 5)).toAffine.Equation xy.1 xy.2} ≃
      {xy : ZMod 5 × ZMod 5 // affinePredicate xy} :=
    Equiv.subtypeEquivProp (funext fun xy => propext (affinePredicate_iff xy))
  rw [Nat.card_congr ((Affine.pointEquiv (curve (ZMod 5)).toAffine).trans e.optionCongr)]
  change Nat.card (Option {xy : ZMod 5 × ZMod 5 // affinePredicate xy}) = 8
  rw [Nat.card_eq_fintype_card, Fintype.card_option, Fintype.card_eq_nat_card, affineCard]

abbrev kFive := IsLocalRing.ResidueField ℤ_[5]

/-- Actual residue map of the displayed integral equation. -/
noncomputable def displayedReduction : WeierstrassCurve kFive :=
  (curve ℤ_[5]).map (IsLocalRing.residue ℤ_[5])

theorem displayedReduction_map :
    displayedReduction.map (PadicInt.residueField (p := 5)).toRingHom = curve (ZMod 5) := by
  unfold displayedReduction
  rw [curve_map, curve_map]

instance displayedReductionElliptic : displayedReduction.IsElliptic := by
  constructor
  apply isUnit_iff_ne_zero.mpr
  intro hz
  have hm := congrArg (PadicInt.residueField (p := 5)).toRingHom hz
  have hm' : (curve (ZMod 5)).Δ = 0 := by
    rw [← displayedReduction_map]
    simpa only [map_Δ, map_zero] using hm
  rw [curve_discriminant] at hm'
  exact (by decide : (64 : ZMod 5) ≠ 0) hm'

/-- The point count is for the displayed reduction, not the chosen minimal model. -/
theorem displayedReduction_pointCard : Nat.card displayedReduction.toAffine.Point = 8 := by
  rw [pointCard_map_ringEquiv displayedReduction (PadicInt.residueField (p := 5)),
    displayedReduction_map, curveFive_pointCard]

end BSDLab.SCI005

#print axioms BSDLab.SCI005.pointCard_map_ringEquiv
#print axioms BSDLab.SCI005.residueCard
#print axioms BSDLab.SCI005.curve_map
#print axioms BSDLab.SCI005.curve_discriminant
#print axioms BSDLab.SCI005.affineFinset_card
#print axioms BSDLab.SCI005.affinePredicate_iff
#print axioms BSDLab.SCI005.affineCard
#print axioms BSDLab.SCI005.curveFive_pointCard
#print axioms BSDLab.SCI005.displayedReduction_map
#print axioms BSDLab.SCI005.displayedReduction_pointCard
