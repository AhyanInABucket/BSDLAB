import Lean

open Lean Elab Command Meta

namespace BSDLab.Retrieval

private def declarationKind : ConstantInfo → String
  | .axiomInfo _ => "axiom"
  | .defnInfo _ => "definition"
  | .thmInfo _ => "theorem"
  | .opaqueInfo _ => "opaque"
  | .quotInfo _ => "quotient"
  | .inductInfo _ => "inductive"
  | .ctorInfo _ => "constructor"
  | .recInfo _ => "recursor"

private def allowedAxiom (name : Name) : Bool :=
  name == ``propext || name == ``Classical.choice || name == ``Quot.sound

private def moduleMatches (prefixes : Array String) (moduleName : Name) : Bool :=
  let moduleText := moduleName.toString
  prefixes.any fun modulePrefix =>
    moduleText == modulePrefix || moduleText.startsWith (modulePrefix ++ ".")

private def moduleNameFor? (env : Environment) (name : Name) : Option Name := do
  let moduleIdx ← env.getModuleIdxFor? name
  env.header.moduleNames[moduleIdx.toNat]?

private def sourceJson {m : Type → Type} [Monad m] [MonadEnv m] [MonadLiftT BaseIO m]
    (name : Name) : m Json := do
  let some ranges ← findDeclarationRanges? name
    | return Json.null
  let range := ranges.selectionRange
  return Json.mkObj [
    ("line", toJson range.pos.line),
    ("column", toJson range.pos.column),
    ("end_line", toJson range.endPos.line),
    ("end_column", toJson range.endPos.column)
  ]

private def signatureOptions (options : Options) : Options :=
  options
    |>.set `pp.all true
    |>.set `pp.explicit true
    |>.set `pp.universes true
    |>.set `pp.fullNames true

private def searchSignatureOptions (options : Options) : Options :=
  options
    |>.set `pp.all false
    |>.set `pp.explicit false
    |>.set `pp.universes false
    |>.set `pp.fullNames true

private def declarationJson (env : Environment) (name : Name)
    (info : ConstantInfo) : TermElabM Json := do
  let signature ← withOptions signatureOptions <| ppExpr info.type
  let searchSignature ← withOptions searchSignatureOptions <| ppExpr info.type
  let axioms ← collectAxioms name
  let constants := info.type.getUsedConstants.qsort Name.lt
  let isInstance ← Lean.Meta.isInstance name
  let usable :=
    !info.isUnsafe && !info.isPartial &&
    declarationKind info != "axiom" &&
    axioms.all allowedAxiom
  let moduleName := (moduleNameFor? env name).getD .anonymous
  return Json.mkObj [
    ("name", toJson name.toString),
    ("kind", toJson (declarationKind info)),
    ("is_instance", toJson isInstance),
    ("is_unsafe", toJson info.isUnsafe),
    ("is_partial", toJson info.isPartial),
    ("usable", toJson usable),
    ("module", toJson moduleName.toString),
    ("signature", toJson signature.pretty),
    ("search_signature", toJson searchSignature.pretty),
    ("constants", toJson (constants.map Name.toString)),
    ("axioms", toJson (axioms.qsort Name.lt |>.map Name.toString)),
    ("source", ← sourceJson name)
  ]

private def exportCatalog (profile : String) (prefixes : Array String) : TermElabM Unit := do
  let env ← getEnv
  let loadedModules := env.header.moduleNames.map Name.toString |>.qsort (· < ·)
  let metadata := Json.mkObj [
    ("schema_version", toJson (1 : Nat)),
    ("profile", toJson profile),
    ("main_module", toJson env.mainModule.toString),
    ("allowed_module_prefixes", toJson prefixes),
    ("loaded_modules", toJson loadedModules)
  ]
  IO.println s!"BSDLAB_META\t{metadata.compress}"
  let names := env.constants.fold (init := #[]) fun names name info =>
    match moduleNameFor? env name with
    | some moduleName =>
        if !name.isInternalDetail && !isPrivateName name && moduleMatches prefixes moduleName then
          names.push (name, info)
        else
          names
    | none => names
  let names := names.qsort fun left right => Name.lt left.1 right.1
  for (name, info) in names do
    let declaration ← declarationJson env name info
    IO.println s!"BSDLAB_DECL\t{declaration.compress}"

syntax (name := bsdLabExport) "#bsdlab_export " str str : command

@[command_elab bsdLabExport]
def elabBsdLabExport : CommandElab
  | `(#bsdlab_export $profile:str $modulePrefixes:str) => do
      let prefixes := modulePrefixes.getString.splitOn "," |>.toArray
      if prefixes.isEmpty || prefixes.any String.isEmpty then
        throwError "retrieval module prefixes must be nonempty"
      liftTermElabM <| exportCatalog profile.getString prefixes
  | _ => throwUnsupportedSyntax

end BSDLab.Retrieval
