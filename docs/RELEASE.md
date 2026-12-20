# V1 release checklist

[Back to README](../README.md)

Release only after local verification. The existing working project must remain intact; cloud deployment and technology migration are deferred. Commands run from the repository root.

## 1. Security and provenance

- Rotate/revoke exposed legacy database and Wi-Fi credentials, coordinating the device update. Rotate exposed service-account keys and verify replacement before revocation. Do not paste new credentials into chat.
- Review Firebase rules/permissions and authorized/unauthorized paths; do not relax rules for convenience.
- Exclude .env, nested secrets.h, service-account JSON, private CSVs/archives, model artifacts, logs, reference archives, and notebook outputs containing sensitive data. Inspect the Git history for secrets; ignore rules alone do not remove tracked history.
- Confirm project attribution, license and data permission before making a repository public. Keep source private until cleared.

```powershell
git check-ignore .env secrets/serviceAccountKey.json esp32_weather_station/Clamee_Adaptive/secrets.h
git ls-files
git log --all -- .env secrets/ esp32_weather_station/Clamee_Adaptive/secrets.h
```

If private files are tracked, back them up and untrack only the specific confirmed paths with `git rm --cached -- <path>` (directory: use `-r`). Do not erase local data. If a secret was committed, stop publishing, rotate it and remediate history with the owner's approval. See [GitHub sensitive-data removal](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository).

## 2. Reproducible environment

```powershell
conda activate ai_env
python -m pip check
python release_checks.py inventory
```

Privately review `outputs/release/requirements-v1-direct.txt`, `environment-v1-snapshot.txt` and `python-version.txt`. A package inventory is not a solved portable lock.

```powershell
Copy-Item outputs/release/requirements-v1-direct.txt Requirements-V1.txt
conda create -n clamee_v1_verify python=3.11 -y
conda activate clamee_v1_verify
python -m pip install -r Requirements-V1.txt
python -m pip check
python -m unittest discover -s tests -v
```

Validate model artifact loading, notebook kernel and read-only Firebase smoke on the new environment. Keep the existing ai_env unmodified; record confirmed transitive pins if needed. Publish only reviewed pins, not private direct-URL references.

## 3. Acceptance criteria

Follow [Operations guide](OPERATIONS.md) for physical cadence and backup/restore commands.

- [ ] Credential/rule/history review and rotation completed.
- [ ] Fresh environment installs; pip check, tests and trusted model loads pass.
- [ ] Physical 2→4→2 and 2→8→2 confirmed by actual timestamps and Serial; rollback and expiry verified.
- [ ] Independent archive snapshot/restoration verified; original data preserved.
- [ ] All local tests pass; dashboard and alerts routes work.
- [ ] Integrated launcher/health watch completed; worker failures/recovery understood.
- [ ] Documentation checked against actual files and required data/artifacts.
- [ ] Git staging, secret/history scan, reference license and privacy reviewed.
- [ ] Stable tag and release created and verified.

Evidence available before release: 81 Python unit tests passed in a reconstructed environment, including three release-tool tests; the prior user-reported 75-second live health watch passed. These do not independently verify actual hardware switching, recovery, vulnerability scanning or deployment. Update release notes with real local results.

## 4. Publish stable V1

Stage reviewed source/doc paths only, after completing the checks. Do not indiscriminately stage data or secrets. Avoid destructive cleanup commands.

```powershell
python release_checks.py git-check
git status --short
git diff --cached --stat
git branch --show-current
```

The basic index scan is not a full history or credential scan. Review staged files and manually confirm the destination remote. With the intended changes staged on main, and only if the tag/branches do not already exist:

```powershell
git commit -m "Finalize Clamee v1.0"
git tag -a v1.0.0 -m "Clamee 1.0 stable local release"
git branch release/v1.0
git push origin main
git push origin release/v1.0
git push origin v1.0.0
```

Create the GitHub Release from the existing tag. State verified results and limitations (private data, local execution, legacy firmware library, deferred hosting). Never attach secrets or private data.

## 5. Begin V2 separately

After verifying stable V1:

```powershell
git switch -c develop/v2.0
git push -u origin develop/v2.0
```

Do not force push, overwrite existing tags or change the stable V1 branch during modernization.
