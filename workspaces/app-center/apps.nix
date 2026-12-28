# Reads the facts about each application from a fixed revision of nixpkgs:
# nix-instantiate --eval --strict --json --readonly-mode apps.nix --arg src NIXPKGS > apps.json
{ src }:
let
  pkgs = import src { system = "x86_64-linux"; config = { allowUnfree = true; allowBroken = true; allowInsecurePredicate = _: true; }; };
  names = builtins.filter (n: n != "") (map (l: let c = builtins.match "([^#\t][^\t]*)\t.*" l; in if c == null then "" else builtins.head c)
    (pkgs.lib.splitString "\n" (builtins.readFile ./applications.tsv)));
  get = n: pkgs.lib.attrByPath (pkgs.lib.splitString "." n) null pkgs;
  lic = l: map (x: { spdx = x.spdxId or null; name = x.fullName or x.shortName or (if builtins.isString x then x else "à lire"); free = x.free or (x ? licenses == false); }) (if builtins.isList l then l else if l ? licenses && builtins.isList l.licenses then l.licenses else [ l ]);
  one = n: let p = get n; r = builtins.tryEval (if p == null || !(p ? outPath) then null else {
      out = builtins.unsafeDiscardStringContext (toString (p.bin or p.out or p)); version = p.version or ""; main = p.meta.mainProgram or null;
      description = p.meta.description or ""; homepage = p.meta.homepage or null; broken = p.meta.broken or false; insecure = (p.meta.knownVulnerabilities or []) != [];
      licences = if p.meta ? license then lic p.meta.license else []; }); in { name = n; value = if r.success then (let d = builtins.tryEval (builtins.deepSeq r.value r.value); in if d.success then d.value else null) else null; };
in builtins.listToAttrs (map one names)
