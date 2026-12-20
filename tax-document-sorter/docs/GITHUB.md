# GitHub publication and maintenance

The repository-ready folder contains Python source, launcher, requirements, tests, documentation and ignore rules. No real invoice PDF/MSG/EML, audit CSV, personal transcript, credentials, or archived private package should be committed.

## New repository (manual)
Choose a repository name such as `dxine-tax-document-sorter`. Create an empty repository on GitHub and initialize the local folder:

```bat
git init
git branch -M main
git add tax_sorter.py Launch-Tax-Sorter.bat requirements.txt README.md .gitignore tests docs
git diff --cached
git commit -m "Add dXine tax document sorter v4"
git remote add origin https://github.com/YOUR-USERNAME/YOUR-REPOSITORY.git
git push -u origin main
```

Use GitHub CLI authentication or Git Credential Manager; never store credentials in scripts. Select private visibility if adding personal records or private history. In an existing repository, instead use a dedicated project directory and a feature branch. Open a pull request, review and merge only after verification. Follow the existing repository license and applicable dependency licenses; do not commit any private tax material.

## Tests
Run `python -m unittest discover -s tests -v` after dependency setup. Before a release, verify a real Outlook MSG file and the Windows BAT launcher on a backed-up sample folder, including locked-file behavior.
