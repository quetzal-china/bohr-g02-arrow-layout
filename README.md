# Bohr G02: Relationship Diagram Arrow Correction & Layout Reflow (`challenge-1233bebf`)

Zero-OpenCV (`cv2`-free) closed-loop skill for topological directed-graph arrow correction, portrait/landscape layout reflow, deterministic matplotlib fallback rendering, and quantitative orientation/palette verification.

## Layout
- [`skill/`](skill/) — Submission-ready pure UTF-8 text Skill package (`SKILL.md`, `SUBMISSION.md`, `GITHUB_URL.txt`, `references/LAYOUT_AND_ARROW_RULES.md`, `scripts/*.py`)
- [`tests/test_g02.py`](tests/test_g02.py) — 6-test regression suite covering `G02-R01` reflow, branching/cycle/inhibition edges, orientation failure gate, contract check, and `cv2=None`
- [`tools/pack_check.py`](tools/pack_check.py) — Pure-text & contract preflight verifier
