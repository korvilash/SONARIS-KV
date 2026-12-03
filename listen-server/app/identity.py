from urllib.parse import urlsplit


def normalize_navidrome_identity(server: str, username: str) -> tuple[str, str]:
    server = server.strip().rstrip("/")
    username = username.strip()
    try:
        parsed_server = urlsplit(server)
        parsed_server.port
    except ValueError as error:
        raise ValueError("La URL del servidor Navidrome no es válida.") from error
    if (
        parsed_server.scheme not in {"http", "https"}
        or not parsed_server.hostname
        or parsed_server.username
        or parsed_server.password
        or parsed_server.query
        or parsed_server.fragment
        or not username
    ):
        raise ValueError(
            "La URL del servidor debe usar http(s), no incluir credenciales ni parámetros, "
            "y el nombre de usuario es obligatorio."
        )
    return server, username
