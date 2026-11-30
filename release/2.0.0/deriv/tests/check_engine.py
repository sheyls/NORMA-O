#!/usr/bin/env python3
"""Checks that need neither Java nor owlready2: the grounded labelling, repeal,
the rdflib version, the three-part output of derive.py and the engine.

Deliberately not named test_*.py, like check_deriv.py. Requires rdflib >= 7.1.

  python deriv/tests/check_engine.py
"""
import random
import subprocess
import sys
import tempfile
from pathlib import Path

from rdflib import Graph, Namespace, RDF
from rdflib.namespace import OWL, PROV

ONTO = Path(__file__).resolve().parent.parent.parent      # the release folder
sys.path.insert(0, str(ONTO / "deriv"))
from prevalence import APPLICABLE, DEFEATED, UNDECIDED, grounded  # noqa: E402

N = Namespace("https://w3id.org/def/norma-o#")
ND = Namespace("https://w3id.org/def/norma-o/deriv#")
TESTS = ONTO / "deriv" / "tests"
tmp = Path(tempfile.mkdtemp())

fails = []
def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + ("" if cond else f"  <- {detail}"))
    if not cond:
        fails.append(name)


def derive(abox, out, *extra):
    r = subprocess.run([sys.executable, str(ONTO / "deriv" / "derive.py"), str(abox), "-o", str(out), *extra],
                       capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"derive.py failed on {abox}:\n{r.stderr or r.stdout}")
    return Graph().parse(out)


# ── 1. worklist labelling = naive least fixpoint ─────────────────────
def naive(nodes, edges, strict=frozenset()):
    edges = {(a, b) for a, b in edges if b not in strict}
    att = {n: {a for a, b in edges if b == n} for n in nodes}
    inf, wd, changed = set(), set(), True
    while changed:
        changed = False
        for n in nodes:
            if n in inf or n in wd:
                continue
            if att[n] <= wd:
                inf.add(n); changed = True
            elif att[n] & inf:
                wd.add(n); changed = True
    return {n: APPLICABLE if n in inf else DEFEATED if n in wd else UNDECIDED for n in nodes}

rnd = random.Random(20261129)
bad = []
for i in range(2000):
    k = rnd.randint(1, 12)
    nodes = list(range(k))
    edges = {(rnd.randrange(k), rnd.randrange(k)) for _ in range(rnd.randint(0, 3 * k))}
    strict = frozenset(n for n in nodes if rnd.random() < 0.1)
    if grounded(nodes, edges, strict) != naive(nodes, edges, strict):
        bad.append((nodes, sorted(edges), sorted(strict)))
check("G1: worklist grounded labelling equals the naive fixpoint on 2000 random digraphs "
      "(cycles, self-loops, Strict nodes)", not bad, str(bad[:1]))
check("G2: reinstatement through a cycle: c defeats a, a <-> b  =>  c, b applicable, a defeated",
      grounded("abc", {("a", "b"), ("b", "a"), ("c", "a")})
      == {"a": DEFEATED, "b": APPLICABLE, "c": APPLICABLE})
check("G3: an unattacked two-cycle is undecided, and so is what it attacks",
      grounded("abd", {("a", "b"), ("b", "a"), ("b", "d")})
      == {"a": UNDECIDED, "b": UNDECIDED, "d": UNDECIDED})

# ── 2. repeal (rule set 1.1) ─────────────────────────────────────────
REPEAL = """@prefix norma: <https://w3id.org/def/norma-o#> .
@prefix : <https://example.org/repeal#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
<https://example.org/repeal> a owl:Ontology ; owl:imports <https://w3id.org/def/norma-o/2.0> .
:A a norma:LegalAgent . :x a norma:LegalAction .
:C a norma:FactPattern .
# a temporary law repealed :old and has since expired (marked superseded)
:old  a norma:Obligation ; norma:hasLegalAgent :A ; norma:hasLegalAction :x .
:temp a norma:Obligation ; norma:hasLegalAgent :A ; norma:hasLegalAction :x ;
      norma:supersedes :old ; norma:hasNormStatus norma:Superseded .
# a chain annotated with supersededBy: w1 repeals w2, w2 repeals w3
:w1 a norma:Obligation ; norma:hasLegalAgent :A ; norma:hasLegalAction :x .
:w2 a norma:Obligation ; norma:hasLegalAgent :A ; norma:hasLegalAction :x ; norma:supersededBy :w1 .
:w3 a norma:Obligation ; norma:hasLegalAgent :A ; norma:hasLegalAction :x ; norma:supersededBy :w2 .
# a repealing norm not yet in force repeals nothing
:soon a norma:Obligation ; norma:hasLegalAgent :A ; norma:hasLegalAction :x ;
      norma:supersedes :kept ; norma:hasNormStatus norma:NotYetInForce .
:kept a norma:Obligation ; norma:hasLegalAgent :A ; norma:hasLegalAction :x .
# reified temporal defeater by an expired norm
:exp a norma:Obligation ; norma:hasLegalAgent :A ; norma:hasLegalAction :x ;
     norma:hasNormStatus norma:Superseded .
:gone a norma:Obligation ; norma:hasLegalAgent :A ; norma:hasLegalAction :x .
:td a norma:TemporalDefeater ; norma:defeatingNorm :exp ; norma:defeatedNorm :gone .
"""
(tmp / "repeal.ttl").write_text(REPEAL, encoding="utf-8")
g = derive(tmp / "repeal.ttl", tmp / "repeal.derived.ttl")
R = Namespace("https://example.org/repeal#")
o = next(o for o in g.subjects(ND.forFactPattern, R.C))
st = {str(g.value(e, ND.evaluatedNorm)).split("#")[-1]: str(g.value(e, ND.hasApplicabilityStatus)).split("#")[-1]
      for e in g.subjects(ND.inOrdering, o)}
check("D1: a norm repealed by a later norm that has since expired does NOT revive (reviewer 2)",
      st.get("old") == "Invalid", st.get("old"))
check("D2: w1 repeals w2 repeals w3, with supersededBy: w3 stays repealed", st.get("w3") == "Invalid", st.get("w3"))
check("D3: a repealing norm not yet in force repeals nothing", st.get("kept") == "Applicable", st.get("kept"))
check("D4: a reified TemporalDefeater keeps its effect after its norm is superseded",
      st.get("gone") == "Invalid", st.get("gone"))
check("D5: the derivation records rule set norma-derivation/1.1",
      any(str(v) == "norma-derivation/1.1" for v in g.objects(None, ND.ruleSetVersion)))

# ── 2b. suspect institutional facts ──────────────────────────────────
def suspects(body):
    (tmp / "facts.ttl").write_text("""@prefix norma: <https://w3id.org/def/norma-o#> .
@prefix : <https://example.org/facts#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
<https://example.org/facts> a owl:Ontology ; owl:imports <https://w3id.org/def/norma-o/2.0> .
:C a norma:FactPattern ; norma:holdsTrigger :t0 . :t0 a norma:TriggerEvent .
:f a norma:TriggerEvent . :g a norma:TriggerEvent . :k a norma:TriggerEvent .
:R a norma:LegalAgent . :x a norma:LegalAction .
:O a norma:Obligation ; norma:hasLegalAgent :R ; norma:hasLegalAction :x .
""" + "".join(f":{r} a norma:ConstitutiveRule .\n" for r in "A B K X Y A2 R2 R3".split())
        + body, encoding="utf-8")
    r = subprocess.run([sys.executable, str(ONTO / "deriv" / "derive.py"), str(tmp / "facts.ttl"),
                        "-o", str(tmp / "facts.out.ttl")], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"derive.py failed on the fact cases:\n{r.stderr or r.stdout}")
    return {l.split(" fact ")[1].split()[0] for l in r.stdout.splitlines()
            if l.startswith("[!]") and " is suspect" in l}

# A establishes f, and f activates an exception to A
BASE = ":A norma:establishesTrigger :f . :f norma:activatesNorm :B, :O . :B norma:isExceptionTo :A .\n"
for name, body, expected in (
        ("F1: a fact that defeats its own rule is suspect", BASE, {"f"}),
        ("F2: a fact that depends on a suspect one is suspect too",
         BASE + ":f norma:activatesNorm :R3 . :R3 norma:establishesTrigger :g .", {"f", "g"}),
        ("F3: a fact that only supports itself is suspect",
         BASE + ":f norma:activatesNorm :R2 . :R2 norma:establishesTrigger :f .", {"f"}),
        ("F4: a fact whose rule is defeated through another institutional fact is suspect",
         ":A norma:establishesTrigger :f . :f norma:activatesNorm :O . :K norma:establishesTrigger :k . "
         ":k norma:activatesNorm :B . :B norma:isExceptionTo :A .", {"f"}),
        ("F5: an undecided rule establishes nothing, so nothing is suspect",
         ":A norma:establishesTrigger :f . :f norma:activatesNorm :O . "
         ":d a norma:ConflictDefeater ; norma:defeatingNorm :A ; norma:defeatedNorm :B . "
         ":e a norma:ConflictDefeater ; norma:defeatingNorm :B ; norma:defeatedNorm :A .", set()),
        ("F6: known limit: a fact resting on a rule reinstated by a suspect fact is not marked",
         BASE + ":f norma:activatesNorm :Y . :Y norma:isExceptionTo :X . :X norma:isExceptionTo :A2 . "
         ":A2 norma:establishesTrigger :g .", {"f"}),
        ("F7: a sound chain of facts is not suspect",
         ":A norma:establishesTrigger :f . :f norma:activatesNorm :R3 . :R3 norma:establishesTrigger :g . "
         ":g norma:activatesNorm :O .", set())):
    got = suspects(body)
    check(name, got == expected, f"{sorted(got)}, expected {sorted(expected)}")

# ── 3. rdflib regression: no false deontic equivalences ──────────────
import rdflib  # noqa: E402
check(f"V1: rdflib {rdflib.__version__} >= 7.1 (7.0 evaluates nested FILTER NOT EXISTS wrongly)",
      tuple(int(x) for x in rdflib.__version__.split(".")[:2]) >= (7, 1))
def pairs(g):
    return sorted({tuple(sorted((str(a).split("#")[-1], str(b).split("#")[-1])))
                   for a, b in g.subject_objects(N.isDeonticallyEquivalentTo)})
ga = derive(TESTS / "test-abox.ttl", tmp / "abox.ttl", "--split", str(tmp / "abox"))
gc = derive(TESTS / "test-cycles.ttl", tmp / "cycles.ttl")
check("V2: test-abox has exactly one equivalence, n_eq_obl ~ n_eq_prh", pairs(ga) == [("n_eq_obl", "n_eq_prh")],
      str(pairs(ga)[:5]))
check("V3: test-cycles has exactly the three equivalences among n_w1..n_w3",
      pairs(gc) == [("n_w1", "n_w2"), ("n_w1", "n_w3"), ("n_w2", "n_w3")], str(pairs(gc)[:5]))

# ── 4. three-part output of derive.py ────────────────────────────────
part = {k: Graph().parse(tmp / f"abox.{k}.ttl") for k in ("deontic", "ladder", "cases")}
union = Graph()
for h in part.values():
    union += h
check("S1: deontic + ladder + cases is exactly the -o graph", union.isomorphic(ga), f"{len(union)} vs {len(ga)}")
evaluative = (ND.PrevalenceOrdering, ND.NormEvaluation, ND.PrevalenceCycle, N.WeakPermission)
check("S2: the deontic part has no orderings, evaluations, cycles or weak permissions",
      not any(next(part["deontic"].subjects(RDF.type, c), None) for c in evaluative))
check("S3: the deontic part has the closure and the positions",
      next(part["deontic"].subject_objects(N.entailsObligatory), None) is not None
      and next(part["deontic"].subjects(RDF.type, N.Duty), None) is not None)
lad = list(part["ladder"].subjects(RDF.type, ND.PrevalenceOrdering))
check("S4: the ladder part has exactly one ordering, the static one, and no weak permission",
      len(lad) == 1 and part["ladder"].value(lad[0], ND.forFactPattern) is None
      and next(part["ladder"].subjects(RDF.type, N.WeakPermission), None) is None)
cas = list(part["cases"].subjects(RDF.type, ND.PrevalenceOrdering))
check("S5: the cases part has one ordering per case, none static, and the weak permissions",
      cas and all(part["cases"].value(o, ND.forFactPattern) is not None for o in cas)
      and next(part["cases"].subjects(RDF.type, N.WeakPermission), None) is not None)
def assumptions(h):
    return {str(a).split("#")[-1] for a in h.objects(None, ND.computedUnderAssumption)}
check("S6: the ladder does not depend on the case description nor on grounded semantics",
      assumptions(part["ladder"]) == {"ClosedGraph"}, str(assumptions(part["ladder"])))
check("S7: the cases depend on the closed case description, defeat and grounded semantics",
      {"ClosedGraph", "ClosedCaseDescription", "DefeatConsidered", "GroundedSemantics"} <= assumptions(part["cases"]))
check("S8: the deontic part does not depend on the case description nor on defeat",
      not assumptions(part["deontic"]) & {"ClosedCaseDescription", "DefeatConsidered", "GroundedSemantics",
                                          "InstitutionalFactsChained"}, str(assumptions(part["deontic"])))

acts = {k: set(h.subjects(RDF.type, ND.DerivationActivity)) for k, h in part.items()}
check("S9: one activity per part, all different, and the union keeps the assumptions of each",
      all(len(a) == 1 for a in acts.values()) and len(set().union(*acts.values())) == 3
      and all(set(union.objects(a, ND.computedUnderAssumption)) == set(part[k].objects(a, ND.computedUnderAssumption))
              for k, s in acts.items() for a in s))
check("S10: no part shares a triple with another", sum(map(len, part.values())) == len(union))
check("S11: orderings and weak permissions were generated by the activity of their own part",
      all(set(part[k].objects(None, PROV.wasGeneratedBy)) == acts[k] for k in ("ladder", "cases")))
(tmp / "bare.ttl").write_text(REPEAL.replace("<https://example.org/repeal> a owl:Ontology ; "
                                             "owl:imports <https://w3id.org/def/norma-o/2.0> .", ""), encoding="utf-8")
bare = derive(tmp / "bare.ttl", tmp / "bare.out.ttl", "--base", "https://example.org/bare#")
check("S12: prov:used is the ontology IRI of the input, or its hash if it declares none; never a path",
      {str(u) for u in g.objects(None, PROV.used)} == {"https://example.org/repeal"}
      and all(str(u).startswith("ni:///sha-256;") for u in bare.objects(None, PROV.used))
      and len(set(bare.objects(None, PROV.used))) == 1)
check("S13: no derived output contains a local path", not any(
      "file:" in f.read_text(encoding="utf-8") or str(tmp) in f.read_text(encoding="utf-8")
      for f in tmp.glob("*.ttl")))

# ── 5. engine: graph, ladder, cases and catalog ──────────────────────
src = tmp / "ca"; src.mkdir()
(src / "ann.ttl").write_text((TESTS / "test-counts-as.ttl").read_text(encoding="utf-8"), encoding="utf-8")
r = subprocess.run([sys.executable, str(ONTO / "engine.py"), "derive", str(src / "ann.ttl")],
                   capture_output=True, text=True)
check("E1: the engine runs", r.returncode == 0, r.stderr[-400:])
b = src / "build"
files = {k: b / f"ann.{k}.ttl" for k in ("graph", "ladder", "cases")}
check("E2: graph, ladder and cases are written, and no bundle", all(f.is_file() for f in files.values())
      and not list(b.glob("*.bundle.ttl")) and not list(b.glob("*.derived.ttl")))
if all(f.is_file() for f in files.values()):
    gg, gl, gk = (Graph().parse(files[k]) for k in ("graph", "ladder", "cases"))
    giri = next(gg.subjects(RDF.type, OWL.Ontology))
    check("E3: the graph imports NORMA-O 2.0 and the derivation module 1.0 by version IRI",
          {str(i) for i in gg.objects(giri, OWL.imports)}
          == {"https://w3id.org/def/norma-o/2.0", "https://w3id.org/def/norma-o/deriv/1.0"})
    check("E4: ladder and cases import the graph",
          all({str(i) for h in (x,) for i in h.objects(next(h.subjects(RDF.type, OWL.Ontology)), OWL.imports)}
              == {str(giri)} for x in (gl, gk)))
    check("E5: the graph holds the annotation and its closure, and no evaluation",
          next(gg.subjects(N.activatesNorm, None), None) is not None
          and not any(next(gg.subjects(RDF.type, c), None) for c in evaluative))
    check("E7: the activity in each file names the ontology of that file as its derivedGraph",
          all([str(o) for o in h.objects(None, ND.derivedGraph)] == [str(next(h.subjects(RDF.type, OWL.Ontology)))]
              for h in (gg, gl, gk)))
    cat = (b / "catalog-v001.xml").read_text(encoding="utf-8") if (b / "catalog-v001.xml").is_file() else ""
    check("E6: catalog-v001.xml maps the graph IRI to its file", f'name="{giri}" uri="ann.graph.ttl"' in cat)

print(f"\nfailures: {len(fails)}" + (f"  {fails}" if fails else ""))
sys.exit(1 if fails else 0)
