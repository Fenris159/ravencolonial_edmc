# Ravencolonial EDMC v1.8.7

## Construction types & site matching

- Fix swapped Tier 2 large settlement models in **Create Project**: **Minerva** (`minerva`) now maps to **Tier 2: Military Settlement: Large** and **Gaea** (`gaea`) maps to **Tier 2: Industrial Settlement: Large**.
- Fix **Tier 2: Bio Settlement: Small** to send RavenColonial's canonical `pheobe` build type while still recognizing legacy `phoebe` pre-planned sites.
- Split the colliding **Tellus** hub build types so **Tier 2: Exploration Hub** uses `tellus_e` and **Tier 2: Industrial Hub** uses `tellus_i`, matching RavenColonialWeb and resolving legacy `tellus` pre-planned sites.
- Normalize casing, `(primary)` suffixes, trailing `?` uncertainty markers, and legacy aliases (`coriolis`, `no truss`, `orbis`, `comos`, `tellus`, `phoebe`) when auto-selecting pre-planned sites in **Create Project** and checking orbital allowlist membership.
