"""Aides de jeu de données pour la recette e2e (aucune modification de l'app).
  uv run python e2e/seed.py pdf <pages> <fichier>
  uv run python e2e/seed.py participant <db> <idSession> <pseudo>   # le back n'a pas de route « rejoindre »
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
cmd = sys.argv[1]
if cmd == "pdf":
    from tests.helpers import make_pdf_bytes
    Path(sys.argv[3]).write_bytes(make_pdf_bytes(int(sys.argv[2])))
elif cmd == "participant":
    from app.database import connect
    from app.sessions.repository import SessionRepository
    p = SessionRepository(connect(Path(sys.argv[2]))).add_participant(int(sys.argv[3]), sys.argv[4])
    print(json.dumps({"id": p.id, "jeton": p.jeton, "pseudo": p.pseudo}))
elif cmd == "token":  # JWT d'un enseignant (cookie de session) : uv run python e2e/seed.py token <sub> [secondes]
    from datetime import timedelta
    from app.auth.jwt_handler import create_access_token
    from app.config import Settings
    sec = int(sys.argv[3]) if len(sys.argv) > 3 else 3600
    print(create_access_token(sys.argv[2], Settings.from_env(), expires_delta=timedelta(seconds=sec)))
elif cmd == "sql":  # lecture seule : uv run python e2e/seed.py sql <db> "<SELECT ...>"
    from app.database import connect
    print(json.dumps([list(r) for r in connect(Path(sys.argv[2])).execute(sys.argv[3]).fetchall()]))
elif cmd == "lot":  # uv run python e2e/seed.py lot <db> <idSession> <idQuestion> '<json>'  [{pseudo, correct, points, contenu, secondes}]
    from app.database import connect
    from app.sessions.repository import SessionRepository
    repo = SessionRepository(connect(Path(sys.argv[2])))
    out = []
    for spec in json.loads(sys.argv[5]):
        p = repo.add_participant(int(sys.argv[3]), spec["pseudo"])
        if "contenu" in spec:
            repo.enregistrer_reponse(p.id, int(sys.argv[4]), bool(spec.get("correct")), int(spec.get("points", 0)),
                                     contenu=spec["contenu"], secondes_ecoulees=spec.get("secondes", 5.0))
        out.append({"id": p.id, "jeton": p.jeton, "pseudo": p.pseudo})
    print(json.dumps(out))
