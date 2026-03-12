"""Management commands.

Examples:
  python manage.py db init
  python manage.py db migrate -m "add fields"
  python manage.py db upgrade

Works with SQLite and Postgres.
"""

from flask.cli import FlaskGroup

from saas import create_app


def _create_app():
    return create_app()


cli = FlaskGroup(create_app=_create_app)


if __name__ == '__main__':
    cli()
