# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6"]
# ///
"""Deterministic corpus filter and 3-tier bridged structure discovery.

Usage:
  # Tier 0 — compact routing without loading all artworks into context:
  uv run match.py --families [--exclude-flags ...]
  uv run match.py --family deception,conflict [--exclude-flags ...]
  uv run match.py --meme "trojan horse" [--max-works 5] [--exclude-flags ...]

  # Tier 1 — lexical reading discovery or exact structure filter:
  uv run match.py --query "chased by a deadline" [--limit 5] [--max-works 6]
  uv run match.py --structures feral-consumption,self-destruction [--max-works 8]
  uv run match.py --browse [--exclude-flags ...]

Never read index.yaml whole into agent context: use --families/--family/--meme/--query
to select structure ids and compact work stubs, then inspect only the 1-3 shortlisted
paintings via get_image.py and corpus/<id>.yaml.

--query and --meme use lexical word-stem overlap, not semantic understanding.
Structures with zero overlap are never returned as nearest matches.
"""
import argparse
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
STOPWORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "but", "are", "was",
    "were", "has", "have", "had", "not", "you", "your", "our", "their", "its",
    "into", "onto", "over", "than", "then", "they", "them", "who", "what",
    "when", "where", "while", "about", "because", "every", "all", "any", "one",
    "out", "off", "still", "just", "very", "more", "most", "some", "there",
    "here", "been", "being", "can", "could", "would", "should", "will", "may",
    "might"})
SUFFIXES = ("ing", "ed", "es", "ly", "s")


def load_index():
    return yaml.safe_load((ROOT / "index.yaml").read_text())


def stems(text):
    """Lowercase word stems without stopwords; deliberately crude."""
    found = set()
    for word in re.findall(r"[a-z]+", text.lower()):
        if len(word) < 3 or word in STOPWORDS:
            continue
        for suffix in SUFFIXES:
            if word.endswith(suffix) and len(word) - len(suffix) >= 3:
                word = word[: -len(suffix)]
                break
        found.add(word)
    return found


def meme_bridges(s):
    return [str(e["ref"]) for e in s.get("origin_examples", [])
            if e.get("kind") == "meme" and e.get("ref")]


def structure_text(s):
    refs = " ".join(str(e.get("ref", "")) for e in s.get("origin_examples", []))
    fam = str(s.get("family", ""))
    return " ".join([s["id"], fam, s["description"], " ".join(s["roles"]), refs]
                    ).replace("-", " ")


def work_summary(w, use):
    return {
        "id": w["id"], "title": w["title"], "artist": w["artist"],
        "what_is_happening": w["what_is_happening"],
        "bindings": use["bindings"],
        "comic_registers": w.get("comic_registers", []),
        "content_flags": w.get("content_flags", []),
        "targets": [t["id"] for t in w["targets"]],
    }


def eligible_options(idx, structure_id, excluded):
    """Works bound to a structure, minus content-flag exclusions."""
    options, blocked = [], []
    for w in idx["works"]:
        for use in w.get("uses", []):
            if use["structure"] != structure_id:
                continue
            if set(w.get("content_flags", [])) & excluded:
                blocked.append(w["id"])
            else:
                options.append(work_summary(w, use))
    return options, blocked


def cap_artworks(entry, options, max_works):
    if max_works is not None and len(options) > max_works:
        entry["artworks"] = options[:max_works]
        entry["total_eligible_works"] = len(options)
        entry["truncated_works"] = len(options) - max_works
    else:
        entry["artworks"] = options


def list_families(idx, excluded):
    grouped = {}
    for s in idx["structures"]:
        fam = s.get("family", "other")
        options, _ = eligible_options(idx, s["id"], excluded)
        row = {"structure": s["id"], "works": len(options)}
        bridges = meme_bridges(s)
        if bridges:
            row["meme_bridges"] = bridges
        grouped.setdefault(fam, []).append(row)
    return [
        {"family": fam, "structure_count": len(rows), "structures": rows}
        for fam, rows in sorted(grouped.items())
    ]


def drill_families(idx, wanted_families, excluded):
    known = {s.get("family", "other") for s in idx["structures"]}
    unknown = wanted_families - known
    if unknown:
        raise SystemExit(f"unknown families: {sorted(unknown)}; "
                         f"known: {sorted(known)}")
    out = []
    for s in idx["structures"]:
        fam = s.get("family", "other")
        if fam not in wanted_families:
            continue
        options, blocked = eligible_options(idx, s["id"], excluded)
        row = {
            "structure": s["id"], "family": fam,
            "description": s["description"], "roles": s["roles"],
            "meme_bridges": meme_bridges(s),
            "work_refs": [{"id": o["id"], "bindings": o["bindings"]} for o in options],
        }
        if blocked:
            row["excluded_by_flags"] = blocked
        out.append(row)
    return out


def browse(idx, excluded):
    out = []
    for s in idx["structures"]:
        options, blocked = eligible_options(idx, s["id"], excluded)
        row = {"structure": s["id"], "description": s["description"],
               "roles": s["roles"], "works": [o["id"] for o in options]}
        if s.get("family"):
            row["family"] = s["family"]
        bridges = meme_bridges(s)
        if bridges:
            row["meme_bridges"] = bridges
        if blocked:
            row["excluded_by_flags"] = blocked
        out.append(row)
    return out


def discover(idx, query, excluded, limit, max_works=None):
    words = stems(query)
    scored = []
    for s in idx["structures"]:
        shared = sorted(words & stems(structure_text(s)))
        if shared:
            scored.append((len(shared), s, shared))
    scored.sort(key=lambda item: (-item[0], item[1]["id"]))
    if not scored:
        return {"status": "no-match",
                "note": "no structure shares a word with the query; "
                        "re-describe the readings or use --families / --meme. Do not "
                        "force a nearest structure.",
                "scoring": "lexical word-stem overlap, not semantic"}
    results = []
    for score, s, shared in scored[:limit]:
        options, blocked = eligible_options(idx, s["id"], excluded)
        entry = {"structure": s["id"], "description": s["description"],
                 "roles": s["roles"], "lexical_score": score,
                 "matched_words": shared,
                 "coverage": "covered" if options else "uncovered"}
        if s.get("family"):
            entry["family"] = s["family"]
        bridges = meme_bridges(s)
        if bridges:
            entry["meme_bridges"] = bridges
        cap_artworks(entry, options, max_works)
        if blocked:
            entry["excluded_by_flags"] = blocked
        results.append(entry)
    return {"status": "matches",
            "scoring": "lexical word-stem overlap, not semantic; "
                       "judge fit yourself",
            "structures": results}


def discover_meme(idx, meme_query, excluded, limit, max_works=None):
    words = stems(meme_query)
    scored = []
    for s in idx["structures"]:
        bridge_stems = stems(" ".join(meme_bridges(s)).replace("-", " "))
        bridge_hits = sorted(words & bridge_stems)
        other_hits = sorted((words & stems(structure_text(s))) - set(bridge_hits))
        if bridge_hits or other_hits:
            # Direct meme-bridge stem hits outrank incidental description overlap.
            score = len(bridge_hits) * 3 + len(other_hits)
            scored.append((score, bridge_hits, other_hits, s))
    scored.sort(key=lambda item: (-item[0], item[3]["id"]))
    if not scored:
        return {"status": "no-match",
                "note": "no meme bridge or structure shares a word with that template; "
                        "try --families or --query with plain relational words.",
                "scoring": "lexical meme-bridge + stem overlap, not semantic"}
    results = []
    for score, bhits, ohits, s in scored[:limit]:
        options, blocked = eligible_options(idx, s["id"], excluded)
        entry = {
            "structure": s["id"],
            "family": s.get("family", "other"),
            "description": s["description"],
            "roles": s["roles"],
            "meme_bridges": meme_bridges(s),
            "bridge_score": score,
            "matched_bridge_words": bhits,
            "matched_other_words": ohits,
            "coverage": "covered" if options else "uncovered",
        }
        cap_artworks(entry, options, max_works)
        if blocked:
            entry["excluded_by_flags"] = blocked
        results.append(entry)
    return {"status": "matches",
            "scoring": "lexical meme-bridge + stem overlap, not semantic; "
                       "judge fit yourself",
            "structures": results}


def filter_works(idx, wanted, excluded, max_works=None):
    out = []
    for w in idx["works"]:
        if set(w.get("content_flags", [])) & excluded:
            continue
        hits = [u for u in w.get("uses", []) if u["structure"] in wanted]
        if hits:
            out.append({
                "id": w["id"], "title": w["title"], "artist": w["artist"],
                "what_is_happening": w["what_is_happening"],
                "matched_uses": hits,
                "comic_registers": w.get("comic_registers", []),
                "content_flags": w.get("content_flags", []),
                "targets": [t["id"] for t in w["targets"]],
            })
    return out[:max_works] if max_works is not None else out


def dump(data):
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True)


def main(argv=None):
    ap = argparse.ArgumentParser()
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--structures")
    mode.add_argument("--query")
    mode.add_argument("--meme")
    mode.add_argument("--families", action="store_true")
    mode.add_argument("--family")
    mode.add_argument("--browse", action="store_true")
    ap.add_argument("--exclude-flags", default="")
    ap.add_argument("--limit", type=int, default=5)
    ap.add_argument("--max-works", type=int, default=None)
    args = ap.parse_args(argv)
    excluded = set(filter(None, args.exclude_flags.split(",")))

    idx = load_index()
    if args.families:
        print(dump(list_families(idx, excluded)))
    elif args.family is not None:
        wanted_fams = set(filter(None, args.family.split(",")))
        print(dump(drill_families(idx, wanted_fams, excluded)))
    elif args.meme is not None:
        print(dump(discover_meme(idx, args.meme, excluded, args.limit, args.max_works)))
    elif args.browse:
        print(dump(browse(idx, excluded)))
    elif args.query is not None:
        print(dump(discover(idx, args.query, excluded, args.limit, args.max_works)))
    else:
        wanted = set(filter(None, args.structures.split(",")))
        known = {s["id"] for s in idx["structures"]}
        unknown = wanted - known
        if unknown:
            raise SystemExit(f"unknown structures: {sorted(unknown)}; "
                             f"known: {sorted(known)}")
        out = filter_works(idx, wanted, excluded, args.max_works)
        print(dump(out) if out
              else "[]  # no match — abstain or try different structures")


if __name__ == "__main__":
    main()
