# ADR-0057: Open source under the MIT License
- Date: 2026-12-09
- Status: accepted
- Context: The user wants to make the repository public and open source as part of what ClosedSnow is for. A public repo without a license is visible, but nobody may legally reuse it.
- Decision: License the project under the MIT License (`LICENSE`, copyright Ashford Reyes). The README links it.
- Alternatives: Apache-2.0 (permissive with an explicit patent grant, more text, no real benefit at this size); AGPL-3.0 (copyleft that also covers hosted use, but it limits reuse, and the user wants anyone to be able to do anything with the code); no license (not open source).
- Consequences: Anyone may use, modify, and redistribute the code, including in closed products, provided the copyright notice is kept. Contributions are accepted under the same license (inbound = outbound). Third-party data (NOAA/NWS, resort webcams) keeps its own terms; the license covers only this repo's code and docs.
