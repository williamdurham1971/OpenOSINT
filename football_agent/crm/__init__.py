"""Agency CRM: clients, pipeline history, consented self-reports, shortlists.

Storage is a local SQLite file (env ``FOOTBALL_AGENT_DB``), never inside the repo.
"""

from .store import ConsentError, CrmStore, default_db_path

__all__ = ["CrmStore", "ConsentError", "default_db_path"]
