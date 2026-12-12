# Setup

1. Upload the contents of this folder to the root of `LeylaKhojasteh/LeylaKhojasteh` on the `main` branch, preserving the `.github` and `assets` folders.
2. Make sure GitHub Actions are enabled for the repository. The first push that includes `.github/workflows/profile-stats.yml` triggers a refresh automatically; you can also run **Actions → Refresh profile activity → Run workflow**.
3. The workflow reads the public GitHub contribution calendar, creates the animated heatmap and streak card, refreshes the language/statistics card, and commits changed assets. It then runs daily at 04:23 UTC.

## Optional private contribution counts

By default, the workflow uses the repository's `GITHUB_TOKEN` and reflects contribution data visible on the public profile. If you want GitHub to include private/internal contribution counts too, enable private contribution visibility in your GitHub profile settings and add a repository Actions secret named `PROFILE_TOKEN` containing a classic personal access token with the `read:user` scope. The workflow automatically prefers that secret when present. No private repository names or activity details are written to the generated images.

The contribution grid is built from GitHub's contribution calendar (not a locally estimated commit count). The first-run GIF is a clearly marked placeholder; the first successful workflow run replaces it with the real animated calendar.
