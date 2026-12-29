import os

import uvicorn


def main() -> None:
    host = os.getenv("PET_HOST", "127.0.0.1")
    port = int(os.getenv("PET_PORT", "8000"))
    uvicorn.run("app.main:app", host=host, port=port)


if __name__ == "__main__":
    main()
