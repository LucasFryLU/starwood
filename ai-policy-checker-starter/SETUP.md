# Local setup

Python 3.13, with a virtual environment in `.venv/` (git-ignored).

```powershell
# first time only
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env   # then add your API key
```

Each new terminal: `.\.venv\Scripts\Activate.ps1` (Git Bash: `source .venv/Scripts/activate`).
If PowerShell blocks the script, run once: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.
Leave it with `deactivate`.
