# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6"]
# ///
"""Deterministic corpus filter and structure discovery.

Usage:
  uv run match.py --structures feral-consumption,self-destruction
  uv run match.py --structures the-overwhelm --exclude-flags graphic-violence
  uv run match.py --browse
  uv run match.py --query "chased by a deadline" [--limit 5] [--exclude-flags ...]

--structures prints matching works (id, matched structures, bindings,
registers) as YAML. Empty output means: abstain or try different structures.

--browse lists every structure with its roles and the eligible works that
cover it (honouring --exclude-flags).

--query is lexical discovery, not semantic understanding: it counts shared
word stems between the query and each structure's id, description, roles and
example refs. A score is evidence of word overlap only. The agent must
interpret the circumstance into readings first; the query should be those
readings' own words. Structures with no overlap are never returned as nearest
matches. Result status: "no-match" (no structure shares a word) or
"matches" with per-structure coverage "covered" or "uncovered" (the structure
exists but no eligible work is bound to it after exclusions).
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


def load_index():
    return yaml.safe_load((ROOT / "index.yaml").read_text())
SUFFIXES = ("ing", "ed", "es", "ly", "s")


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


def structure_text(s):
    refs = " ".join(str(e.get("ref", "")) for e in s.get("origin_examples", []))
    return " ".join([s["id"], s["description"], " ".join(s["roles"]), refs]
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


def browse(idx, excluded):
    out = []
    for s in idx["structures"]:
        options, blocked = eligible_options(idx, s["id"], excluded)
        row = {"structure": s["id"], "description": s["description"],
               "roles": s["roles"], "works": [o["id"] for o in options]}
        if blocked:
            row["excluded_by_flags"] = blocked
        out.append(row)
    return out


def discover(idx, query, excluded, limit):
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
                        "re-describe the readings or use --browse. Do not "
                        "force a nearest structure.",
                "scoring": "lexical word-stem overlap, not semantic"}
    results = []
    for score, s, shared in scored[:limit]:
        options, blocked = eligible_options(idx, s["id"], excluded)
        entry = {"structure": s["id"], "description": s["description"],
                 "roles": s["roles"], "lexical_score": score,
                 "matched_words": shared,
                 "coverage": "covered" if options else "uncovered",
                 "artworks": options}
        if blocked:
            entry["excluded_by_flags"] = blocked
        results.append(entry)
    return {"status": "matches",
            "scoring": "lexical word-stem overlap, not semantic; "
                       "judge fit yourself",
            "structures": results}


def filter_works(idx, wanted, excluded):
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
    return out


def dump(data):
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True)


def main(argv=None):
    ap = argparse.ArgumentParser()
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--structures")
    mode.add_argument("--query")
    mode.add_argument("--browse", action="store_true")
    ap.add_argument("--exclude-flags", default="")
    ap.add_argument("--limit", type=int, default=5)
    args = ap.parse_args(argv)
    excluded = set(filter(None, args.exclude_flags.split(",")))

    idx = load_index()
    if args.browse:
        print(dump(browse(idx, excluded)))
    elif args.query is not None:
        print(dump(discover(idx, args.query, excluded, args.limit)))
    else:
        wanted = set(filter(None, args.structures.split(",")))
        known = {s["id"] for s in idx["structures"]}
        unknown = wanted - known
        if unknown:
            raise SystemExit(f"unknown structures: {sorted(unknown)}; "
                             f"known: {sorted(known)}")
        out = filter_works(idx, wanted, excluded)
        print(dump(out) if out
              else "[]  # no match — abstain or try different structures")


if __name__ == "__main__":
    main()
