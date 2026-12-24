# ПараВайб

- Change the course map through the validated editor with an archived copy. Test changes on temporary copies.
- Keep `interactive-presentations/` as the source of the existing skill.
- Generation stages a copy of that skill in an isolated workspace and invokes Codex once per explicit request.
- Keep presentation HTML standalone and preserve its scripts during edits.
- Test file mutations on temporary copies. Run `python -m unittest discover -s tests`.
