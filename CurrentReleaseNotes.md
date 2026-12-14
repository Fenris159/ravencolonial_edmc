# Ravencolonial EDMC v1.8.9

## Creating and linking build projects

**If your system already has sites, save your RavenColonial API key in EDMC settings before creating or linking a project.** EDMC uses the key to restore the primary port if the new build moves ahead of it. You can still create the first site without a key.

- **Link Build Site** and **Create Build Project** check the current dock and selected plan before submitting. If the plan changed, refresh the site list and review your selection. EDMC only reports success when Raven returns a build ID.
- EDMC stays responsive while Raven creates the project and checks the primary port. If EDMC cannot confirm the order, it warns you to check Raven.
- New builds show what remains to deliver, including zero for fully supplied commodities. EDMC also picks up deliveries and construction completion that occur while the request is in progress.
- EDMC blocks new builds at completed or failed construction depots.
