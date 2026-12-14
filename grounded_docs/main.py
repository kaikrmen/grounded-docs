"""Entry point: reads the settings, chooses the parts, exposes the app."""

import json
import logging
import sys

from fastapi import FastAPI

from grounded_docs.api import create_api
from grounded_docs.config import Settings
from grounded_docs.library import Library, MemoryStore, Store, bundled_documents
from grounded_docs.providers.base import AnswerProvider
from grounded_docs.providers.local import LocalProvider

LOGGED_FIELDS = ("status", "support", "error")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line = {"level": record.levelname, "message": record.getMessage()}
        line |= {key: record.__dict__[key] for key in LOGGED_FIELDS if key in record.__dict__}
        if record.exc_info:
            line["exception"] = self.formatException(record.exc_info)
        return json.dumps(line)


def choose_store(settings: Settings) -> Store:
    if settings.database_url is None:
        return MemoryStore()
    # Imported on demand, like the model SDK below: the demo needs neither, and they
    # would make every cold start slower.
    from grounded_docs.postgres import PostgresStore

    return PostgresStore(settings.database_url.get_secret_value())


def choose_provider(settings: Settings) -> AnswerProvider:
    if settings.anthropic_api_key is None:
        return LocalProvider()
    from grounded_docs.providers import claude

    return claude.create(settings.anthropic_api_key.get_secret_value(), settings.anthropic_model)


def create_app(settings: Settings) -> FastAPI:
    library = Library(choose_store(settings), bundled_documents())
    return create_api(settings, library, choose_provider(settings))


handler = logging.StreamHandler(sys.stdout)
handler.setFormatter(JsonFormatter())
logging.basicConfig(level=logging.INFO, handlers=[handler])

app = create_app(Settings())
