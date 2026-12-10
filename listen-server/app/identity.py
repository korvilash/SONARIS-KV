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


def identity_key(server: str, username: str) -> tuple:
    """Clave de comparación igual que la del cliente: esquema y host sin mayúsculas."""
    parsed = urlsplit(server.strip())
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    if ":" in host:
        host = f"[{host}]"
    if parsed.port and parsed.port != {"http": 80, "https": 443}.get(scheme):
        host = f"{host}:{parsed.port}"
    # Navidrome no distingue mayúsculas en el usuario.
    return scheme, host, parsed.path.rstrip("/"), username.strip().lower()
