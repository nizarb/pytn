# Releasing

1. Set the same version in `packages/client/src/shortpy/__init__.py` and
   `packages/server/src/shortpy_server/__init__.py`, and date it in `CHANGELOG.md`.
2. Merge to `main` and wait for CI to pass.
3. Build and check:

   ```bash
   pip install build twine
   rm -rf dist
   python -m build packages/client --outdir dist
   python -m build packages/server --outdir dist
   twine check --strict dist/*
   ```

4. Upload with `twine upload dist/*`. A version can never be uploaded twice, even after deleting it.
5. Tag the commit: `git tag v0.1.0 && git push origin v0.1.0`.
