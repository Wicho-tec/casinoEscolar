"""Punto de arranque rápido del servidor Royal Stake MX."""

import os
import uvicorn
from dotenv import load_dotenv

load_dotenv()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    # Sin emojis: en consolas Windows cp1252 el print rompía el arranque.
    print(f"\nRoyal Stake MX (Proyecto Escolar) ejecutándose en: http://localhost:{port}\n")
    uvicorn.run("backend.main:app", host="0.0.0.0", port=port, reload=False)
