"""Registry of job-source connectors."""

from app.discovery.connectors.adzuna import AdzunaConnector
from app.discovery.connectors.ashby import AshbyConnector
from app.discovery.connectors.base import ConfigError, Connector, ConnectorUnavailableError
from app.discovery.connectors.greenhouse import GreenhouseConnector
from app.discovery.connectors.lever import LeverConnector

CONNECTORS: dict[str, Connector] = {
    c.name: c
    for c in (GreenhouseConnector(), LeverConnector(), AshbyConnector(), AdzunaConnector())
}


def get_connector(name: str) -> Connector:
    try:
        return CONNECTORS[name]
    except KeyError:
        raise ConfigError(f"Unknown connector '{name}'") from None


__all__ = ["CONNECTORS", "ConfigError", "Connector", "ConnectorUnavailableError", "get_connector"]
