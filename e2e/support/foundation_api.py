from pathlib import Path

from api.main import create_app as create_expense_app


def create_app():
    return create_expense_app(
        frontend_dist=Path(__file__).resolve().parents[1] / ".tmp" / "api-dist"
    )
