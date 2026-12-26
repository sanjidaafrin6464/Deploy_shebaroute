"""Prepare the existing frontend for Vercel's static CDN without editing it."""
from pathlib import Path
import shutil

root = Path(__file__).resolve().parents[1]
public = root / "public"
public.mkdir(exist_ok=True)
shutil.copytree(root / "frontend", public / "assets", dirs_exist_ok=True)
for name in ("index.html", "symptoms.html", "partner.html", "call.html", "legal.html", "favicon.ico", "favicon.svg", "apple-touch-icon.png"):
    shutil.copy2(root / "frontend" / name, public / name)
print("Prepared ShebaRoute static files in public/.")
