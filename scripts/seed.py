import os
import time
from pathlib import Path

import httpx

api = os.getenv("DOCINTEL_API_URL", "http://localhost:8100")
with httpx.Client(timeout=600) as client:
    for attempt in range(60):
        try:
            client.get(f"{api}/v1/documents").raise_for_status()
            break
        except httpx.HTTPError:
            if attempt == 59:
                raise
            time.sleep(2)
    for path in sorted((Path(__file__).resolve().parents[1] / "sample_docs").iterdir()):
        response = client.post(
            f"{api}/v1/ingest", files={"file": (path.name, path.read_bytes())}
        )
        response.raise_for_status()
        print(path.name, response.json())
