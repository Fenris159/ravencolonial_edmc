# Ravencolonial EDMC v1.8.7

## Construction types & Create Project fixes

- Fix **Create Build Project** dialog loading in `ui/manager.py` to use a package-relative import (`from .. import create_project_dialog`) instead of a broken top-level import.
- Fix swapped Tier 2 large settlement models in **Create Project**: **Minerva** (`minerva`) now maps to **Tier 2: Military Settlement: Large** and **Gaea** (`gaea`) maps to **Tier 2: Industrial Settlement: Large**.
- Fix **Tier 2: Bio Settlement: Small** to send RavenColonial's canonical `pheobe` build type while still recognizing legacy `phoebe` pre-planned sites.
- Split the colliding **Tellus** hub build types so **Tier 2: Exploration Hub** uses `tellus_e` and **Tier 2: Industrial Hub** uses `tellus_i`, while requiring an explicit choice for ambiguous legacy `tellus` plans instead of guessing.
- Handle uncertain `?`-suffixed guesses (`orbis?`, `dodec?`, `no_truss?`, etc.) and family-only aliases (`orbis`, `coriolis`) by pre-selecting the category and requiring explicit model selection in **Create Project**, while excluding unknown placeholders (`outpost`, `installation`) and `?`-suffixed guesses from the non-architect orbital helper picker.
