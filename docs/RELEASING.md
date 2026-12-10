# Releasing (maintainer checklist)

1. **Bump the version** in `claude_usage/__init__.py` (`__version__`) and the
   `claude-usage --version` line in the README, and add the `CHANGELOG.md` section.
2. **Run the suite**: `QT_QPA_PLATFORM=offscreen python -m pytest -q`.
3. **Commit, tag, push**:
   ```bash
   git tag -a vX.Y.Z -m "vX.Y.Z — <headline>"
   git push origin main && git push origin vX.Y.Z
   ```
4. **Create the GitHub Release** (`gh release create vX.Y.Z --title … --notes …`).
   The in-app update checker polls `releases/latest`, so a tag without a Release
   means users are never told about the version.

This fork is installed straight from GitHub; it is not on PyPI or Homebrew.

## Bringing in changes from the original

```bash
git remote add upstream https://github.com/bozdemir/claude-usage-widget
git fetch upstream && git merge upstream/main
```

Keep this fork's `updater.py` URL, package name and version when resolving conflicts.
