import os

import uvicorn

uvicorn.run(
    "app.main:app",
    host=os.environ.get("SONARIS_LISTEN_HOST", "0.0.0.0"),
    port=int(os.environ.get("SONARIS_LISTEN_PORT", "8765")),
)
